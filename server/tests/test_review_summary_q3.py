"""特規 (Q3) on the CP 審核 summary.

徐州 asked for it twice (CP coding test-MBU3.pptx p2, p3): the JJW and XRW
data verification screens show CP and TMTT compliance and nothing for 特規.
The yield behind it was never missing — execute_review has been writing
wafers.q3_combined all along, and the per-item matrix already had a Q3 column.
Only the summary had no third tile, so the number had nowhere to appear.

These run the real endpoint against SQLite rather than asserting on the
schema, because the thing that was wrong was the wiring, not the shape.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.user import User
from app.models.vendor import Vendor
from app.models.wafer import Wafer
from app.routers.review import get_lot_results

DOMAIN = "PJXZ"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


@pytest.fixture
def admin(db):
    u = User(employee_id="x1", name="tester", password_hash="x",
             role="admin", domain=DOMAIN)
    db.add(u)
    db.flush()
    return u


def _lot(db, wafer_yields, rules):
    """One JJW lot. `wafer_yields` is a list of (q1, q2, q3) fractions per
    wafer, any of which may be None; `rules` is a list of (param, level) that
    should have limits set."""
    vendor = Vendor(code="JJW", name="捷捷微")
    db.add(vendor)
    db.flush()
    product = Product(product_code="J018A", vendor_id=vendor.id, domain=DOMAIN)
    db.add(product)
    db.flush()
    lot = Lot(lot_id="J660101", product_id=product.id, domain=DOMAIN, status="reviewed")
    db.add(lot)
    db.flush()
    for i, (q1, q2, q3) in enumerate(wafer_yields, start=1):
        db.add(Wafer(lot_id=lot.id, wafer_id="%02d" % i, gross_die=198,
                     bin1_count=197, bin1_yield=0.9949,
                     q1_combined=q1, q2_combined=q2, q3_combined=q3))
    for param, level in rules:
        kwargs = {"%s_lower" % level: 0.3, "%s_upper" % level: 5.1}
        db.add(ReviewRule(product_id=product.id, param_name=param, **kwargs))
    db.commit()
    return lot


# ---------------------------------------------------------------------------

def test_special_grade_compliance_is_reported(db, admin):
    """The whole point: a product with 特規 limits gets a verdict, not N/A."""
    lot = _lot(db, [(0.995, 0.993, 0.991)] * 3,
               [("VTH", "q1"), ("VTH", "q2"), ("VTH", "q3")])

    out = get_lot_results(lot.id, db, admin)

    assert out.q1Compliance == "PASS"
    assert out.q2Compliance == "PASS"
    assert out.q3Compliance == "PASS"


def test_special_grade_fails_on_its_own(db, admin):
    """徐州's reason for wanting the column: 特規 is the tighter grade, so it
    can fail on a lot that passes CP and TMTT."""
    lot = _lot(db, [(0.995, 0.993, 0.88)],
               [("VTH", "q1"), ("VTH", "q2"), ("VTH", "q3")])

    out = get_lot_results(lot.id, db, admin)

    assert out.q1Compliance == "PASS"
    assert out.q2Compliance == "PASS"
    assert out.q3Compliance == "FAIL"


def test_no_special_grade_rule_reads_na_not_fail(db, admin):
    """A product with no 特規 limits has nothing to judge. N/A must not be
    dressed up as a failure — that is the distinction the tile's colour and
    its explanatory hint both depend on."""
    lot = _lot(db, [(0.995, 0.993, None)], [("VTH", "q1"), ("VTH", "q2")])

    out = get_lot_results(lot.id, db, admin)

    assert out.q2Compliance == "PASS"
    assert out.q3Compliance == "N/A"


def test_rules_declared_but_lot_not_reviewed_reads_na(db, admin):
    """Limits exist, but 執行審核 has not run so no q3_combined was ever
    written. Reporting PASS off no data would be a lie."""
    lot = _lot(db, [(None, None, None)],
               [("VTH", "q1"), ("VTH", "q2"), ("VTH", "q3")])

    out = get_lot_results(lot.id, db, admin)

    assert out.q3Compliance == "N/A"


def test_one_bad_wafer_fails_the_lot(db, admin):
    """Same rule as the other two levels: every wafer must clear the cut-off."""
    lot = _lot(db, [(0.995, 0.993, 0.991), (0.995, 0.993, 0.70)],
               [("VTH", "q1"), ("VTH", "q2"), ("VTH", "q3")])

    out = get_lot_results(lot.id, db, admin)

    assert out.q3Compliance == "FAIL"


def test_per_wafer_special_grade_yield_is_exposed(db, admin):
    """The tile summarises; the per-wafer rows are where a drifting wafer is
    actually found."""
    lot = _lot(db, [(0.995, 0.993, 0.9912)],
               [("VTH", "q1"), ("VTH", "q2"), ("VTH", "q3")])

    out = get_lot_results(lot.id, db, admin)

    assert out.wafers[0].q3Yield == pytest.approx(99.12, abs=0.01)
