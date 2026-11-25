# -*- coding: utf-8 -*-
"""Whether a lot's rules have changed since it was last judged.

徐州 added rules, looked at a lot already reviewed, saw the same result and
reported that rules "do not reach CP 審核". They do — on the next review. A
judgement is stored, not recomputed, and nothing said the rules behind it had
moved on. This says so; it never re-judges anything itself.

Compared per product, not by version number. The version is site-wide: any
change to any 型號 at 徐州 bumps it, so "judged on v158, now v162" would mark
every lot in the site after a single edit, and a reminder that is always on
is one nobody reads. Each version keeps the whole ruleset, so the rules this
product had then can be set beside the rules it has now.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.audit import LotJudgement
from app.models.product import Product
from app.models.review import ReviewRule, RuleRevision

_FIELDS = ("q1_lower", "q1_upper", "q2_lower", "q2_upper", "q3_lower", "q3_upper")


def _key(v):
    return None if v is None else round(float(v), 9)


def _shape(rows) -> dict:
    """{電性: its six limits} — the part of a ruleset judging depends on."""
    return {name: tuple(_key(get(f)) for f in _FIELDS) for name, get in rows}


class DriftChecker:
    """Answers for many lots at once, reading each version and each product's
    rules once — a page of lots shares a handful of both."""

    def __init__(self, db: Session):
        self.db = db
        self._snapshots: dict = {}
        self._current: dict = {}

    def _then(self, domain, version, product_code):
        key = (domain, version)
        if key not in self._snapshots:
            rev = (self.db.query(RuleRevision)
                   .filter(RuleRevision.domain == domain, RuleRevision.version == version)
                   .first())
            self._snapshots[key] = rev.snapshot if rev is not None else None
        snap = self._snapshots[key]
        if snap is None:
            return None
        return _shape((r.get("param_name"), r.get)
                      for r in snap if r.get("product_code") == product_code)

    def _now(self, product_id):
        if product_id not in self._current:
            rules = self.db.query(ReviewRule).filter(ReviewRule.product_id == product_id).all()
            self._current[product_id] = _shape(
                (r.param_name, (lambda f, r=r: getattr(r, f))) for r in rules)
        return self._current[product_id]

    def changed(self, lot, rule_version) -> bool | None:
        """True when this lot's product has different rules now than in the
        version it was judged on. None when that cannot be told — never
        judged, or judged before versions kept their rulesets — so the screen
        says nothing rather than guess."""
        if rule_version is None or lot.product_id is None:
            return None
        product = self.db.query(Product).filter(Product.id == lot.product_id).first()
        if product is None:
            return None
        then = self._then(lot.domain, rule_version, product.product_code)
        if then is None:
            return None
        return then != self._now(product.id)


def latest_rule_version(db: Session, lot_id: int) -> int | None:
    row = (db.query(LotJudgement.rule_version)
           .filter(LotJudgement.lot_id == lot_id)
           .order_by(LotJudgement.id.desc()).first())
    return row[0] if row else None
