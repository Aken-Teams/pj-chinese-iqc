from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.dependencies import get_db, get_current_user, assert_lot_visible, can_see_all_domains
from app.models.audit import LotJudgement
from app.models.review import ReviewThreshold
from app.models.user import User
from app.services.judgement import (
    classify, get_thresholds, judge_lot, level_gates, lot_yield,
)
from app.models.lot import Lot
from app.models.wafer import Wafer
from app.models.product import Product
from app.models.vendor import Vendor
from app.models.review import ReviewResult, ReviewRule
from app.models.spec import CpSpec
from app.models.die_data import DieData, ElectricalValue
from app.schemas.review import (
    GateOutcome,
    ParamLimits,
    ReviewExecuteRequest,
    LotReviewSummary,
    WaferReviewRow,
    WaferDetail,
    ElectricalParam,
    ReviewMatrix,
    MatrixWaferRow,
    MatrixCell,
    BatchReviewRequest,
    BatchReviewResponse,
    BatchReviewItem,
    ConfirmJudgementRequest,
    JudgementHistoryRow,
    ThresholdDelete,
    ThresholdResponse,
    ThresholdUpdate,
)
from app.services.review_engine import execute_review
from app.services.rule_drift import DriftChecker, latest_rule_version
from app.services import audit

router = APIRouter(prefix="/api/review", tags=["review"])


