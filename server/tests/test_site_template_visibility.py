# -*- coding: utf-8 -*-
"""A site account sees its own site's templates, and nothing else.

徐州 saw `XRW Standard` marked 不分廠區 on their vendor list. They could not
correct it and should not delete it — it was not theirs — and the template
count beside it included other sites' templates, telling them about plants
they have no business managing.

An unassigned template now belongs to no site: administrators see it, so it
can be given a 廠區 or removed; site accounts neither see it nor parse with
it. Every route that hands out a template, or anything about one, is checked
here. Administrators are unchanged.
"""

import os

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.config import settings
from app.database import Base
from app.dependencies import scope_formats_by_domain
from app.models.user import User
from app.models.vendor import Vendor, VendorFormat, VendorFormatSample
from app.routers.format_wizard import list_revisions, list_samples
from app.routers.rules import list_vendor_template_params
from app.routers.vendors import list_formats, update_format
from app.schemas.vendor import VendorFormatUpdate

LAYOUT = dict(header_row=1, data_start_row=2, lower_limit_row=1,
              upper_limit_row=1, electrical_start_col=3, bin_col=2)

SAMPLE = os.path.join(os.path.dirname(__file__), "..", "..",
                      "test_uploads", "H2XN15.1-01.csv")
REAL = dict(header_row=19, lower_limit_row=23, upper_limit_row=22,
            data_start_row=30, electrical_start_col=6, bin_col=3,
            x_coord_col=4, y_coord_col=5, wafer_id_source="cell",
            wafer_id_cell="4,2", wafer_id_pattern=r"-(\d+)$",
            product_id_cell="2,2", lot_id_cell="4,2", text_delimiter="comma")


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Vendor(code="XRW", name="祥瑞微"))
    session.flush()
    yield session
    session.close()


def _user(db, domain, role="user"):
    u = User(employee_id=f"{domain}-{role}", name="測試員", password_hash="x",
             role=role, domain=domain)
    db.add(u)
    db.flush()
    return u


def _fmt(db, domain, name="T", **layout):
    fmt = VendorFormat(vendor_id=1, format_name=name, domain=domain,
                       **(layout or LAYOUT))
    db.add(fmt)
    db.flush()
    return fmt


def _names(rows):
    return sorted(f.format_name for f in rows)


# ---------------------------------------------------------------------------
# The rule itself
# ---------------------------------------------------------------------------

def test_a_site_sees_only_its_own_templates(db):
    _fmt(db, "PJXZ", "徐州的")
    _fmt(db, "WXPJ", "無錫的")
    _fmt(db, None, "XRW Standard")

    rows = scope_formats_by_domain(db.query(VendorFormat), _user(db, "PJXZ")).all()

    assert _names(rows) == ["徐州的"]


def test_an_admin_sees_every_template(db):
    _fmt(db, "PJXZ", "徐州的")
    _fmt(db, None, "XRW Standard")

    rows = scope_formats_by_domain(db.query(VendorFormat),
                                   _user(db, None, role="admin")).all()

    assert _names(rows) == ["XRW Standard", "徐州的"]


def test_a_site_account_with_no_site_sees_nothing(db):
    """Comparing against None would become IS NULL and show it exactly the
    unassigned templates."""
    _fmt(db, None, "XRW Standard")

    rows = scope_formats_by_domain(db.query(VendorFormat), _user(db, None)).all()

    assert rows == []


# ---------------------------------------------------------------------------
# The template list on 廠商管理
# ---------------------------------------------------------------------------

def test_the_template_list_shows_a_site_its_own_only(db):
    _fmt(db, "PJXZ", "WAF500062")
    _fmt(db, None, "XRW Standard")

    rows = list_formats(1, site="", db=db, user=_user(db, "PJXZ"))

    assert [r.format_name for r in rows] == ["WAF500062"]


def test_a_site_cannot_edit_an_unassigned_template(db):
    """It is not theirs. 404, as for another site's: a site has no business
    learning that it exists."""
    shared = _fmt(db, None, "XRW Standard")

    with pytest.raises(HTTPException) as e:
        update_format(1, shared.id, VendorFormatUpdate(format_name="改掉"),
                      db=db, user=_user(db, "PJXZ"))
    assert e.value.status_code == 404
    assert shared.format_name == "XRW Standard"


# ---------------------------------------------------------------------------
# The wizard's sample list and history
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("owner", ["WXPJ", None])
def test_a_site_cannot_read_samples_of_a_template_not_its_own(db, owner):
    """The sample list carries download tokens."""
    fmt = _fmt(db, owner)

    with pytest.raises(HTTPException) as e:
        list_samples(fmt.id, db=db, user=_user(db, "PJXZ"))
    assert e.value.status_code == 404


@pytest.mark.parametrize("owner", ["WXPJ", None])
def test_a_site_cannot_read_the_history_of_a_template_not_its_own(db, owner):
    fmt = _fmt(db, owner)

    with pytest.raises(HTTPException) as e:
        list_revisions(fmt.id, db=db, user=_user(db, "PJXZ"))
    assert e.value.status_code == 404


def test_a_site_can_read_its_own_templates_samples_and_history(db):
    fmt = _fmt(db, "PJXZ")
    xz = _user(db, "PJXZ")

    assert list_samples(fmt.id, db=db, user=xz) == []
    assert list_revisions(fmt.id, db=db, user=xz) == []


def test_an_admin_can_read_any_templates_samples_and_history(db):
    fmt = _fmt(db, None)
    admin = _user(db, None, role="admin")

    assert list_samples(fmt.id, db=db, user=admin) == []
    assert list_revisions(fmt.id, db=db, user=admin) == []


# ---------------------------------------------------------------------------
# The electrical list in 新增規則
# ---------------------------------------------------------------------------

def _with_sample(db, domain, monkeypatch):
    if not os.path.exists(SAMPLE):
        pytest.skip("H2XN15.1-01.csv 不在 test_uploads/")
    monkeypatch.setattr(settings, "UPLOAD_DIR", os.path.dirname(SAMPLE))
    fmt = _fmt(db, domain, **REAL)
    db.add(VendorFormatSample(vendor_format_id=fmt.id,
                              file_name=os.path.basename(SAMPLE),
                              stored_name=os.path.basename(SAMPLE)))
    db.flush()


def test_a_sites_own_template_feeds_its_list(db, monkeypatch):
    """The control: the same sample under 徐州's own template is read."""
    _with_sample(db, "PJXZ", monkeypatch)

    assert list_vendor_template_params(vendor_id=1, site="", db=db,
                                       user=_user(db, "PJXZ"))


def test_an_unassigned_templates_items_are_not_offered_to_a_site(db, monkeypatch):
    _with_sample(db, None, monkeypatch)

    assert list_vendor_template_params(vendor_id=1, site="", db=db,
                                       user=_user(db, "PJXZ")) == []
