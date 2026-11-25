# -*- coding: utf-8 -*-
"""Telling CP 審核 that a lot's rules have changed since it was judged.

徐州 added rules, looked at a lot already reviewed, saw the same result, and
reported that rules "do not reach CP 審核". They do, on the next review; a
verdict is stored, not recomputed. Nothing said the rules behind it had moved.

A reminder only — nothing here re-judges a lot. And per product: the version
number is site-wide, so comparing it would flag every lot in the site after a
single edit to one 型號.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.audit import LotJudgement
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewRule, RuleRevision
from app.models.user import User
from app.models.vendor import Vendor
from app.routers.review import get_lot_results
from app.services.rule_drift import DriftChecker, latest_rule_version

SITE = "PJXZ"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Vendor(code="XRW", name="祥瑞微"))
    session.flush()
    yield session
    session.close()


def _snap(code, param, q1_lower=0.8, q1_upper=1.5, **more):
    row = {"product_code": code, "param_name": param, "q1_lower": q1_lower,
           "q1_upper": q1_upper, "q2_lower": None, "q2_upper": None,
           "q3_lower": None, "q3_upper": None}
    row.update(more)
    return row


def _setup(db, snapshot, version=158):
    """4845 judged on `version`, whose ruleset was `snapshot`."""
    p = Product(product_code="4845", vendor_id=1, domain=SITE)
    other = Product(product_code="4746", vendor_id=1, domain=SITE)
    db.add_all([p, other])
    db.flush()
    db.add(RuleRevision(domain=SITE, version=version, action="edit", snapshot=snapshot))
    lot = Lot(lot_id="APAJ98", product_id=p.id, domain=SITE, status="reviewed")
    db.add(lot)
    db.flush()
    db.add(LotJudgement(lot_id=lot.id, rule_version=version, judgement="PASS"))
    db.flush()
    return p, other, lot


def _rule(db, product, param, q1_lower=0.8, q1_upper=1.5, **more):
    r = ReviewRule(product_id=product.id, param_name=param,
                   q1_lower=q1_lower, q1_upper=q1_upper, **more)
    db.add(r)
    db.flush()
    return r


def _changed(db, lot):
    return DriftChecker(db).changed(lot, latest_rule_version(db, lot.id))


# ---------------------------------------------------------------------------

def test_rules_as_they_were_say_nothing(db):
    p, _, lot = _setup(db, [_snap("4845", "RDON3_1.8V")])
    _rule(db, p, "RDON3_1.8V")

    assert _changed(db, lot) is False


def test_a_rule_added_since_is_a_change(db):
    """徐州's case: rules added after APAJ98 had been reviewed."""
    p, _, lot = _setup(db, [])
    _rule(db, p, "RDON3_1.8V")

    assert _changed(db, lot) is True


def test_a_moved_limit_is_a_change(db):
    p, _, lot = _setup(db, [_snap("4845", "RDON3_1.8V")])
    _rule(db, p, "RDON3_1.8V", q1_upper=1.4)

    assert _changed(db, lot) is True


def test_a_special_limit_added_is_a_change(db):
    p, _, lot = _setup(db, [_snap("4845", "RDON3_1.8V")])
    _rule(db, p, "RDON3_1.8V", q3_upper=1.2)

    assert _changed(db, lot) is True


def test_a_rule_removed_since_is_a_change(db):
    p, _, lot = _setup(db, [_snap("4845", "RDON3_1.8V")])

    assert _changed(db, lot) is True


def test_another_products_rules_changing_says_nothing(db):
    """The reason it is per product: one edit to 4746 must not flag 4845."""
    p, other, lot = _setup(db, [_snap("4845", "RDON3_1.8V"), _snap("4746", "VTH1_250UA")])
    _rule(db, p, "RDON3_1.8V")
    _rule(db, other, "VTH1_250UA", q1_upper=9.9)

    assert _changed(db, lot) is False


def test_a_lot_never_judged_says_nothing(db):
    p = Product(product_code="4845", vendor_id=1, domain=SITE)
    db.add(p)
    db.flush()
    lot = Lot(lot_id="APAJ98", product_id=p.id, domain=SITE)
    db.add(lot)
    db.flush()

    assert _changed(db, lot) is None


def test_a_version_without_its_ruleset_says_nothing(db):
    """Judged before versions kept their rules: no telling, so no reminder."""
    p, _, lot = _setup(db, None)
    _rule(db, p, "RDON3_1.8V")

    assert _changed(db, lot) is None


# ---------------------------------------------------------------------------
# What CP 審核 receives
# ---------------------------------------------------------------------------

def test_the_lot_results_carry_the_reminder(db):
    p, _, lot = _setup(db, [])
    _rule(db, p, "RDON3_1.8V")
    user = User(employee_id="xz", name="測試員", password_hash="x", role="user", domain=SITE)
    db.add(user)
    db.flush()

    out = get_lot_results(lot.id, db=db, user=user)

    assert (out.ruleVersion, out.rulesChanged) == (158, True)


def test_reading_the_results_judges_nothing(db):
    """A reminder, never a re-review."""
    p, _, lot = _setup(db, [])
    _rule(db, p, "RDON3_1.8V")
    user = User(employee_id="xz", name="測試員", password_hash="x", role="user", domain=SITE)
    db.add(user)
    db.flush()

    get_lot_results(lot.id, db=db, user=user)

    assert db.query(LotJudgement).count() == 1
    assert latest_rule_version(db, lot.id) == 158
