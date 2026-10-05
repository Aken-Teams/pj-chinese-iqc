"""Per-vendor acceptance bars on one grade, on top of the site judgement.

徐州 asked for these on CP coding test-MBU3.pptx p4:

    JJW 特规良率 ＞ 97% 判定接收
    XRW 特规良率 ＞ 95% 判定接收

Same grade, a different number per vendor, and neither replaces the site's own
PASS / WARN / HOLD bands — a lot has to clear both. This is the only path in
the system that decides whether material is accepted, so the cases that matter
are the ones where the two disagree, and the one where there is nothing to
judge at all.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewThreshold
from app.models.vendor import Vendor
from app.models.wafer import Wafer
from app.services.judgement import HOLD, PASS, WARN, judge_lot, level_gates, lot_yield

DOMAIN = "PJXZ"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    # The site's own bands: PASS ≥ 90%, WARN ≥ 80%.
    session.add(ReviewThreshold(domain=DOMAIN, pass_min=0.90, warn_min=0.80, basis="q1"))
    session.add_all([Vendor(code="JJW", name="捷捷微"), Vendor(code="XRW", name="祥瑞微")])
    session.flush()
    yield session
    session.close()


def _lot(db, vendor_code, wafers):
    """`wafers` is a list of (q1, q3) fractions, either of which may be None.

    Each call gets its own product: product_code is unique per site, and a
    test comparing two lots of the same vendor needs two of them.
    """
    vendor = db.query(Vendor).filter(Vendor.code == vendor_code).first()
    n = db.query(Product).count() + 1
    product = Product(product_code=f"P-{vendor_code}-{n}", vendor_id=vendor.id, domain=DOMAIN)
    db.add(product)
    db.flush()
    lot = Lot(lot_id=f"L-{vendor_code}-{n}", product_id=product.id, domain=DOMAIN)
    db.add(lot)
    db.flush()
    for i, (q1, q3) in enumerate(wafers, start=1):
        db.add(Wafer(lot_id=lot.id, wafer_id="%02d" % i, gross_die=200,
                     bin1_count=199, bin1_yield=q1 if q1 is not None else 0.99,
                     q1_combined=q1, q3_combined=q3))
    db.flush()
    return lot


def _gate(db, vendor_code, level, pass_min, warn_min=None):
    vendor_id = (db.query(Vendor.id).filter(Vendor.code == vendor_code).scalar()
                 if vendor_code else None)
    db.add(ReviewThreshold(domain=DOMAIN, vendor_id=vendor_id, level=level,
                           pass_min=pass_min,
                           warn_min=warn_min if warn_min is not None else pass_min))
    db.flush()


# ---------------------------------------------------------------------------
# 徐州's two numbers
# ---------------------------------------------------------------------------

def test_each_vendor_is_held_to_its_own_bar(db):
    """96% 特規 passes 祥瑞微's 95% bar and fails 捷捷微's 97% — the whole point
    of making the bar per vendor."""
    _gate(db, "JJW", "q3", 0.97)
    _gate(db, "XRW", "q3", 0.95)

    jjw = _lot(db, "JJW", [(0.995, 0.96)])
    xrw = _lot(db, "XRW", [(0.995, 0.96)])

    assert judge_lot(db, jjw)[0] == HOLD
    assert judge_lot(db, xrw)[0] == PASS


def test_a_lot_passing_the_site_can_still_be_held_by_its_vendor_bar(db):
    """The site judges on CP yield and is happy at 99.5%; the 特規 grade is
    where this lot actually fails."""
    _gate(db, "JJW", "q3", 0.97)

    lot = _lot(db, "JJW", [(0.995, 0.80)])

    assert judge_lot(db, lot)[0] == HOLD


def test_a_lot_failing_the_site_is_not_rescued_by_clearing_its_vendor_bar(db):
    """Worst of the two, not best: 70% CP is a HOLD whatever 特規 says."""
    _gate(db, "JJW", "q3", 0.97)

    lot = _lot(db, "JJW", [(0.70, 0.99)])

    assert judge_lot(db, lot)[0] == HOLD


def test_the_recorded_yield_stays_the_one_the_site_judges_on(db):
    """The number shown beside the verdict must remain the site's basis yield,
    not whichever grade happened to be the deciding one."""
    _gate(db, "JJW", "q3", 0.97)

    lot = _lot(db, "JJW", [(0.995, 0.80)])
    verdict, value = judge_lot(db, lot)

    assert verdict == HOLD
    assert value == pytest.approx(0.995)


# ---------------------------------------------------------------------------
# nothing to judge
# ---------------------------------------------------------------------------

def test_a_grade_with_no_limits_configured_does_not_hold_the_lot(db):
    """No 特規 rules for this product, so no q3 yield was ever computed. A bar
    on a check nobody set up must not fail material."""
    _gate(db, "JJW", "q3", 0.97)

    lot = _lot(db, "JJW", [(0.995, None)])

    assert judge_lot(db, lot)[0] == PASS


def test_special_grade_yield_never_falls_back_to_the_bin_yield(db):
    """Q1 falls back to the bin yield per wafer; Q3 must not, or an unmeasured
    wafer would invent a pass for a grade that was never checked."""
    lot = _lot(db, "JJW", [(0.995, None)])

    assert lot_yield(db, lot, "q1") == pytest.approx(0.995)
    assert lot_yield(db, lot, "q3") is None


def test_a_partially_measured_lot_is_judged_on_what_was_measured(db):
    """One wafer has 特規, one does not. The bar reads the wafer that does
    rather than the whole lot being skipped."""
    _gate(db, "JJW", "q3", 0.97)

    lot = _lot(db, "JJW", [(0.995, 0.80), (0.995, None)])

    assert lot_yield(db, lot, "q3") == pytest.approx(0.80)
    assert judge_lot(db, lot)[0] == HOLD


# ---------------------------------------------------------------------------
# resolution
# ---------------------------------------------------------------------------

def test_a_bar_naming_no_vendor_applies_to_every_vendor(db):
    _gate(db, None, "q3", 0.97)

    assert judge_lot(db, _lot(db, "JJW", [(0.995, 0.90)]))[0] == HOLD
    assert judge_lot(db, _lot(db, "XRW", [(0.995, 0.90)]))[0] == HOLD


def test_a_vendor_bar_overrides_the_site_wide_one_at_the_same_grade(db):
    """A blanket 97% with 祥瑞微 excepted at 95%."""
    _gate(db, None, "q3", 0.97)
    _gate(db, "XRW", "q3", 0.95)

    xrw = _lot(db, "XRW", [(0.995, 0.96)])

    gates = level_gates(db, xrw)
    assert gates == [("q3", pytest.approx(0.95), pytest.approx(0.95))]
    assert judge_lot(db, xrw)[0] == PASS


def test_another_vendors_bar_is_not_applied(db):
    _gate(db, "JJW", "q3", 0.97)

    xrw = _lot(db, "XRW", [(0.995, 0.50)])

    assert level_gates(db, xrw) == []
    assert judge_lot(db, xrw)[0] == PASS


def test_a_bar_from_another_site_is_not_applied(db):
    db.add(ReviewThreshold(domain="WXPJ", vendor_id=None, level="q3",
                           pass_min=0.99, warn_min=0.99))
    db.flush()

    lot = _lot(db, "JJW", [(0.995, 0.50)])

    assert level_gates(db, lot) == []
    assert judge_lot(db, lot)[0] == PASS


def test_the_bar_can_land_on_warn_rather_than_hold(db):
    """Bars keep the same three bands as the site, so a near miss warns."""
    _gate(db, "JJW", "q3", 0.97, warn_min=0.90)

    lot = _lot(db, "JJW", [(0.995, 0.93)])

    assert judge_lot(db, lot)[0] == WARN


def test_a_site_with_no_bars_judges_exactly_as_before(db):
    """The regression that matters most: nothing changes for 無錫."""
    assert judge_lot(db, _lot(db, "JJW", [(0.995, 0.10)]))[0] == PASS
    assert judge_lot(db, _lot(db, "XRW", [(0.85, None)]))[0] == WARN
    assert judge_lot(db, _lot(db, "JJW", [(0.50, None)]))[0] == HOLD
