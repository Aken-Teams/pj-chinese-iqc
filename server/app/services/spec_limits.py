"""The control lines for one test of a 型號, in the file's units.

For the box plots (強茂: 管制界線需包含 CP 規格、CP PAT 規格、QC 規、Probing
內規): the 內規 / QC limits of the rule that answers for this test - the
product's own rule, else its first finished-product group's - brought from the
測規's units to the file's (VBA 需乘上數值), and the PAT limits of the 型號's
latest control values. The CP spec itself is per lot and read by the caller.
"""
from __future__ import annotations

import json
from typing import Optional

from sqlalchemy.orm import Session

from app.models.pat import PatVersion
from app.models.review import ReviewRule


def _rule_for(db: Session, product_id: int, param: str) -> Optional[ReviewRule]:
    from app.services.param_resolve import resolve as resolve_params
    from app.services.review_engine import _aliases
    rules = (db.query(ReviewRule).filter(ReviewRule.product_id == product_id)
             .order_by(ReviewRule.group_id.isnot(None), ReviewRule.group_id, ReviewRule.id).all())
    if not rules:
        return None
    by_name: dict[str, ReviewRule] = {}
    for r in rules:
        by_name.setdefault(r.param_name, r)
    if param in by_name:
        return by_name[param]
    alias = _aliases(db, product_id).get(param)
    if alias in by_name:
        return by_name[alias]
    hit = resolve_params(by_name.keys(), [param]).get(param)
    return by_name.get(hit) if hit else None


def control_limits(db: Session, product_id: Optional[int], param: str) -> dict:
    out = {"patLower": None, "patUpper": None, "inLower": None, "inUpper": None,
           "qcLower": None, "qcUpper": None}
    if not product_id:
        return out
    rule = _rule_for(db, product_id, param)
    if rule is not None:
        from app.services.review_engine import _rule_limits
        (out["inLower"], out["inUpper"]), (out["qcLower"], out["qcUpper"]) = _rule_limits(rule)
    v = (db.query(PatVersion).filter(PatVersion.product_id == product_id)
         .order_by(PatVersion.version.desc()).first())
    if v is not None:
        lim = json.loads(v.limits or "{}").get(param)
        if lim:
            out["patLower"], out["patUpper"] = lim["lower"], lim["upper"]
    return out
