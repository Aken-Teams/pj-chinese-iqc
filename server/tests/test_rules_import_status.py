"""Which rows a 審核規則 Excel import is allowed to write.

無錫's 9/21 test added a new 東部高科 型號 (PJ0074N600F1R3) to the exported
template and re-imported it. Every one of the 16 rows came back "無匹配" and the
panel offered "0 條可匯入": the fuzzy match runs against the parameter names a
product already has, and a product whose first CP file has not arrived has
none. That made "set the limits up before the first delivery" impossible —
even though import-confirm could always write the rule under the Excel's own
parameter name.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401  (registers every table on Base)
from app.database import Base
from app.models.die_data import DieData, ElectricalValue
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.vendor import Vendor
from app.models.wafer import Wafer
from app.services.rules_import_parser import build_import_preview

# Products are keyed per site, so the preview has to be told which one it
# is importing into — without it, a code in another 廠區 could resolve and
# the rules would be written there.
DOMAIN = "WXPJ"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _vendor(db, code="DBH"):
    v = Vendor(code=code, name="東部高科")
    db.add(v)
    db.flush()
    return v


def _product(db, vendor, code, domain="WXPJ"):
    p = Product(product_code=code, vendor_id=vendor.id, domain=domain)
    db.add(p)
    db.flush()
    return p


def _give_it_cp_data(db, product, params):
    """Attach one wafer with one die carrying `params`, so the product has
    parameter names to match against."""
    lot = Lot(lot_id="1B4G01", product_id=product.id, domain=product.domain)
    db.add(lot)
    db.flush()
    wafer = Wafer(lot_id=lot.id, wafer_id="01")
    db.add(wafer)
    db.flush()
    # Explicit ids: die_data/electrical_values use BigInteger keys, which
    # SQLite does not auto-increment (only a plain INTEGER PRIMARY KEY is a
    # rowid alias). Irrelevant on MySQL, where these run for real.
    die = DieData(id=1, wafer_id=wafer.id, bin=1)
    db.add(die)
    db.flush()
    for i, name in enumerate(params, start=1):
        db.add(ElectricalValue(id=i, die_id=die.id, param_name=name, value=1.0))
    db.flush()


def _rule(product_code, param, vendor_code="DBH"):
    return {
        "product_code": product_code,
        "product_code_pjxz": product_code,
        "vendor_code": vendor_code,
        "param_name_excel": param,
        "q1_lower": 0.3, "q1_upper": 5.1,
        "q2_lower": None, "q2_upper": None,
        "q3_lower": None, "q3_upper": None,
    }


# ---------------------------------------------------------------------------

def test_new_product_with_no_cp_data_is_importable(db):
    """The 無錫 regression: PJ0074N600F1R3 exists (its format template was set
    up) but no CP file has landed, so there is nothing to fuzzy-match. Every
    row used to come back blocked."""
    vendor = _vendor(db)
    _product(db, vendor, "PJ0074N600F1R3")

    rows = build_import_preview(db, [
        _rule("PJ0074N600F1R3", "OS"),
        _rule("PJ0074N600F1R3", "IGSSF1"),
        _rule("PJ0074N600F1R3", "VTH1"),
    ], DOMAIN)

    assert [r["status"] for r in rows] == ["new_param"] * 3
    # The Excel name is the only name there is, and it must survive to confirm.
    assert [r["param_name_excel"] for r in rows] == ["OS", "IGSSF1", "VTH1"]


def test_matching_params_still_rank_above_the_new_param_path(db):
    """A product that does have CP data keeps matching normally — the new
    status must not swallow the fuzzy match."""
    vendor = _vendor(db)
    product = _product(db, vendor, "PJ0120N600G1")
    _give_it_cp_data(db, product, ["OS", "IGSSF1"])

    rows = build_import_preview(db, [
        _rule("PJ0120N600G1", "OS"),
        _rule("PJ0120N600G1", "IGSSF1"),
    ], DOMAIN)

    assert [r["status"] for r in rows] == ["ready", "ready"]
    assert [r["param_name_matched"] for r in rows] == ["OS", "IGSSF1"]


def test_unknown_param_on_a_populated_product_stays_flagged(db):
    """Here "no match" is still worth a look — the product has parameters and
    none of them resemble this one — so it keeps its own status even though it
    is now importable."""
    vendor = _vendor(db)
    product = _product(db, vendor, "PJ0120N600G1")
    _give_it_cp_data(db, product, ["OS", "IGSSF1"])

    rows = build_import_preview(db, [_rule("PJ0120N600G1", "ZZTOTALLYUNRELATED")], DOMAIN)

    assert rows[0]["status"] == "no_param_match"


def test_existing_rule_is_an_update_not_a_create(db):
    vendor = _vendor(db)
    product = _product(db, vendor, "PJ0120N600G1")
    _give_it_cp_data(db, product, ["OS"])
    db.add(ReviewRule(product_id=product.id, param_name="OS", q1_lower=0.1, q1_upper=9.0))
    db.flush()

    rows = build_import_preview(db, [_rule("PJ0120N600G1", "OS")], DOMAIN)

    assert rows[0]["status"] == "update_existing"


def test_product_that_does_not_exist_yet_is_still_auto_create(db):
    """Unchanged behaviour, pinned so the new branch cannot shadow it."""
    _vendor(db)

    rows = build_import_preview(db, [_rule("PJ9999NEW", "OS")], DOMAIN)

    assert rows[0]["status"] == "auto_create"


def test_unknown_vendor_remains_the_only_blocked_row(db):
    rows = build_import_preview(db, [_rule("PJ0120N600G1", "OS", vendor_code="NOSUCH")], DOMAIN)

    assert rows[0]["status"] == "no_vendor"


# ---------------------------------------------------------------------------
# the import must stay inside the site it is importing into
# ---------------------------------------------------------------------------

def test_a_product_in_another_site_is_not_resolved(db):
    """無錫 imported PJ0074N600F1R3 under their own account and the 16 rules
    landed on a product with no 廠區, invisible to them.

    The lookup matched a product code in *any* site. import-confirm then saw a
    product_id already resolved, wrote the rules into that row, and never ran
    the branch that would have created 無錫's own product.
    """
    vendor = _vendor(db)
    stray = _product(db, vendor, "PJ0074N600F1R3", domain=None)

    rows = build_import_preview(db, [_rule("PJ0074N600F1R3", "OS")], DOMAIN)

    assert rows[0]["product_id"] != stray.id
    # Nothing in 無錫 yet, so the right answer is "create it there".
    assert rows[0]["status"] == "auto_create"


def test_the_same_code_in_two_sites_resolves_to_the_right_one(db):
    """`.first()` with no ordering meant whichever row came back won. 徐州's
    rules could be written onto 無錫's product."""
    vendor = _vendor(db)
    theirs = _product(db, vendor, "A050A", domain="PJXZ")
    ours = _product(db, vendor, "A050A", domain=DOMAIN)
    _give_it_cp_data(db, ours, ["OS"])

    rows = build_import_preview(db, [_rule("A050A", "OS")], DOMAIN)

    assert rows[0]["product_id"] == ours.id
    assert rows[0]["product_id"] != theirs.id


def test_a_model_number_in_another_site_does_not_resolve_either(db):
    """The external_code path had the same hole."""
    vendor = _vendor(db)
    other = _product(db, vendor, "J001A", domain="PJXZ")
    other.external_code = "JMT3401LJ"
    db.flush()

    rows = build_import_preview(db, [{
        **_rule("", "OS"), "product_code": "", "external_code": "JMT3401LJ",
    }], DOMAIN)

    assert rows[0]["status"] == "no_product_id"
    assert rows[0]["product_id"] is None
