"""規格查詢: everything the system holds for one chip, by WAF number or 型號.

強茂: 可依 Wafer Type 查詢產品測規、審核規格、PAT / SYL / SBL 規格與歷史紀錄.
One call gathers the 型號 and its chip number, the finished products the ERP
用料表 puts on it, the review rules (product and per finished product), the
die settings, and every PAT version.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.dependencies import can_see_all_domains, get_current_user, get_db
from app.models.erp_bom import ErpBomItem
from app.models.lot import Lot
from app.models.pat import PatVersion
from app.models.product import Product, ProductGroup
from app.models.review import ReviewRule
from app.models.user import User
from app.models.vendor import Vendor
from app.services.erp_bom import chip_model
from app.services.wafer_part import canonical, chip_base, same_chip

router = APIRouter(prefix="/api/spec-lookup", tags=["spec-lookup"])


def _num(v):
    return float(v) if v is not None else None


@router.get("")
def lookup(q: str = "", site: str = "", db: Session = Depends(get_db),
           user: User = Depends(get_current_user)):
    if can_see_all_domains(user):
        domain = site or None
    else:
        domain = user.domain
        if not domain:
            raise HTTPException(403, "帳號沒有廠區")
    text_q = q.strip()
    if len(text_q) < 2:
        return {"results": []}
    waf = canonical(text_q) if text_q.upper().startswith("WAF") else None

    pq = db.query(Product)
    if domain:
        pq = pq.filter(Product.domain == domain)
    conds = [Product.product_code.like(f"%{text_q}%")]
    if waf:
        conds.append(same_chip(Product.wafer_part_no, waf))
    # A WAF or chip model the ERP 用料表 knows names its 型號 too.
    eq = db.query(ErpBomItem.wafer_part_no, ErpBomItem.wafer_type)
    if domain:
        eq = eq.filter(ErpBomItem.domain == domain)
    erp_hits = eq.filter(or_(same_chip(ErpBomItem.wafer_part_no, waf) if waf else ErpBomItem.wafer_part_no == text_q,
                             ErpBomItem.wafer_type.like(f"%{text_q}%"))).distinct().limit(50).all()
    models = {chip_model(t) for _w, t in erp_hits if chip_model(t)}
    if models:
        conds.append(Product.product_code.in_(models))
    wafs = {chip_base(w) for w, _t in erp_hits if w}
    if wafs:
        conds.append(or_(*[same_chip(Product.wafer_part_no, w) for w in wafs]))
    products = pq.filter(or_(*conds)).order_by(Product.product_code).limit(10).all()

    results = []
    for p in products:
        vendor = db.get(Vendor, p.vendor_id) if p.vendor_id else None
        groups = {g.id: g for g in db.query(ProductGroup).filter(ProductGroup.product_id == p.id)}
        rules = (db.query(ReviewRule).filter(ReviewRule.product_id == p.id)
                 .order_by(ReviewRule.group_id.isnot(None), ReviewRule.group_id, ReviewRule.param_name).all())
        erp = []
        if p.wafer_part_no:
            erp = [{"productPartNo": r.product_part_no, "pjType": r.pj_type, "package": r.pj_package,
                    "docNo": r.doc_no}
                   for r in db.query(ErpBomItem).filter(ErpBomItem.domain == p.domain,
                                                        same_chip(ErpBomItem.wafer_part_no, p.wafer_part_no))
                   .order_by(ErpBomItem.pj_type).limit(200)]
        versions = (db.query(PatVersion).filter(PatVersion.product_id == p.id)
                    .order_by(PatVersion.version.desc()).all())
        lots = db.query(Lot).filter(Lot.product_id == p.id).count()
        results.append({
            "productId": p.id, "productCode": p.product_code, "domain": p.domain,
            "vendor": vendor.code if vendor else None, "vendorName": vendor.name if vendor else None,
            "waferPartNo": p.wafer_part_no, "totalDie": p.total_die, "edgeBins": p.edge_bins,
            "acceptYield": _num(p.accept_yield), "lots": lots,
            "groups": [{"id": g.id, "name": g.name,
                        "pjTypes": json.loads(g.pj_types) if g.pj_types else []} for g in groups.values()],
            "rules": [{"group": groups[r.group_id].name if r.group_id in groups else None,
                       "param": r.param_name,
                       "cp": [_num(r.q1_lower), _num(r.q1_upper)],
                       "inner": [_num(r.q2_lower), _num(r.q2_upper)],
                       "qc": [_num(r.q3_lower), _num(r.q3_upper)],
                       "scale": _num(r.scale)} for r in rules],
            "erp": erp,
            "pat": [{"version": v.version,
                     "calculatedAt": v.calculated_at.isoformat() if v.calculated_at else None,
                     "trigger": v.trigger, "lots": v.lots, "wafers": v.wafers, "syl": v.syl,
                     "sbl": json.loads(v.sbl or "{}"), "limits": json.loads(v.limits or "{}")}
                    for v in versions],
        })
    # A chip the ERP knows but no 型號 yet: say so rather than show nothing.
    if not results and erp_hits:
        results = [{"productId": None, "productCode": chip_model(t), "waferPartNo": w,
                    "erpOnly": True} for w, t in erp_hits[:10]]
    return {"results": results}
