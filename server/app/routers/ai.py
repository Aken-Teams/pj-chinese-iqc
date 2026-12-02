from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.dependencies import get_db, get_current_user, assert_lot_visible
from app.models.ai import AiAnomaly, AiReviewSummary
from app.models.user import User
from app.models.wafer import Wafer
from app.models.lot import Lot
from app.models.review import ReviewResult
from app.models.die_data import DieData
from app.schemas.ai import (
    AnomalyDetectRequest, AnomalyItem,
    ReviewSummaryRequest, ReviewSummaryResponse,
)
from app.services.ai_service import AIUnavailable, ai_service

# What a failed summary used to be saved as. Rows like this are still in the
# table from before failures were refused; they are not summaries.
_FAILED_SUMMARY = "AI summary generation failed"


def _unavailable(exc: AIUnavailable) -> HTTPException:
    return HTTPException(503, "AI 暫時無法使用：%s" % exc)
from app.services.wafer_map_service import get_wafer_stats, get_bin_distribution

router = APIRouter(prefix="/api/ai", tags=["ai"])


@router.post("/review-summary", response_model=ReviewSummaryResponse)
def generate_summary(
    req: ReviewSummaryRequest,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    lot = db.query(Lot).filter(Lot.id == req.lot_id).first()
    if not lot:
        raise HTTPException(404, "Lot not found")
    assert_lot_visible(lot, current)

    wafer = None
    if req.wafer_id:
        wafer = db.query(Wafer).filter(Wafer.id == req.wafer_id).first()
    else:
        wafer = db.query(Wafer).filter(Wafer.lot_id == lot.id).first()

    if not wafer:
        raise HTTPException(404, "Wafer not found")

    stats = get_wafer_stats(db, wafer.id)
    bins = get_bin_distribution(db, wafer.id)

    # Get electrical params
    results = db.query(ReviewResult).filter(ReviewResult.wafer_id == wafer.id).all()
    e_params = [
        {"param": r.param_name, "avg": f"{float(r.average or 0):.2f}",
         "stdev": f"{float(r.stdev or 0):.2f}",
         "min": f"{float(r.min_val or 0):.2f}", "max": f"{float(r.max_val or 0):.2f}"}
        for r in results
    ]

    try:
        summary_text = ai_service.generate_review_summary(
            wafer_id=wafer.wafer_id,
            lot_id=lot.lot_id,
            stats=stats or {},
            electrical_params=e_params,
            bin_distribution=bins,
            lang=req.lang,
            user_id=current.id,
            lot_db_id=lot.id,
            wafer_db_id=wafer.id,
        )
    except AIUnavailable as exc:
        # Nothing is stored: the next visit tries again.
        raise _unavailable(exc)

    # Save to DB — one record per (lot, wafer, lang)
    existing = db.query(AiReviewSummary).filter(
        AiReviewSummary.lot_id == lot.id,
        AiReviewSummary.wafer_id == wafer.id,
        AiReviewSummary.lang == req.lang,
    ).first()
    if existing:
        existing.summary = summary_text
    else:
        db.add(AiReviewSummary(
            lot_id=lot.id,
            wafer_id=wafer.id,
            summary=summary_text,
            risk_level="low",
            model_version=ai_service.model.split("/")[-1][:20],  # column is String(20)
            lang=req.lang,
        ))
    db.commit()

    return ReviewSummaryResponse(summary=summary_text, riskLevel="low")


@router.get("/review-summary/{lot_id}/{wafer_id}", response_model=ReviewSummaryResponse)
def get_summary(lot_id: int, wafer_id: str, lang: str = "zh-TW", db: Session = Depends(get_db),
                current: User = Depends(get_current_user)):
    lot = db.query(Lot).filter(Lot.id == lot_id).first()
    if lot:
        assert_lot_visible(lot, current)
    wafer = db.query(Wafer).filter(
        Wafer.lot_id == lot_id, Wafer.wafer_id == wafer_id
    ).first()
    if not wafer:
        raise HTTPException(404, "Wafer not found")

    summary = db.query(AiReviewSummary).filter(
        AiReviewSummary.lot_id == lot_id,
        AiReviewSummary.wafer_id == wafer.id,
        AiReviewSummary.lang == lang,
    ).first()

    if not summary or (summary.summary or "").startswith(_FAILED_SUMMARY):
        raise HTTPException(404, "Summary not generated yet")

    return ReviewSummaryResponse(
        summary=summary.summary,
        riskLevel=summary.risk_level,
        keyFindings=summary.key_findings if isinstance(summary.key_findings, list) else None,
    )


@router.get("/anomalies")
def list_anomalies(
    lot_id: int | None = None,
    lang: str = "",
    severity: str = "",
    resolved: bool | None = None,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    query = db.query(AiAnomaly)
    if lot_id is not None:
        lot = db.query(Lot).filter(Lot.id == lot_id).first()
        if lot:
            assert_lot_visible(lot, current)
        query = query.filter(AiAnomaly.lot_id == lot_id)
    elif current.role != "admin":
        # No specific lot → a site user only sees anomalies from their own lots.
        query = query.join(Lot, AiAnomaly.lot_id == Lot.id).filter(Lot.domain == current.domain)
    if lang:
        query = query.filter(AiAnomaly.lang == lang)
    if severity:
        query = query.filter(AiAnomaly.severity == severity)
    if resolved is not None:
        query = query.filter(AiAnomaly.is_resolved == resolved)

    anomalies = query.order_by(AiAnomaly.detected_at.desc()).limit(20).all()

    return [
        AnomalyItem(
            id=a.id,
            severity=a.severity,
            title=f"{a.anomaly_type}: {a.param_name or 'General'}",
            description=a.description or "",
            confidence=float(a.confidence or 0),
            timestamp=a.detected_at.strftime("%Y-%m-%d %H:%M") if a.detected_at else "",
            paramName=a.param_name,
            isResolved=a.is_resolved or False,
        )
        for a in anomalies
    ]


def keep_judgeable(param_names, judgeable: set) -> list:
    """The parameters anomaly detection should be shown.

    A column with no limit in the CP file and no site rule cannot be out of
    anything, so there is nothing to find — but it still has a spread, and the
    model duly reported 芯世微's SOT_SOT (its test time: 0.63 s mean against a
    97.32 s maximum) as "高變異性" and "失控點", suggesting a probe mark or a
    die defect. Filtering on limits rather than on what the column looks like
    means a parameter rejoins the analysis by itself the day someone writes
    limits for it — no name list to maintain, no guess about what a column is.

    A lot with no limits at all keeps everything: handing the model an empty
    page and calling the silence "no anomalies" would be worse than the noise.
    """
    if not judgeable:
        return list(param_names)
    return [n for n in param_names if n in judgeable]


@router.post("/detect-anomalies")
def detect_anomalies(
    req: AnomalyDetectRequest,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    lot = db.query(Lot).filter(Lot.id == req.lot_id).first()
    if not lot:
        raise HTTPException(404, "Lot not found")
    assert_lot_visible(lot, current)

    wafer_ids = [w.id for w in db.query(Wafer).filter(Wafer.lot_id == lot.id).all()]
    wafer_count = len(wafer_ids)
    if not wafer_ids:
        return []

    results = db.query(ReviewResult).filter(ReviewResult.wafer_id.in_(wafer_ids)).all()

    # Every parameter with a limit, from the file or from the site's rules.
    judgeable = {
        r[0] for r in db.execute(text("""
            SELECT param_name FROM cp_specs
            WHERE lot_id = :lot
              AND (lower_limit IS NOT NULL OR upper_limit IS NOT NULL)
        """), {"lot": lot.id})
    }
    judgeable |= {
        r[0] for r in db.execute(text("""
            SELECT rr.param_name FROM review_rules rr
            JOIN lots l ON l.product_id = rr.product_id
            WHERE l.id = :lot
              AND (rr.q1_lower IS NOT NULL OR rr.q1_upper IS NOT NULL
                OR rr.q2_lower IS NOT NULL OR rr.q2_upper IS NOT NULL
                OR rr.q3_lower IS NOT NULL OR rr.q3_upper IS NOT NULL)
        """), {"lot": lot.id})
    }

    # Aggregate stats per param (average across wafers)
    shown = set(keep_judgeable({r.param_name for r in results}, judgeable))
    param_buckets: dict[str, list] = {}
    for r in results:
        if r.param_name not in shown:
            continue
        param_buckets.setdefault(r.param_name, []).append(r)

    params_stats: dict[str, dict] = {}
    for name, rows in param_buckets.items():
        avgs = [float(r.average or 0) for r in rows]
        stdevs = [float(r.stdev or 0) for r in rows]
        mins = [float(r.min_val or 0) for r in rows]
        maxs = [float(r.max_val or 0) for r in rows]
        params_stats[name] = {
            "avg": sum(avgs) / len(avgs),
            "stdev": sum(stdevs) / len(stdevs),
            "min": min(mins),
            "max": max(maxs),
        }

    try:
        ai_results = ai_service.detect_anomalies(
            lot_id=lot.lot_id,
            params_stats=params_stats,
            wafer_count=wafer_count,
            lang=req.lang,
            user_id=current.id,
            lot_db_id=lot.id,
        )
    except AIUnavailable as exc:
        # Not 「未檢測到異常」: nothing was checked. Earlier findings are kept.
        raise _unavailable(exc)

    # Replace the unresolved anomalies for this lot+lang only once there is a
    # new answer to replace them with.
    db.query(AiAnomaly).filter(
        AiAnomaly.lot_id == lot.id,
        AiAnomaly.lang == req.lang,
        AiAnomaly.is_resolved == False,  # noqa: E712
    ).delete(synchronize_session=False)

    now = datetime.now()
    saved: list[AiAnomaly] = []
    for item in ai_results:
        a = AiAnomaly(
            lot_id=lot.id,
            anomaly_type=str(item.get("anomaly_type", "Unknown"))[:50],
            severity=str(item.get("severity", "warning"))[:20],
            param_name=str(item.get("param_name", ""))[:50] if item.get("param_name") else None,
            confidence=float(item.get("confidence", 0.5)),
            description=str(item.get("description", "")),
            suggestion=str(item.get("suggestion", "")),
            lang=req.lang,
            is_resolved=False,
            detected_at=now,
        )
        db.add(a)
        saved.append(a)

    db.commit()
    for a in saved:
        db.refresh(a)

    return [
        AnomalyItem(
            id=a.id,
            severity=a.severity,
            title=f"{a.anomaly_type}" + (f": {a.param_name}" if a.param_name else ""),
            description=a.description or "",
            confidence=float(a.confidence or 0),
            timestamp=a.detected_at.strftime("%Y-%m-%d %H:%M") if a.detected_at else "",
            paramName=a.param_name,
            isResolved=False,
        )
        for a in saved
    ]


@router.patch("/anomalies/{anomaly_id}/resolve")
def resolve_anomaly(anomaly_id: int, db: Session = Depends(get_db),
                    current: User = Depends(get_current_user)):
    anomaly = db.query(AiAnomaly).filter(AiAnomaly.id == anomaly_id).first()
    if not anomaly:
        raise HTTPException(404, "Anomaly not found")
    lot = db.query(Lot).filter(Lot.id == anomaly.lot_id).first()
    if lot:
        assert_lot_visible(lot, current)
    anomaly.is_resolved = True
    db.commit()
    return {"success": True}
