"""What an upload says when the template exists, but at another 廠區.

無錫 built 東部高科's PJ0120N600G1 template under 徐州. For a 無錫 account the
template is simply not in scope, and the upload behaved as though no template
had ever been configured — "尚未設定格式模板", which sends the user off to build
a duplicate instead of re-tagging the one that already exists.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.user import User
from app.models.vendor import Vendor, VendorFormat
from app.routers import upload as up

ERR = up._ERR["zh-TW"]


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _user(db, domain, role="user"):
    u = User(employee_id=f"e-{domain}-{role}", name="tester",
             password_hash="x", role=role, domain=domain)
    db.add(u)
    db.flush()
    return u


def _vendor(db, code="DBH"):
    v = Vendor(code=code, name="東部高科")
    db.add(v)
    db.flush()
    return v


def _fmt(db, vendor, domain, name="PJ0120N600G1"):
    f = VendorFormat(
        vendor_id=vendor.id, format_name=name, domain=domain,
        header_row=9, data_start_row=15, electrical_start_col=5, bin_col=2,
    )
    db.add(f)
    db.flush()
    return f


# ---------------------------------------------------------------------------

def test_template_filed_under_another_site_says_so(db):
    """The 無錫 case: the template exists, it is just tagged 徐州."""
    wx = _user(db, "WXPJ")
    vendor = _vendor(db)
    _fmt(db, vendor, domain="PJXZ")

    msg = up._no_format_message(ERR, "DBH", db, wx, vendor)

    assert "強茂徐州" in msg
    assert "尚未設定" not in msg


def test_a_vendor_with_no_template_anywhere_keeps_the_plain_message(db):
    wx = _user(db, "WXPJ")
    vendor = _vendor(db)

    msg = up._no_format_message(ERR, "DBH", db, wx, vendor)

    assert msg == ERR["no_format_config"].format(vendor="DBH")


def test_an_admin_has_nothing_out_of_scope(db):
    """Admins may use every template, so there is never another site to point
    at — and the hint must not fire on a template they can already see."""
    admin = _user(db, "WXPJ", role="admin")
    vendor = _vendor(db)
    _fmt(db, vendor, domain="PJXZ")

    assert up._out_of_scope_formats(db, admin, vendor) == []


def test_an_unassigned_template_is_not_called_another_sites(db):
    """A template with no 廠區 is not this site's to use, but it is not another
    site's either — hinting at it would send the user looking for a
    "其他廠區" that does not exist."""
    wx = _user(db, "WXPJ")
    vendor = _vendor(db)
    _fmt(db, vendor, domain=None)

    assert up._out_of_scope_formats(db, wx, vendor) == []


def test_site_names_are_readable(db):
    assert up._site_names(["PJXZ"]) == "強茂徐州"
    assert up._site_names(["PJXZ", "WXPJ"]) == "強茂徐州、無錫強茂"
    # An unknown code is passed through rather than dropped.
    assert up._site_names(["MYSTERY"]) == "MYSTERY"
    assert up._site_names([None]) == "其他廠區"


def test_every_message_key_formats(db):
    """A missing placeholder in one of the three languages only shows up when
    that language hits the failure path."""
    for lang, err in up._ERR.items():
        assert "DBH" in err["format_other_site"].format(vendor="DBH", sites="強茂徐州")
        assert "DBH" in err["detect_other_site"].format(vendor="DBH", sites="強茂徐州")
