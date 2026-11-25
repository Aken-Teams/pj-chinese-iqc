# -*- coding: utf-8 -*-
"""An Excel import changes only what the sheet fills in, and says so first.

A blank cell — or "/" — used to be written as "no limit". With rules now
arriving three ways (Excel, the screen, a template's CP file), that meant a
sheet carrying CP and TMTT cleared the 特規 someone had entered by hand, and
one carrying 特規 alone cleared the CP limits a template import had brought in.

Now a blank leaves the number on file alone, and the preview shows, per row,
whether it adds a rule, changes one (old → new, per level), or changes nothing.

Also here: one rule per (型號, 電性). The add form refused a second; renaming a
rule, and every other caller of the API, did not.
"""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.user import User
from app.models.vendor import Vendor
from app.routers.rules import create_rule, import_confirm, update_rule
from app.schemas.rules import (
    ReviewRuleCreate, ReviewRuleUpdate, RuleImportItem, RulesImportConfirmRequest,
)
from app.services.rules_import_parser import _parse_limit, build_import_preview

SITE = "PJXZ"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Vendor(code="JJW", name="捷捷微"))
    session.flush()
    yield session
    session.close()


def _user(db):
    u = User(employee_id="xz", name="測試員", password_hash="x", role="user", domain=SITE)
    db.add(u)
    db.flush()
    return u


def _rule(db, **limits):
    p = db.query(Product).filter(Product.product_code == "J007A").first()
    if p is None:
        p = Product(product_code="J007A", vendor_id=1, domain=SITE)
        db.add(p)
        db.flush()
    r = ReviewRule(product_id=p.id, param_name="VTH1_250uA&Bin6", **limits)
    db.add(r)
    db.flush()
    return p, r


def _row(**limits):
    """A sheet row as the parser produces it."""
    base = {"product_code": "J007A", "product_code_pjxz": "", "external_code": "",
            "vendor_code": "JJW", "param_name_excel": "VTH1_250uA&Bin6"}
    base.update({k: None for k in ("q1_lower", "q1_upper", "q2_lower", "q2_upper",
                                   "q3_lower", "q3_upper")})
    base.update(limits)
    return base


def _confirm(db, p, **limits):
    item = RuleImportItem(product_id=p.id, vendor_code="JJW", product_code="J007A",
                          status="update_existing", param_name="VTH1_250uA&Bin6",
                          param_name_excel="VTH1_250uA&Bin6", **limits)
    return import_confirm(RulesImportConfirmRequest(file_path="", rules=[item], site=SITE),
                          lang="zh-TW", db=db, user=_user(db))


def _f(v):
    return float(v) if v is not None else None


# ---------------------------------------------------------------------------
# The preview says what each row would do
# ---------------------------------------------------------------------------

def test_a_row_for_a_rule_not_on_file_is_new(db):
    db.add(Product(product_code="J007A", vendor_id=1, domain=SITE))
    db.flush()

    [row] = build_import_preview(db, [_row(q1_lower=-2.0, q1_upper=-1.45)], SITE)

    assert row["change"] == "new"
    assert row["current"] is None
    assert row["changed_fields"] == ["q1_lower", "q1_upper"]


def test_a_row_that_moves_a_limit_shows_old_and_new(db):
    _rule(db, q1_lower=-2.0, q1_upper=-1.45, q3_lower=-1.8, q3_upper=-1.5)

    [row] = build_import_preview(db, [_row(q1_lower=-2.1, q1_upper=-1.45)], SITE)

    assert row["change"] == "update"
    assert row["changed_fields"] == ["q1_lower"]
    assert row["current"]["q1_lower"] == -2.0 and row["q1_lower"] == -2.1
    # 特規 is blank in the sheet and is shown as staying.
    assert row["current"]["q3_lower"] == -1.8 and "q3_lower" not in row["changed_fields"]


def test_a_row_that_changes_nothing_says_so(db):
    _rule(db, q1_lower=-2.0, q1_upper=-1.45, q3_upper=-1.5)

    [row] = build_import_preview(db, [_row(q1_lower=-2.0, q1_upper=-1.45)], SITE)

    assert (row["change"], row["changed_fields"]) == ("same", [])


# ---------------------------------------------------------------------------
# A blank leaves the number on file alone
# ---------------------------------------------------------------------------

