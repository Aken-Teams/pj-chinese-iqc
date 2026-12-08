"""PAT / SYL / SBL: site settings, a 型號's versions, a lot's result."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.dependencies import assert_lot_visible, can_see_all_domains, get_current_user, get_db
from app.models.lot import Lot
from app.models.pat import PatSetting, PatVersion
from app.models.product import Product
from app.models.user import User
from app.services import audit
from app.services import pat as pat_service

router = APIRouter(prefix="/api/pat", tags=["pat"])


def _domain(user: User, site: str) -> str:
    if can_see_all_domains(user):
        if not site:
            raise HTTPException(400, "請指定廠區")
        return site
    if not user.domain:
        raise HTTPException(403, "帳號沒有廠區")
    return user.domain


def _setting_out(s: PatSetting | None, domain: str) -> dict:
    return {"domain": domain, "enabled": bool(s and s.enabled),
            "minLots": s.min_lots if s else 10, "minWafers": s.min_wafers if s else 240,
            "patSigma": float(s.pat_sigma) if s else 6.0,
            "limitSigma": float(s.limit_sigma) if s else 4.0}


@router.get("/settings")
def get_settings(site: str = "", db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    domain = _domain(user, site)
    return _setting_out(db.get(PatSetting, domain), domain)


class SettingsUpdate(BaseModel):
    site: str = ""
    enabled: bool
    minLots: int = 10
    minWafers: int = 240
    patSigma: float = 6
    limitSigma: float = 4


@router.put("/settings")
def put_settings(req: SettingsUpdate, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    domain = _domain(user, req.site)
    if req.minLots < 1 or req.minWafers < 1 or req.patSigma <= 0 or req.limitSigma <= 0:
        raise HTTPException(400, "批數、片數與倍數都要大於 0")
    row = db.get(PatSetting, domain)
    before = _setting_out(row, domain)
    if row is None:
        row = PatSetting(domain=domain)
        db.add(row)
    row.enabled, row.min_lots, row.min_wafers = req.enabled, req.minLots, req.minWafers
    row.pat_sigma, row.limit_sigma, row.updated_by = req.patSigma, req.limitSigma, user.id
    after = _setting_out(row, domain)
    audit.record(db, user, "update_pat_settings", audit.THRESHOLD, None, domain=domain,
                 summary="PAT 設定：%s，%d 批 / %d 片重算，PAT ±%gσ、SYL/SBL %gσ" % (
                     "開" if req.enabled else "關", req.minLots, req.minWafers,
                     req.patSigma, req.limitSigma),
                 detail={"before": before, "after": after})
    db.commit()
    return after


def _version_out(v: PatVersion) -> dict:
    return {"id": v.id, "version": v.version,
            "calculatedAt": v.calculated_at.isoformat() if v.calculated_at else None,
            "trigger": v.trigger, "lots": v.lots, "wafers": v.wafers,
            "lotIds": json.loads(v.lot_ids or "[]"),
            "limits": json.loads(v.limits or "{}"), "syl": v.syl,
            "sbl": json.loads(v.sbl or "{}"), "settings": json.loads(v.settings or "{}")}


def _product(db: Session, product_id: int, user: User) -> Product:
    p = db.get(Product, product_id)
    if p is None or (not can_see_all_domains(user) and p.domain != user.domain):
        raise HTTPException(404, "找不到型號")
    return p


@router.get("/product/{product_id}")
def product_versions(product_id: int, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    """Every version of a 型號's control values, newest first, and how far the
    lots since the last one are from the next."""
    p = _product(db, product_id, user)
    s = db.get(PatSetting, p.domain) if p.domain else None
    pending = pat_service.pending_lots(db, p)
    lot_codes = {l.id: l.lot_id for l in db.query(Lot.id, Lot.lot_id)
                 .filter(Lot.product_id == p.id)}
    versions = [_version_out(v) for v in
                db.query(PatVersion).filter(PatVersion.product_id == p.id)
                .order_by(PatVersion.version.desc())]
    for v in versions:
        v["lotCodes"] = [lot_codes.get(i, str(i)) for i in v["lotIds"]]
    return {"productCode": p.product_code, "settings": _setting_out(s, p.domain or ""),
            "pending": {"lots": len(pending),
                        "wafers": pat_service._wafer_count(db, [l.id for l in pending]),
                        "lotCodes": [l.lot_id for l in pending]},
            "versions": versions}


@router.post("/product/{product_id}/recalculate")
def recalculate(product_id: int, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    """Calculate now from the lots since the last version, without waiting for
    the minimum (e.g. the first base from fewer lots)."""
    p = _product(db, product_id, user)
    lots = pat_service.pending_lots(db, p)
    if not lots:
        raise HTTPException(400, "沒有新的批次可以計算")
    v = pat_service.calculate(db, p, lots, trigger="manual", user_id=user.id)
    audit.record(db, user, "recalculate_pat", audit.RULE, p.id, domain=p.domain,
                 summary="%s PAT 管制值 V%d（%d 批、%d 片，手動）" % (
                     p.product_code, v.version, v.lots, v.wafers),
                 detail={"version": v.version, "lots": json.loads(v.lot_ids)})
    db.commit()
    return _version_out(v)


@router.get("/lot/{lot_id}")
def lot_result(lot_id: int, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    lot = db.get(Lot, lot_id)
    if lot is None:
        raise HTTPException(404, "Lot not found")
    assert_lot_visible(lot, user)
    if not pat_service.enabled(db, lot.domain):
        return {"status": "off"}
    if not lot.pat_result:
        return {"status": "not_run"}
    return json.loads(lot.pat_result)
