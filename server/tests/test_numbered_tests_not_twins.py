# -*- coding: utf-8 -*-
"""Two CP test names are two tests, whatever they share.

The twin matcher pairs names by family and bias so a datasheet heading
("VTH  @250uA") finds the test it means ("VTH1_250uA&Bin6"). It ignores the test
number and the sign, which is right for that and wrong between two test names:
VTH1_250UA and VTH2_250UA, or IGS1_12V&Bin3 and IGS2_-12V&Bin3, read as one.

The Excel import folds twins — keeps one rule and deletes the rest — so a sheet
row for one of those tests deleted the other's rule without a word. 台灣廠's
JI30050A carries three such pairs today, all six measured tests.

What holds now: a rule named after a test is never folded away.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.user import User
from app.models.vendor import Vendor
from app.routers.rules import _fold_twins, import_confirm
from app.schemas.rules import RuleImportItem, RulesImportConfirmRequest
from app.services.param_resolve import is_heading, same_measurement

# JI30050A's rules at PANJIT, as they stand.
JI30050A_PAIRS = [("IGS1_12V&Bin3", "IGS2_-12V&Bin3"),
                  ("IDS0_24V&Bin4", "IDS2_24V&Bin4"),
                  ("IGS3_10V&Bin3", "IGS4_-10V&Bin3")]


# ---------------------------------------------------------------------------
# The matcher
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("a,b", JI30050A_PAIRS + [("VTH1_250UA", "VTH2_250UA")])
def test_two_test_names_are_not_one_measurement(a, b):
    assert same_measurement(a, [b]) is None
    assert same_measurement(b, [a]) is None


def test_a_heading_still_finds_its_test():
    """What the matcher is for, unchanged."""
    assert same_measurement("VTH  @250uA", ["VTH1_250uA&Bin6"]) == "VTH1_250uA&Bin6"


def test_a_test_still_finds_its_heading():
    assert same_measurement("VTH1_250uA&Bin6", ["VTH  @250uA"]) == "VTH  @250uA"


def test_a_test_name_is_itself():
    assert same_measurement("IGS1_12V&Bin3", ["IGS1_12V&Bin3"]) == "IGS1_12V&Bin3"


@pytest.mark.parametrize("name,heading", [
    ("VTH  @250uA", True), ("RDSON @10V", True),
    ("VTH1_250uA&Bin6", False), ("IGS2_-12V&Bin3", False), ("", False), (None, False)])
def test_what_counts_as_a_heading(name, heading):
    assert is_heading(name) is heading


# ---------------------------------------------------------------------------
# Folding, on a real database
# ---------------------------------------------------------------------------

@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Vendor(code="JJW", name="捷捷微"))
    session.flush()
    yield session
    session.close()


def _product(db, names, code="JI30050A", domain="PANJIT"):
    p = Product(product_code=code, vendor_id=1, domain=domain)
    db.add(p)
    db.flush()
    rules = {}
    for n in names:
        r = ReviewRule(product_id=p.id, param_name=n, q1_lower=0.0, q1_upper=1.0)
        db.add(r)
        rules[n] = r
    db.flush()
    return p, rules


def _names(db, p):
    return sorted(r.param_name for r in
                  db.query(ReviewRule).filter(ReviewRule.product_id == p.id).all())


@pytest.mark.parametrize("a,b", JI30050A_PAIRS)
def test_folding_one_test_leaves_the_other(db, a, b):
    p, rules = _product(db, [a, b])

    _fold_twins(db, p.id, a, rules[a])
    db.flush()

    assert _names(db, p) == sorted([a, b])


def test_a_heading_that_two_tests_answer_to_folds_nothing(db):
    """Which of the two it means only the sheet's author knows; guessing
    deletes the other test's rule."""
    names = ["VTH1_250UA", "VTH2_250UA", "VTH  @250uA"]
    p, rules = _product(db, names)

    _fold_twins(db, p.id, "VTH  @250uA", rules["VTH  @250uA"])
    db.flush()

    assert _names(db, p) == sorted(names)


def test_a_heading_beside_its_one_test_is_still_folded(db):
    """The duplicate the fold exists to clean up: 徐州's two documents naming
    one test two ways. The heading goes; the test-named rule stays."""
    p, rules = _product(db, ["VTH1_250uA&Bin6", "VTH  @250uA"])

    survivor = _fold_twins(db, p.id, "VTH  @250uA", rules["VTH  @250uA"])
    db.flush()

    assert survivor.param_name == "VTH1_250uA&Bin6"
    assert _names(db, p) == ["VTH1_250uA&Bin6"]


# ---------------------------------------------------------------------------
# The whole Excel import, as 台灣廠 would run it
# ---------------------------------------------------------------------------

def test_importing_a_sheet_for_ji30050a_keeps_all_six_rules(db):
    pairs = [n for pair in JI30050A_PAIRS for n in pair]
    p, _ = _product(db, pairs)
    user = User(employee_id="tw", name="測試員", password_hash="x", role="user",
                domain="PANJIT")
    db.add(user)
    db.flush()

    # One row for the first test of each pair, with new limits.
    items = [RuleImportItem(product_id=p.id, vendor_code="JJW", product_code="JI30050A",
                            status="update_existing", param_name=a, param_name_excel=a,
                            q1_lower=-5.0, q1_upper=5.0)
             for a, _b in JI30050A_PAIRS]
    import_confirm(RulesImportConfirmRequest(file_path="", rules=items, site="PANJIT"),
                   lang="zh-TW", db=db, user=user)

    assert _names(db, p) == sorted(pairs)
    by = {r.param_name: r for r in db.query(ReviewRule).filter(ReviewRule.product_id == p.id)}
    for a, b in JI30050A_PAIRS:
        assert (by[a].q1_lower, by[a].q1_upper) == (-5.0, 5.0)    # the row's test
        assert (by[b].q1_lower, by[b].q1_upper) == (0.0, 1.0)     # its pair, untouched