def test_a_sheet_without_special_limits_keeps_the_ones_entered_by_hand(db):
    """徐州's control standard carries CP and TMTT only."""
    p, r = _rule(db, q1_lower=-2.0, q1_upper=-1.45, q3_lower=-1.8, q3_upper=-1.5)

    _confirm(db, p, q1_lower=-2.1, q1_upper=-1.4, q2_lower=-1.9, q2_upper=-1.45)

    assert (_f(r.q1_lower), _f(r.q1_upper)) == (-2.1, -1.4)
    assert (_f(r.q2_lower), _f(r.q2_upper)) == (-1.9, -1.45)
    assert (_f(r.q3_lower), _f(r.q3_upper)) == (-1.8, -1.5)


def test_a_sheet_of_special_limits_keeps_the_cp_limits(db):
    """The other way round: a template import brought in CP; this sheet only
    sets 特規."""
    p, r = _rule(db, q1_lower=-2.0, q1_upper=-1.45)

    _confirm(db, p, q3_lower=-1.8, q3_upper=-1.5)

    assert (_f(r.q1_lower), _f(r.q1_upper)) == (-2.0, -1.45)
    assert (_f(r.q3_lower), _f(r.q3_upper)) == (-1.8, -1.5)


@pytest.mark.parametrize("cell", ["/", "", "-", "N/A", None])
def test_a_slash_or_blank_cell_reads_as_nothing_to_write(cell):
    assert _parse_limit(cell) is None


def test_an_unchanged_row_is_not_counted_as_an_update(db):
    p, _ = _rule(db, q1_lower=-2.0, q1_upper=-1.45)

    result = _confirm(db, p, q1_lower=-2.0, q1_upper=-1.45)

    assert result.updated == 0


def test_a_new_rule_takes_what_the_sheet_gives(db):
    p = Product(product_code="J007A", vendor_id=1, domain=SITE)
    db.add(p)
    db.flush()

    _confirm(db, p, q1_lower=-2.0, q3_upper=-1.5)

    r = db.query(ReviewRule).one()
    assert (_f(r.q1_lower), r.q1_upper, r.q2_lower, _f(r.q3_upper)) == (-2.0, None, None, -1.5)


# ---------------------------------------------------------------------------
# One rule per (型號, 電性)
# ---------------------------------------------------------------------------

def test_adding_a_second_rule_for_the_same_test_is_refused(db):
    p, _ = _rule(db, q1_lower=-2.0)

    with pytest.raises(HTTPException) as e:
        create_rule(ReviewRuleCreate(product_id=p.id, param_name="VTH1_250uA&Bin6"),
                    db=db, user=_user(db))
    assert e.value.status_code == 400
    assert db.query(ReviewRule).count() == 1


def test_renaming_onto_another_rules_name_is_refused(db):
    """The gap: the add form refused it, the rename on the row did not."""
    p, _ = _rule(db, q1_lower=-2.0)
    other = ReviewRule(product_id=p.id, param_name="VTH2_250uA&Bin6")
    db.add(other)
    db.flush()

    with pytest.raises(HTTPException) as e:
        update_rule(other.id, ReviewRuleUpdate(param_name="VTH1_250uA&Bin6"),
                    db=db, user=_user(db))
    assert e.value.status_code == 400
    assert other.param_name == "VTH2_250uA&Bin6"


def test_saving_a_rule_under_its_own_name_is_fine(db):
    p, r = _rule(db, q1_lower=-2.0)

    update_rule(r.id, ReviewRuleUpdate(param_name="VTH1_250uA&Bin6", q1_lower=-2.1),
                db=db, user=_user(db))

    assert _f(r.q1_lower) == -2.1


def test_renaming_to_a_free_name_is_fine(db):
    p, r = _rule(db, q1_lower=-2.0)

    update_rule(r.id, ReviewRuleUpdate(param_name="VTH1_250UA"), db=db, user=_user(db))

    assert r.param_name == "VTH1_250UA"


def test_the_same_name_on_another_product_is_fine(db):
    _rule(db, q1_lower=-2.0)
    q = Product(product_code="J001A", vendor_id=1, domain=SITE)
    db.add(q)
    db.flush()

    create_rule(ReviewRuleCreate(product_id=q.id, param_name="VTH1_250uA&Bin6"),
                db=db, user=_user(db))

    assert db.query(ReviewRule).count() == 2
