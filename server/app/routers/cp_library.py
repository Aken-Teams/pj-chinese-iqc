"""CP 規格庫: the CP limits each product's files have carried, lot by lot.

Every upload already stores the limits its CP file printed (cp_specs). Here
they are gathered per product and 測項: each distinct (lower, upper) with how
many lots carried it and the newest of them. When lots disagree, a person
chooses which to adopt as the product's CP-level rule (PRD 3.2: 同一 Wafer Type
各批 CP 上下限不同時，由人工決定採用何者).
"""
from __future__ import annotations

from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.dependencies import get_current_user, get_db, scope_products_by_domain
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.spec import CpSpec
from app.models.user import User
from app.services import audit

router = APIRouter(prefix="/api/cp-library", tags=["cp-library"])


def _product(db: Session, product_id: int, user: User) -> Product:
    p = scope_products_by_domain(db.query(Product).filter(Product.id == product_id), user).first()
    if p is None:
        raise HTTPException(404, "找不到型號")
    return p


def _key(v):
    return None if v is None else round(float(v), 9)


@router.get("/{product_id}")
def library(product_id: int, db: Session = Depends(get_db),
            user: User = Depends(get_current_user)):
    product = _product(db, product_id, user)
    rows = (db.query(CpSpec, Lot)
            .join(Lot, CpSpec.lot_id == Lot.id)
            .filter(Lot.product_id == product.id)
            .all())
    variants: dict[str, dict] = defaultdict(dict)
    for spec, lot in rows:
        if spec.lower_limit is None and spec.upper_limit is None:
            continue
        k = (_key(spec.lower_limit), _key(spec.upper_limit))
        v = variants[spec.param_name].setdefault(k, {
            "lower": k[0], "upper": k[1], "unit": spec.unit, "lots": 0,
            "latest_lot": None, "latest_at": None})
        v["lots"] += 1
        when = lot.test_date or lot.upload_time
        if v["latest_at"] is None or (when and when > v["latest_at"]):
            v["latest_at"], v["latest_lot"] = when, lot.lot_id
    rules = {r.param_name: r for r in db.query(ReviewRule)
             .filter(ReviewRule.product_id == product.id, ReviewRule.group_id.is_(None))}
    out = []
    for param in sorted(variants):
        vs = sorted(variants[param].values(), key=lambda x: (-x["lots"], str(x["latest_at"])))
        rule = rules.get(param)
        current = [rule.q1_lower, rule.q1_upper] if rule else None
        out.append({
            "param": param,
            "variants": [{**v, "latest_at": v["latest_at"].isoformat() if v["latest_at"] else None}
                         for v in vs],
            "conflict": len(vs) > 1,
            "current": current,
            "adopted": bool(rule) and (_key(rule.q1_lower), _key(rule.q1_upper))
                       in {(v["lower"], v["upper"]) for v in vs},
        })
    return {"product_code": product.product_code, "params": out}


class AdoptItem(BaseModel):
    param: str
    lower: float | None = None
    upper: float | None = None


class AdoptRequest(BaseModel):
    items: list[AdoptItem]


@router.post("/{product_id}/adopt")
def adopt(product_id: int, req: AdoptRequest, db: Session = Depends(get_db),
          user: User = Depends(get_current_user)):
    """Set the chosen CP limits as the product's CP-level (q1) rules."""
    from app.routers.rules import _file_revision, _rules_count
    product = _product(db, product_id, user)
    if not req.items:
        raise HTTPException(400, "沒有選擇任何測項")
    before = _rules_count(db, product.domain)
    changes = []
    for it in req.items:
        rule = (db.query(ReviewRule)
                .filter(ReviewRule.product_id == product.id, ReviewRule.param_name == it.param,
                        ReviewRule.group_id.is_(None)).first())
        if rule is None:
            rule = ReviewRule(product_id=product.id, param_name=it.param, created_by=user.id)
            db.add(rule)
            old = None
        else:
            old = [rule.q1_lower, rule.q1_upper]
        rule.q1_lower, rule.q1_upper = it.lower, it.upper
        changes.append({"product_code": product.product_code, "param": it.param,
                        "q1": [it.lower, it.upper], "before": old})
    version = _file_revision(db, user, product.domain, "edit", before,
                             _rules_count(db, product.domain),
                             "CP 規格庫採用 %s 的 %d 個測項" % (product.product_code, len(changes)),
                             changes)
    audit.record(db, user, "adopt_cp_specs", audit.RULE, product.id, domain=product.domain,
                 summary="%s 採用 CP 規格 %d 項（V%d）" % (product.product_code, len(changes), version),
                 detail={"changes": changes})
    db.commit()
    return {"version": version, "adopted": len(changes)}
