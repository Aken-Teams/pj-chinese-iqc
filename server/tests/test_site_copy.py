"""Copying a template or a product's rules into another 廠區.

An administrator's operation. A site can move its own things between "mine"
and "unassigned" from the settings page, but handing one to a *different* site
has no undo, and the wrong target means a site judging material against limits
that were never theirs — so the copy is gated to administrators, on the web and
in the CLI alike.

Copy rather than share. 東部高科 supply both 徐州 and 無錫 off one template;
pointing both sites at a single row means the next person to tune the layout
for one silently changes how the other's files parse.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.vendor import Vendor, VendorFormat, VendorFormatSample
from app.services.site_copy import (
    CopyError, copy_format_to_site, copy_product_to_site,
)

XZ, WX = "PJXZ", "WXPJ"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Vendor(code="DBH", name="東部高科"))
    session.flush()
    yield session
    session.close()


def _fmt(db, domain, name="PJ0120N600G1", **extra):
    fmt = VendorFormat(vendor_id=1, format_name=name, domain=domain,
                       header_row=10, data_start_row=15, electrical_start_col=7,
                       bin_col=2, wafer_id_col=1, product_id_cell="5,2",
                       lot_id_cell="4,2", **extra)
    db.add(fmt)
    db.flush()
    return fmt


def _product(db, code, domain, params=()):
    p = Product(product_code=code, vendor_id=1, domain=domain,
                external_code="JMT3401LJ")
    db.add(p)
    db.flush()
    for name in params:
        db.add(ReviewRule(product_id=p.id, param_name=name,
                          q1_lower=0.3, q1_upper=5.1, q3_lower=0.5, q3_upper=1.1))
    db.flush()
    return p


# ---------------------------------------------------------------------------
# templates
# ---------------------------------------------------------------------------

def test_the_copy_carries_the_layout_and_leaves_the_original_alone(db):
    source = _fmt(db, XZ)

    result = copy_format_to_site(db, source.id, WX)

    copy = db.query(VendorFormat).filter(VendorFormat.id == result.new_id).first()
    assert copy.domain == WX
    assert copy.format_name == source.format_name
    assert (copy.header_row, copy.data_start_row, copy.electrical_start_col) == (10, 15, 7)
    assert copy.product_id_cell == "5,2" and copy.lot_id_cell == "4,2"
    # 徐州 keep theirs.
    assert db.query(VendorFormat).filter(VendorFormat.id == source.id).first().domain == XZ


def test_both_sites_end_up_with_their_own_row(db):
    source = _fmt(db, XZ)

    copy_format_to_site(db, source.id, WX)

    domains = sorted(f.domain for f in db.query(VendorFormat).all())
    assert domains == [XZ, WX]


def test_the_kept_sample_comes_along_so_the_copy_can_be_verified(db):
    source = _fmt(db, XZ)
    db.add(VendorFormatSample(vendor_format_id=source.id,
                              file_name="1B4G01_raw.xlsx",
                              stored_name="1B4G01_raw.xlsx"))
    db.flush()

    result = copy_format_to_site(db, source.id, WX)

    assert result.sample_copied
    copied = (db.query(VendorFormatSample)
              .filter(VendorFormatSample.vendor_format_id == result.new_id).first())
    # The same file on disk, referenced again — not a second copy of it.
    assert copied.stored_name == "1B4G01_raw.xlsx"


def test_copying_a_template_onto_its_own_site_is_refused(db):
    source = _fmt(db, XZ)

    with pytest.raises(CopyError):
        copy_format_to_site(db, source.id, XZ)


def test_a_template_can_be_copied_to_unassigned(db):
    source = _fmt(db, XZ)

    result = copy_format_to_site(db, source.id, None)

    assert result.to_domain is None


# ---------------------------------------------------------------------------
# products and their rules
# ---------------------------------------------------------------------------

def test_the_rules_come_with_the_product(db):
    source = _product(db, "PJ0074N600F1R3", XZ, params=["OS", "IGSSF1", "VTH1"])

    result = copy_product_to_site(db, source.id, WX)

    assert result.rules_copied == 3
    copied = db.query(ReviewRule).filter(ReviewRule.product_id == result.new_id).all()
    assert {r.param_name for r in copied} == {"OS", "IGSSF1", "VTH1"}
    # Including the 特規 limits, which are the whole reason 徐州 wanted them.
    assert all(r.q3_lower is not None for r in copied)


def test_the_model_number_mapping_comes_along(db):
    """Without external_code the copy could not be matched by a sheet keyed on
    the model number, which is how 徐州's 電性管控表 identifies its rows."""
    source = _product(db, "J001A", XZ)

    result = copy_product_to_site(db, source.id, WX)

    copy = db.query(Product).filter(Product.id == result.new_id).first()
    assert copy.external_code == "JMT3401LJ"