@router.post("/execute")
def run_review(req: ReviewExecuteRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Judge a lot against the rules as they stand now.

    Re-running is allowed — widening a limit that was wrong and re-judging is
    ordinary IQC work. What is not allowed is doing it invisibly. So:

      · a lot someone already confirmed needs `force`, and the confirmation is
        withdrawn rather than left sitting on top of a recomputed verdict;
      · every run appends to the lot's judgement history with the ruleset
        version behind it, so V1's verdict survives V2's.
    """
    lot = db.query(Lot).filter(Lot.id == req.lot_id).first()
    if not lot:
        raise HTTPException(404, "Lot not found")
    assert_lot_visible(lot, user)

    confirmed = lot.confirmed_judgement
    if confirmed and not req.force:
        # 409, not 403: the caller may do this, but not without saying so. The
        # body carries what would be undone so the dialog can state it.
        raise HTTPException(409, {
            "code": "confirmed_lot_rejudge",
            "confirmedJudgement": confirmed,
            "confirmedAt": lot.confirmed_at.isoformat() if lot.confirmed_at else None,
            "message": "此批次已有人確認判定，重新審核會撤銷該確認。",
        })

    note = None
    if confirmed:
        who = db.query(User).filter(User.id == lot.confirmed_by).first()
        note = "重新審核，撤銷 %s 的確認（%s）" % (
            who.name if who else "原確認人", _VERDICT_ZH.get(confirmed, confirmed))
        lot.confirmed_judgement = None
        lot.confirmed_by = None
        lot.confirmed_at = None
        lot.confirm_note = None
    if req.reason:
        note = ("%s；%s" % (note, req.reason)) if note else req.reason

    before = lot.judgement
    results = execute_review(db, req.lot_id, req.params)
    verdict, value = judge_lot(db, lot, user=user, note=note)
    # 強茂: recalculate PAT / SYL / SBL when enough lots have built up, then
    # judge this lot against it. Nothing happens on a site with PAT off.
    from app.services import pat as pat_service
    pat_service.run_for_lot(db, lot, user.id)

    moved = "" if before == verdict else "（原 %s）" % _VERDICT_ZH.get(before, before or "未判定")
    audit.record(
        db, user, "execute_review", audit.REVIEW, lot.id, domain=lot.domain,
        summary="%s 判定 %s%s" % (lot.lot_id, _VERDICT_ZH.get(verdict, verdict or "—"), moved),
        detail={"previous": before, "judgement": verdict, "judgedYield": value,
                "withdrewConfirmation": confirmed, "reason": req.reason},
    )
    db.commit()
    return {"success": True, "resultCount": len(results),
            "judgement": verdict, "judgedYield": value,
            "withdrewConfirmation": confirmed}


_VERDICT_ZH = {"PASS": "允收", "WARN": "警告", "HOLD": "異常"}


@router.get("/history/{lot_id}", response_model=list[JudgementHistoryRow])
def judgement_history(lot_id: int, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    """Every verdict this lot has carried, newest first.

    This is what makes a changed limit visible: two rows, two ruleset versions,
    two verdicts. Without it a re-judge looks like the only judgement there
    ever was.
    """
    lot = db.query(Lot).filter(Lot.id == lot_id).first()
    if not lot:
        raise HTTPException(404, "Lot not found")
    assert_lot_visible(lot, user)

    rows = (db.query(LotJudgement)
            .filter(LotJudgement.lot_id == lot_id)
            .order_by(LotJudgement.at.desc(), LotJudgement.id.desc())
            .all())
    return [JudgementHistoryRow(
        at=r.at.isoformat() if r.at else "",
        judgement=r.judgement,
        judgedYield=float(r.judged_yield) if r.judged_yield is not None else None,
        ruleVersion=r.rule_version,
        passMin=float(r.pass_min) if r.pass_min is not None else None,
        warnMin=float(r.warn_min) if r.warn_min is not None else None,
        basis=r.basis,
        by=r.judged_by_name,
        note=r.note,
    ) for r in rows]


@router.post("/execute-batch", response_model=BatchReviewResponse)
def run_batch_review(req: BatchReviewRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Run 執行審核 on many lots in one call. Each lot is independent: a failure
    (or a lot outside the caller's site) is recorded and skipped, not fatal."""
    items: list[BatchReviewItem] = []
    reviewed = failed = 0
    for lot_id in req.lot_ids:
        lot = db.query(Lot).filter(Lot.id == lot_id).first()
        if not lot or (not can_see_all_domains(user) and lot.domain != user.domain):
            items.append(BatchReviewItem(lotId=lot_id, success=False, error="not_found"))
            failed += 1
            continue
        if lot.confirmed_judgement:
            # A batch run is a bulk convenience; withdrawing someone's sign-off
            # is not something it should do to a lot nobody looked at. Those are
            # re-judged one at a time, with the dialog that explains it.
            items.append(BatchReviewItem(lotId=lot_id, success=False, error="confirmed"))
            failed += 1
            continue
        try:
            results = execute_review(db, lot_id)
            before = lot.judgement
            verdict, value = judge_lot(db, lot, user=user, note="批量審核")
            from app.services import pat as pat_service
            pat_service.run_for_lot(db, lot, user.id)
            audit.record(
                db, user, "execute_review", audit.REVIEW, lot.id, domain=lot.domain,
                summary="%s 批量判定 %s" % (lot.lot_id, _VERDICT_ZH.get(verdict, verdict or "—")),
                detail={"previous": before, "judgement": verdict,
                        "judgedYield": value, "batch": True},
            )
            db.commit()
            items.append(BatchReviewItem(lotId=lot_id, success=True, resultCount=len(results)))
            reviewed += 1
        except Exception as e:  # noqa: BLE001 — one bad lot must not abort the batch
            db.rollback()
            items.append(BatchReviewItem(lotId=lot_id, success=False, error=str(e)[:200]))
            failed += 1
    return BatchReviewResponse(reviewed=reviewed, failed=failed, results=items)


@router.get("/results/{lot_id}", response_model=LotReviewSummary)
def get_lot_results(lot_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    lot = db.query(Lot).filter(Lot.id == lot_id).first()
    if not lot:
        raise HTTPException(404, "Lot not found")
    assert_lot_visible(lot, user)

    product = db.query(Product).filter(Product.id == lot.product_id).first()
    vendor = db.query(Vendor).filter(Vendor.id == product.vendor_id).first() if product else None

    wafers = db.query(Wafer).filter(Wafer.lot_id == lot_id).order_by(Wafer.wafer_id).all()

    # Source-of-truth for rule availability: query review_rules table directly,
    # NOT inferred from yield values. Q1 also has a cp_specs fallback in the engine.
    has_q1_rules = False
    has_q2_rules = False
    has_q3_rules = False
    rule_rows = []
    if product:
        rule_rows = db.query(ReviewRule).filter(ReviewRule.product_id == product.id).all()
        for r in rule_rows:
            if r.q1_lower is not None or r.q1_upper is not None:
                has_q1_rules = True
            if r.q2_lower is not None or r.q2_upper is not None:
                has_q2_rules = True
            if r.q3_lower is not None or r.q3_upper is not None:
                has_q3_rules = True
        # Q1 can also come from cp_specs fallback
        if not has_q1_rules:
            from app.models.spec import CpSpec
            if db.query(CpSpec).filter(CpSpec.lot_id == lot_id).first():
                has_q1_rules = True

    wafer_rows = []
    total_dies = 0
    pass_min, warn_min, basis = get_thresholds(db, lot.domain)
    yield_sum = 0.0

    for w in wafers:
        total_dies += w.gross_die or 0
        bin1_yield_pct = float(w.bin1_yield or 0) * 100

        # Per-wafer Q yields = the true combined (die-intersection) yield computed
        # and stored by execute_review: the fraction of dies passing EVERY
        # parameter's limit at that Q level. This is the real wafer Q-level yield,
        # not a cross-parameter average (which produced the impossible "Q2 > Q1").
        # Null until the lot has been (re-)reviewed. Per-parameter yields for
        # pinpointing a drifting parameter are exposed in get_wafer_detail.
        q1 = float(w.q1_combined) * 100 if w.q1_combined is not None else None
        q2 = float(w.q2_combined) * 100 if w.q2_combined is not None else None
        q3 = float(w.q3_combined) * 100 if w.q3_combined is not None else None

        # Per wafer, on the site's own thresholds. Q1 is the basis where it
        # exists — it reproduces the bin yield, and it is the level both sites
        # agreed to judge on — with the bin yield standing in until a lot has
        # been reviewed and has a Q1 to read.
        basis_value = (q1 / 100) if (basis == "q1" and q1 is not None) else (bin1_yield_pct / 100)
        status = classify(basis_value, pass_min, warn_min) or "HOLD"

        yield_sum += bin1_yield_pct
        wafer_rows.append(WaferReviewRow(
            dbId=w.id,
            waferId=w.wafer_id,
            dieCount=w.gross_die or 0,
            bin1Yield=round(bin1_yield_pct, 2),
            q1Yield=round(q1, 2) if q1 is not None else None,
            q2Yield=round(q2, 2) if q2 is not None else None,
            q3Yield=round(q3, 2) if q3 is not None else None,
            status=status,
        ))

    avg_yield = yield_sum / len(wafers) if wafers else 0.0

    def compliance(flag: bool, getter) -> str:
        if not flag:
            return "N/A"
        vals = [getter(w) for w in wafer_rows]
        # If rules are declared but all wafers ended up None, treat as N/A
        nums = [v for v in vals if v is not None]
        if not nums:
            return "N/A"
        # Judged on the same cut-off as everything else on this page, rather
        # than a second hardcoded number.
        return "PASS" if all(v >= pass_min * 100 for v in nums) else "FAIL"

    q1_compliance = compliance(has_q1_rules, lambda w: w.q1Yield)
    q2_compliance = compliance(has_q2_rules, lambda w: w.q2Yield)
    q3_compliance = compliance(has_q3_rules, lambda w: w.q3Yield)

    # A lot that has not been through 執行審核 has no stored judgement, and the
    # bar would be blank on a page that is already showing a verdict per wafer.
    # Work it out live from whatever yields exist — the same call the review
    # would make — without writing it, so nothing is claimed as reviewed.
    # The grade actually readable for this lot. 徐州 judge on 特規, and a
    # product with no 特規 limits has nothing there to read, so the verdict
    # falls back to CP — the same fallback judge_lot makes. Worked out here too
    # so the bar can name the grade its figure really came from.
    basis_used = basis
    if basis != "q1" and lot_yield(db, lot, basis) is None:
        basis_used = "q1"

    judgement = lot.judgement
    judged_yield = float(lot.judged_yield) if lot.judged_yield is not None else None
    if judgement is None:
        judged_yield = lot_yield(db, lot, basis_used)
        judgement = classify(judged_yield, pass_min, warn_min)

    # Every extra bar this lot's vendor is held to, with the yield each one
    # read. Computed here rather than stored so it always reflects the bars as
    # they are now, the same way the verdict does when the review re-runs.
    vendor_code = vendor.code if vendor else None
    gate_rows = []
    for level, gate_pass, gate_warn in level_gates(db, lot):
        measured = lot_yield(db, lot, level)
        gate_rows.append(GateOutcome(
            vendorCode=vendor_code, level=level, value=measured,
            passMin=gate_pass, warnMin=gate_warn,
            verdict=classify(measured, gate_pass, gate_warn),
        ))

    confirmed_by = None
    if lot.confirmed_by:
        who = db.query(User).filter(User.id == lot.confirmed_by).first()
        confirmed_by = who.name if who else str(lot.confirmed_by)

    judged_on = latest_rule_version(db, lot.id)
    return LotReviewSummary(
        lotId=lot.lot_id,
        vendor=vendor.code if vendor else "",
        product=product.product_code if product else "",
        domain=lot.domain,
        waferCount=len(wafers),
        avgYield=round(avg_yield, 2),
        totalDies=total_dies,
        q1Compliance=q1_compliance,
        q2Compliance=q2_compliance,
        q3Compliance=q3_compliance,
        wafers=wafer_rows,
        judgement=judgement,
        judgedYield=judged_yield,
        # False while the lot still needs 執行審核: the verdict above is a live
        # reading, and Q1/Q2 columns stay N/A until the review has run.
        reviewed=(lot.status == "reviewed"),
        ruleCount=len(rule_rows),
        gates=gate_rows,
        passMin=pass_min,
        warnMin=warn_min,
        basis=basis_used,
        basisFellBack=(basis_used != basis),
        cpYield=lot_yield(db, lot, "q1"),
        confirmedJudgement=lot.confirmed_judgement,
        confirmedBy=confirmed_by,
        confirmedAt=lot.confirmed_at.isoformat() if lot.confirmed_at else None,
        confirmNote=lot.confirm_note,
        ruleVersion=judged_on,
        rulesChanged=(DriftChecker(db).changed(lot, judged_on)
                      if lot.status == "reviewed" else None),
    )


@router.get("/results/{lot_id}/wafer/{wafer_id}", response_model=WaferDetail)
def get_wafer_detail(lot_id: int, wafer_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    lot = db.query(Lot).filter(Lot.id == lot_id).first()
    if not lot:
        raise HTTPException(404, "Lot not found")
    assert_lot_visible(lot, user)

    wafer = db.query(Wafer).filter(Wafer.lot_id == lot_id, Wafer.wafer_id == wafer_id).first()
    if not wafer:
        raise HTTPException(404, "Wafer not found")

    total = wafer.gross_die or 0
    bin1 = wafer.bin1_count or 0
    yield_pct = float(wafer.bin1_yield or 0) * 100

    # Get review results for all params
    results = db.query(ReviewResult).filter(ReviewResult.wafer_id == wafer.id).all()

    params = []
    for r in results:
        # Check if max is near spec limit (warning)
        max_warning = False  # Could check against cp_specs
        # Per-item yields straight from the engine's per-(wafer, param) result —
        # no cross-parameter aggregation, so a drifting item is visible on its
        # own row. None means "no rule for this Q level" (distinct from 0%).
        params.append(ElectricalParam(
            param=r.param_name,
            avg=f"{float(r.average or 0):.2f}",
            stdev=f"{float(r.stdev or 0):.2f}",
            min=f"{float(r.min_val or 0):.2f}",
            max=f"{float(r.max_val or 0):.2f}",
            maxWarning=max_warning,
            q1Yield=round(float(r.q1_yield) * 100, 2) if r.q1_yield is not None else None,
            q2Yield=round(float(r.q2_yield) * 100, 2) if r.q2_yield is not None else None,
            q3Yield=round(float(r.q3_yield) * 100, 2) if r.q3_yield is not None else None,
            p05=f"{float(r.p05):.2f}" if r.p05 is not None else None,
            p95=f"{float(r.p95):.2f}" if r.p95 is not None else None,
        ))

    from app.services.review_engine import yield_base
    product = lot.product
    adjusted = product is not None and (product.total_die or product.edge_bins)

    return WaferDetail(
        waferId=wafer.wafer_id,
        lotId=lot.lot_id,
        totalDies=total,
        bin1Pass=bin1,
        bin1Yield=round(yield_pct, 2),
        failCount=total - bin1,
        electricalParams=params,
        edgeDie=wafer.edge_die if adjusted else None,
        yieldBase=yield_base(total, product.total_die, wafer.edge_die or 0) if adjusted else None,
    )


@router.get("/matrix/{lot_id}", response_model=ReviewMatrix)
def get_review_matrix(lot_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Per-electrical-item yield matrix for a whole lot: one row per wafer, and
    Q1/Q2/Q3 yields for every parameter. No combined yield — this is the 徐州
    layout so a single drifting parameter is pinpointed instead of collapsing
    the whole wafer to one misleading number."""
    lot = db.query(Lot).filter(Lot.id == lot_id).first()
    if not lot:
        raise HTTPException(404, "Lot not found")
    assert_lot_visible(lot, user)

    wafers = db.query(Wafer).filter(Wafer.lot_id == lot_id).order_by(Wafer.wafer_id).all()
    wafer_ids = [w.id for w in wafers]

    # One query for all per-(wafer, param) results in the lot, indexed for lookup.
    results = (
        db.query(ReviewResult).filter(ReviewResult.wafer_id.in_(wafer_ids)).all()
        if wafer_ids else []
    )
    by_wafer: dict[int, dict[str, ReviewResult]] = {}
    param_set: set[str] = set()
    for rr in results:
        by_wafer.setdefault(rr.wafer_id, {})[rr.param_name] = rr
        param_set.add(rr.param_name)
    params = sorted(param_set)

    def pct(v):
        return round(float(v) * 100, 2) if v is not None else None

    # The limits behind every column: the site's rule where there is one, the
    # CP file's own where there is not, and the file's figures either way so a
    # rule that disagrees with the file can be seen to disagree.
    product_id = lot.product_id
    rule_map = {r.param_name: r for r in
                db.query(ReviewRule).filter(ReviewRule.product_id == product_id).all()}
    spec_map = {s.param_name: s for s in
                db.query(CpSpec).filter(CpSpec.lot_id == lot_id).all()}

    def num(v):
        return float(v) if v is not None else None

    limits = []
    for p in params:
        rule, spec = rule_map.get(p), spec_map.get(p)
        has_rule_q1 = bool(rule and (rule.q1_lower is not None or rule.q1_upper is not None))
        limits.append(ParamLimits(
            param=p,
            q1Lower=num(rule.q1_lower) if has_rule_q1 else num(spec.lower_limit if spec else None),
            q1Upper=num(rule.q1_upper) if has_rule_q1 else num(spec.upper_limit if spec else None),
            q2Lower=num(rule.q2_lower) if rule else None,
            q2Upper=num(rule.q2_upper) if rule else None,
            q3Lower=num(rule.q3_lower) if rule else None,
            q3Upper=num(rule.q3_upper) if rule else None,
            q1Source=("rule" if has_rule_q1 else ("file" if spec else None)),
            fileLower=num(spec.lower_limit) if spec else None,
            fileUpper=num(spec.upper_limit) if spec else None,
            unit=(spec.unit if spec else None),
        ))

    rows = []
    for w in wafers:
        pmap = by_wafer.get(w.id, {})
        cells = []
        for p in params:
            rr = pmap.get(p)
            cells.append(MatrixCell(
                q1=pct(rr.q1_yield) if rr else None,
                q2=pct(rr.q2_yield) if rr else None,
                q3=pct(rr.q3_yield) if rr else None,
                avg=float(rr.average) if rr and rr.average is not None else None,
                minVal=float(rr.min_val) if rr and rr.min_val is not None else None,
                maxVal=float(rr.max_val) if rr and rr.max_val is not None else None,
                stdev=float(rr.stdev) if rr and rr.stdev is not None else None,
                p05=float(rr.p05) if rr and rr.p05 is not None else None,
                p95=float(rr.p95) if rr and rr.p95 is not None else None,
            ))
        rows.append(MatrixWaferRow(
            waferId=w.wafer_id,
            bin1Yield=round(float(w.bin1_yield or 0) * 100, 2),
            cells=cells,
        ))

    return ReviewMatrix(params=params, wafers=rows, limits=limits)


@router.post("/confirm")
def confirm_judgement(
    req: ConfirmJudgementRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Record a person's decision on a lot.

    The system flags; a person decides. The decision is stored separately from
    `judgement` so re-running the review recomputes the suggestion without
    touching what someone signed off. Passing null withdraws a confirmation.
    """
    lot = db.query(Lot).filter(Lot.id == req.lot_id).first()
    if not lot:
        raise HTTPException(404, "Lot not found")
    assert_lot_visible(lot, user)

    if req.judgement is not None and req.judgement not in ("PASS", "WARN", "HOLD"):
        raise HTTPException(400, "judgement must be PASS, WARN, HOLD or null")

    # Anything but a plain PASS on a lot the system also passed needs the
    # reason written down (強茂: 判定異常時需輸入異常原因) - holding a lot, or
    # overruling the system either way, is what a later reader asks about.
    if req.judgement is not None and not (req.note or "").strip() and (
            req.judgement != "PASS" or (lot.judgement or "PASS") != "PASS"):
        raise HTTPException(400, {"code": "reason_required",
                                  "message": "判定異常或與系統判定不同時，請輸入原因"})

    was = lot.confirmed_judgement
    lot.confirmed_judgement = req.judgement
    lot.confirm_note = (req.note or "").strip() or None
    if req.judgement is None:
        lot.confirmed_by = None
        lot.confirmed_at = None
    else:
        lot.confirmed_by = user.id
        lot.confirmed_at = datetime.utcnow()

    if req.judgement is None:
        summary = "%s 撤銷確認（原 %s）" % (lot.lot_id, _VERDICT_ZH.get(was, was or "—"))
    else:
        agrees = "" if req.judgement == lot.judgement else \
            "，與系統判定 %s 不同" % _VERDICT_ZH.get(lot.judgement, lot.judgement or "—")
        summary = "%s 確認判定 %s%s" % (
            lot.lot_id, _VERDICT_ZH.get(req.judgement, req.judgement), agrees)
    audit.record(db, user, "confirm_judgement", audit.REVIEW, lot.id,
                 summary=summary, domain=lot.domain,
                 detail={"from": was, "to": req.judgement,
                         "systemJudgement": lot.judgement, "note": req.note})
    db.commit()
    return {
        "success": True,
        "confirmedJudgement": lot.confirmed_judgement,
        "confirmedBy": user.name,
        "confirmedAt": lot.confirmed_at.isoformat() if lot.confirmed_at else None,
    }


@router.get("/thresholds", response_model=list[ThresholdResponse])
def list_thresholds(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """The PASS/WARN cut-offs. A site user sees their own row and the global
    fallback; an admin sees every site's."""
    q = db.query(ReviewThreshold)
    if not can_see_all_domains(user):
        q = q.filter(ReviewThreshold.domain.in_([user.domain, None]))
    rows = q.order_by(ReviewThreshold.domain.is_(None),
                      ReviewThreshold.domain,
                      ReviewThreshold.level).all()
    codes = {v.id: v.code for v in db.query(Vendor).all()}
    return [ThresholdResponse(domain=t.domain, passMin=float(t.pass_min),
                              warnMin=float(t.warn_min), basis=t.basis or "q1",
                              vendorCode=codes.get(t.vendor_id), level=t.level)
            for t in rows]


@router.put("/thresholds", response_model=ThresholdResponse)
def update_threshold(
    req: ThresholdUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Move one site's cut-offs. Only an admin may edit another site's."""
    domain = req.domain
    if not can_see_all_domains(user) and domain != user.domain:
        raise HTTPException(403, "Cannot edit another site's thresholds")
    if not (0 < req.warnMin <= req.passMin <= 1):
        raise HTTPException(
            400, "Thresholds must satisfy 0 < WARN <= PASS <= 1 (fractions, not percent)")

    vendor_id = _vendor_id_for(db, req.vendorCode)
    if req.level is not None and req.level not in ("q1", "q2", "q3"):
        raise HTTPException(400, "level must be one of q1, q2, q3")
    # Which grade this site judges on. 無錫 read CP; 徐州 asked for 特規,
    # which is the grade they actually accept on.
    if req.basis not in ("q1", "q2", "q3", "bin1"):
        raise HTTPException(400, "basis must be one of q1, q2, q3, bin1")
    if req.vendorCode and req.level is None:
        raise HTTPException(
            400, "A per-vendor bar must say which grade it applies to (level)")

    row = _find_threshold(db, domain, vendor_id, req.level)
    created = row is None
    if row is None:
        row = ReviewThreshold(domain=domain, vendor_id=vendor_id, level=req.level)
        db.add(row)
    before = {"passMin": None if created else float(row.pass_min),
              "warnMin": None if created else float(row.warn_min),
              "basis": None if created else row.basis}
    row.pass_min = req.passMin
    row.warn_min = req.warnMin
    row.basis = req.basis
    row.updated_by = user.id
    row.updated_at = datetime.utcnow()

    # Moving a cut-off re-judges nothing by itself, but it changes what every
    # later judgement means — so it belongs in the same trail as a limit edit.
    scope = req.vendorCode + " " + (req.level or "") if req.vendorCode else "廠區門檻"
    after = {"passMin": req.passMin, "warnMin": req.warnMin, "basis": req.basis}
    changed = audit.diff(before, after, ["passMin", "warnMin", "basis"])
    audit.record(db, user, "update_threshold", audit.THRESHOLD,
                 "%s/%s/%s" % (domain, req.vendorCode or "-", req.level or "-"),
                 summary="%s %s" % (scope, "新增" if created else audit.describe(changed)),
                 domain=domain, detail={"created": created, "changes": changed,
                                        "vendorCode": req.vendorCode, "level": req.level})
    db.commit()
    codes = {v.id: v.code for v in db.query(Vendor).all()}
    return ThresholdResponse(domain=row.domain, passMin=float(row.pass_min),
                             warnMin=float(row.warn_min), basis=row.basis,
                             vendorCode=codes.get(row.vendor_id), level=row.level)


@router.delete("/thresholds", status_code=204)
def delete_threshold(
    req: ThresholdDelete,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Remove a per-vendor gate. A site's own row cannot be deleted — without
    it there is nothing to judge on."""
    if not can_see_all_domains(user) and req.domain != user.domain:
        raise HTTPException(403, "Cannot edit another site's thresholds")
    if req.level is None:
        raise HTTPException(400, "A site's own thresholds cannot be removed")
    row = _find_threshold(db, req.domain, _vendor_id_for(db, req.vendorCode), req.level)
    if row is not None:
        audit.record(db, user, "delete_threshold", audit.THRESHOLD,
                     "%s/%s/%s" % (req.domain, req.vendorCode or "-", req.level or "-"),
                     summary="移除 %s %s 的門檻（原 %.4g / %.4g）"
                             % (req.vendorCode or "-", req.level,
                                float(row.pass_min), float(row.warn_min)),
                     domain=req.domain,
                     detail={"passMin": float(row.pass_min),
                             "warnMin": float(row.warn_min), "basis": row.basis})
        db.delete(row)
        db.commit()


def _vendor_id_for(db: Session, code: str | None) -> int | None:
    if not code:
        return None
    vendor = db.query(Vendor).filter(Vendor.code == code).first()
    if vendor is None:
        raise HTTPException(400, f"Vendor {code} not found")
    return vendor.id


def _find_threshold(db: Session, domain, vendor_id, level):
    """NULL is not a value SQL compares with `=`, so each null part of the key
    has to be matched with IS NULL or the site's own row is never found again
    and a duplicate is written on every save."""
    q = db.query(ReviewThreshold).filter(
        ReviewThreshold.domain == domain if domain is not None
        else ReviewThreshold.domain.is_(None),
        ReviewThreshold.vendor_id == vendor_id if vendor_id is not None
        else ReviewThreshold.vendor_id.is_(None),
        ReviewThreshold.level == level if level is not None
        else ReviewThreshold.level.is_(None),
    )
    return q.first()


@router.get("/groups/{lot_id}")
def get_group_results(lot_id: int, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    """內規 / QC yields per 成品群組 (強茂's Yield Result sheet).

    Per group: each parameter's lot yield (wafer average), each wafer's
    combined yield, and PASS / FAIL - the lot's combined QC yield (內規 when
    the group has no QC limits) against the chip's 允收良率, or the site's
    PASS line when the product sets none. Empty when the product has no groups.
    """
    from app.models.product import ProductGroup
    from app.models.review import ReviewGroupResult
    from app.services.judgement import get_thresholds

    lot = db.query(Lot).filter(Lot.id == lot_id).first()
    if not lot:
        raise HTTPException(404, "Lot not found")
    assert_lot_visible(lot, user)
    groups = (db.query(ProductGroup).filter(ProductGroup.product_id == lot.product_id)
              .order_by(ProductGroup.sort_order, ProductGroup.name).all()) if lot.product_id else []
    if not groups:
        return {"groups": [], "acceptYield": None}
    wafers = db.query(Wafer).filter(Wafer.lot_id == lot.id).order_by(Wafer.wafer_id).all()
    names = {w.id: w.wafer_id for w in wafers}
    rows = (db.query(ReviewGroupResult)
            .filter(ReviewGroupResult.wafer_id.in_(list(names) or [0])).all())
    accept = lot.product.accept_yield if lot.product is not None else None
    if accept is None:
        accept = get_thresholds(db, lot.domain)[0]

    def avg(vals):
        vals = [float(v) for v in vals if v is not None]
        return round(sum(vals) / len(vals) * 100, 2) if vals else None

    out = []
    for g in groups:
        mine = [r for r in rows if r.group_id == g.id]
        params: dict[str, list] = {}
        for r in mine:
            if r.param_name is not None:
                params.setdefault(r.param_name, []).append(r)
        combined = sorted((r for r in mine if r.param_name is None),
                          key=lambda r: names.get(r.wafer_id, ""))
        q2, q3 = avg(r.q2_yield for r in combined), avg(r.q3_yield for r in combined)
        basis = q3 if q3 is not None else q2
        # Each finished product its own 允收良率 (VBA, migration 039).
        g_accept = float(g.accept_yield) if getattr(g, "accept_yield", None) is not None else accept
        out.append({
            "groupId": g.id,
            "name": g.name,
            "q2Yield": q2,
            "q3Yield": q3,
            "acceptYield": round(g_accept * 100, 2),
            "verdict": None if basis is None else ("PASS" if basis >= g_accept * 100 else "FAIL"),
            "params": [{"param": p, "q2Yield": avg(r.q2_yield for r in rs),
                        "q3Yield": avg(r.q3_yield for r in rs)}
                       for p, rs in sorted(params.items())],
            "wafers": [{"waferId": names.get(r.wafer_id),
                        "q2Yield": avg([r.q2_yield]), "q3Yield": avg([r.q3_yield])}
                       for r in combined],
        })
    return {"groups": out, "acceptYield": round(accept * 100, 2)}
