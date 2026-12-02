import math
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.config import settings
from app.dependencies import get_db, require_admin
from app.services import audit, auth_epoch
from app.models.ai import AiTokenUsage
from app.models.lot import Lot
from app.models.user import User
from app.schemas.admin import (
    AiUsageBreakdownRow,
    AiUsageDailyRow,
    AiUsageRecord,
    AiUsageRecentResponse,
    AiUsageSummary,
    AiUsageTotals,
)

# All endpoints require an admin account (require_admin) — this is the
# admin-only console for AI token consumption / billing.
router = APIRouter(
    prefix="/api/admin/ai-usage",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
)


def _est_cost(prompt_tokens: int, completion_tokens: int) -> float:
    cost = (
        prompt_tokens / 1_000_000 * settings.AI_PRICE_INPUT_PER_1M
        + completion_tokens / 1_000_000 * settings.AI_PRICE_OUTPUT_PER_1M
    )
    return round(cost, 4)


def _paid(col):
    """Tokens of `col` billed by a paid API. Calls to the on-premise model are
    metered too, but cost nothing per call and must not be priced at DeepSeek's
    list rate."""
    return func.coalesce(func.sum(case((AiTokenUsage.model.like("deepseek%"), col), else_=0)), 0)


def _apply_site(query, site: str):
    """Scope AI usage to one AD site (廠區) via the analyzed lot's domain."""
    if site:
        query = query.join(Lot, AiTokenUsage.lot_id == Lot.id).filter(Lot.domain == site)
    return query


@router.get("/summary", response_model=AiUsageSummary)
def usage_summary(
    days: int = Query(30, ge=1, le=365, description="Days of daily trend"),
    site: str = Query("", description="AD site (廠區) filter"),
    db: Session = Depends(get_db),
):
    # All-time totals
    t = _apply_site(db.query(
        func.count(AiTokenUsage.id),
        func.coalesce(func.sum(AiTokenUsage.prompt_tokens), 0),
        func.coalesce(func.sum(AiTokenUsage.completion_tokens), 0),
        func.coalesce(func.sum(AiTokenUsage.total_tokens), 0),
        _paid(AiTokenUsage.prompt_tokens),
        _paid(AiTokenUsage.completion_tokens),
    ), site).one()
    totals = AiUsageTotals(
        calls=int(t[0] or 0),
        promptTokens=int(t[1] or 0),
        completionTokens=int(t[2] or 0),
        totalTokens=int(t[3] or 0),
        estCost=_est_cost(int(t[4] or 0), int(t[5] or 0)),
        currency=settings.AI_PRICE_CURRENCY,
    )

    def _breakdown(col) -> list[AiUsageBreakdownRow]:
        rows = (
            _apply_site(db.query(
                col,
                func.count(AiTokenUsage.id),
                func.coalesce(func.sum(AiTokenUsage.prompt_tokens), 0),
                func.coalesce(func.sum(AiTokenUsage.completion_tokens), 0),
                func.coalesce(func.sum(AiTokenUsage.total_tokens), 0),
                _paid(AiTokenUsage.prompt_tokens),
                _paid(AiTokenUsage.completion_tokens),
            ), site)
            .group_by(col)
            .order_by(func.sum(AiTokenUsage.total_tokens).desc())
            .all()
        )
        return [
            AiUsageBreakdownRow(
                key=str(r[0] or "unknown"),
                calls=int(r[1] or 0),
                promptTokens=int(r[2] or 0),
                completionTokens=int(r[3] or 0),
                totalTokens=int(r[4] or 0),
                estCost=_est_cost(int(r[5] or 0), int(r[6] or 0)),
            )
            for r in rows
        ]

    # Daily trend for the last `days`
    since = datetime.now() - timedelta(days=days - 1)
    day_col = func.date(AiTokenUsage.created_at)
    daily_rows = (
        _apply_site(db.query(
            day_col,
            func.count(AiTokenUsage.id),
            func.coalesce(func.sum(AiTokenUsage.total_tokens), 0),
        ).filter(AiTokenUsage.created_at >= since), site)
        .group_by(day_col)
        .order_by(day_col)
        .all()
    )
    daily = [
        AiUsageDailyRow(
            date=str(r[0]),
            calls=int(r[1] or 0),
            totalTokens=int(r[2] or 0),
        )
        for r in daily_rows
    ]

    return AiUsageSummary(
        totals=totals,
        byFeature=_breakdown(AiTokenUsage.feature),
        byModel=_breakdown(AiTokenUsage.model),
        daily=daily,
        currency=settings.AI_PRICE_CURRENCY,
    )


@router.get("/recent", response_model=AiUsageRecentResponse)
def usage_recent(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    site: str = Query("", description="AD site (廠區) filter"),
    db: Session = Depends(get_db),
):
    q = (
        db.query(AiTokenUsage, User.name, Lot.domain)
        .outerjoin(User, AiTokenUsage.user_id == User.id)
        .outerjoin(Lot, AiTokenUsage.lot_id == Lot.id)
    )
    if site:
        q = q.filter(Lot.domain == site)
    total = q.count()
    rows = (
        q.order_by(AiTokenUsage.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    items = [
        AiUsageRecord(
            id=u.id,
            feature=u.feature,
            model=u.model,
            promptTokens=u.prompt_tokens,
            completionTokens=u.completion_tokens,
            totalTokens=u.total_tokens,
            lang=u.lang,
            userName=name,
            lotId=u.lot_id,
            waferId=u.wafer_id,
            domain=domain,
            timestamp=u.created_at.strftime("%Y-%m-%d %H:%M") if u.created_at else "",
        )
        for u, name, domain in rows
    ]
    return AiUsageRecentResponse(
        items=items, total=total, page=page, pageSize=page_size,
        totalPages=math.ceil(total / page_size) if total > 0 else 0,
    )


@router.post("/logout-all")
def logout_all(note: str = Query("", description="為什麼，會寫進稽核紀錄"),
               db: Session = Depends(get_db),
               user: User = Depends(require_admin)):
    """Invalidate every token in circulation, including the caller's own.

    The web equivalent of scripts/logout_all.py, for when a site is found to be
    working under the wrong account and the fix cannot wait for a deploy.
    Nobody loses data — everyone lands on the login screen and signs in as
    themselves, which is the whole point.
    """
    before = auth_epoch.current(db)
    after = auth_epoch.bump(db, actor_id=user.id, note=note or "管理者手動")
    audit.record(db, user, "logout_all", audit.ACCOUNT, after,
                 summary="強制全員重新登入（epoch %d → %d）%s"
                         % (before, after, ("：" + note) if note else ""),
                 detail={"from": before, "to": after, "note": note or None})
    db.commit()
    return {"success": True, "epoch": after}