def test_the_source_product_keeps_its_rules(db):
    source = _product(db, "PJ0074N600F1R3", XZ, params=["OS", "IGSSF1"])

    copy_product_to_site(db, source.id, WX)

    assert db.query(ReviewRule).filter(ReviewRule.product_id == source.id).count() == 2


def test_a_code_already_present_in_the_target_site_is_refused(db):
    """product_code is unique per site. Refusing with a reason beats letting
    the database raise an integrity error."""
    source = _product(db, "PJ0120N600G1", XZ)
    _product(db, "PJ0120N600G1", WX)

    with pytest.raises(CopyError) as exc:
        copy_product_to_site(db, source.id, WX)

    assert "PJ0120N600G1" in str(exc.value)


def test_measurements_do_not_travel(db):
    """Lots, wafers and CP specs belong to the site that measured them. Only
    the configuration is copied."""
    from app.models.lot import Lot

    source = _product(db, "PJ0074N600F1R3", XZ, params=["OS"])
    db.add(Lot(lot_id="1B4G01", product_id=source.id, domain=XZ))
    db.flush()

    result = copy_product_to_site(db, source.id, WX)

    assert db.query(Lot).filter(Lot.product_id == result.new_id).count() == 0
    assert db.query(Lot).filter(Lot.product_id == source.id).count() == 1


def test_a_missing_source_is_a_reason_not_a_crash(db):
    with pytest.raises(CopyError) as exc:
        copy_product_to_site(db, 999, WX)

    assert "999" in str(exc.value)


# ---------------------------------------------------------------------------
# who may do it
# ---------------------------------------------------------------------------

def test_a_site_user_cannot_copy_to_another_site(db):
    """The gate lives in the routers, which is what the web calls. Pinned here
    so removing it shows up as a failing test rather than as a site quietly
    gaining the ability to hand its limits to someone else."""
    from fastapi import HTTPException

    from app.models.user import User
    from app.routers.rules import ProductCopyRequest, copy_product
    from app.routers.vendors import copy_format
    from app.schemas.vendor import ProductDomainUpdate

    site_user = User(employee_id="wx1", name="t", password_hash="x",
                     role="user", domain=WX)
    db.add(site_user)
    db.flush()
    fmt = _fmt(db, XZ)
    product = _product(db, "PJ0120N600G1", XZ)

    with pytest.raises(HTTPException) as e1:
        copy_format(1, fmt.id, ProductDomainUpdate(domain=WX), db, site_user)
    with pytest.raises(HTTPException) as e2:
        copy_product(product.id, ProductCopyRequest(domain=WX), db, site_user)

    assert e1.value.status_code == 403
    assert e2.value.status_code == 403


def test_an_admin_may(db):
    from app.models.user import User
    from app.routers.rules import ProductCopyRequest, copy_product

    admin = User(employee_id="a1", name="t", password_hash="x",
                 role="admin", domain=None)
    db.add(admin)
    db.flush()
    product = _product(db, "PJ0074N600F1R3", XZ, params=["OS", "VTH1"])

    out = copy_product(product.id, ProductCopyRequest(domain=WX), db, admin)

    assert out["domain"] == WX
    assert out["rulesCopied"] == 2


def test_deleting_a_template_removes_its_revisions_before_its_samples(db):
    """A revision names the sample it was made from.

    Deleting the samples first left those rows pointing at nothing and MySQL
    refused the statement, so the template could not be deleted at all — the
    button simply returned a 500 every time.
    """
    from app.models.vendor import VendorFormatRevision
    from app.routers import vendors as vendors_router
    from app.models.user import User

    fmt = _fmt(db, XZ)
    db.add(fmt)
    db.flush()
    sample = VendorFormatSample(vendor_format_id=fmt.id,
                                file_name="JXW.xls", stored_name="jxw.xls")
    db.add(sample)
    db.flush()
    db.add(VendorFormatRevision(vendor_format_id=fmt.id, sample_id=sample.id,
                                snapshot={}, action="create"))
    db.add(User(id=1, employee_id="xz", name="徐州", password_hash="x",
                role="admin", domain=None))
    db.flush()

    vendors_router.delete_format(1, fmt.id, db=db,
                                 user=db.query(User).filter(User.id == 1).first())

    assert db.query(VendorFormatSample).filter(
        VendorFormatSample.vendor_format_id == fmt.id).count() == 0
    assert db.query(VendorFormatRevision).filter(
        VendorFormatRevision.vendor_format_id == fmt.id).count() == 0
