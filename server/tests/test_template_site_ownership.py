# -*- coding: utf-8 -*-
"""Which 廠區 a template belongs to, and who may decide it.

On screen, a site user's template is always their own site's: the plain form
defaults to it and neither it nor the wizard shows them a 廠區 control. The API
did not agree. Through it a site user could leave a template unassigned, file
one under another site, or — through the wizard's save — rewrite another
site's template by id, changing how every file that site uploads is read.

Now every entry point says what the screen says. Administrators are unchanged.
"""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.user import User
from app.models.vendor import Vendor, VendorFormat
from app.routers.format_wizard import save_template
from app.routers.vendors import create_format, update_format
from app.schemas.format_wizard import SaveTemplateRequest, TemplateDraft
from app.schemas.vendor import VendorFormatCreate, VendorFormatUpdate

LAYOUT = dict(header_row=5, data_start_row=6, lower_limit_row=2,
              upper_limit_row=3, electrical_start_col=12, bin_col=9,
              wafer_id_source="column", wafer_id_col=4,
              # A template must say where lot and 型號 come from to be saved.
              lot_id_col=2, product_at_upload=True)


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


def _existing(db, domain):
    fmt = VendorFormat(vendor_id=1, format_name="WAF500062", domain=domain, **LAYOUT)
    db.add(fmt)
    db.flush()
    return fmt


def _wizard(db, user, site="", format_id=None, name="WAF500062"):
    return save_template(SaveTemplateRequest(
        vendor_id=1, site=site, format_id=format_id,
        template=TemplateDraft(format_name=name, **LAYOUT)), db=db, user=user)


def _plain(db, user, site=""):
    return create_format(1, VendorFormatCreate(format_name="T", **LAYOUT),
                         site=site, db=db, user=user)


# ---------------------------------------------------------------------------
# The wizard
# ---------------------------------------------------------------------------

def test_a_site_users_wizard_template_is_their_sites(db):
    _wizard(db, _user(db, "PJXZ"))

    assert db.query(VendorFormat).one().domain == "PJXZ"


def test_a_site_user_cannot_file_a_wizard_template_under_another_site(db):
    with pytest.raises(HTTPException) as e:
        _wizard(db, _user(db, "PJXZ"), site="WXPJ")
    assert e.value.status_code == 403
    assert db.query(VendorFormat).count() == 0


def test_a_site_user_cannot_rewrite_another_sites_template(db):
    """The serious one: the layout decides how every later upload is read."""
    theirs = _existing(db, "WXPJ")

    with pytest.raises(HTTPException) as e:
        _wizard(db, _user(db, "PJXZ"), format_id=theirs.id, name="改掉了")
    assert e.value.status_code == 404
    assert theirs.format_name == "WAF500062"


def test_a_site_user_can_still_edit_their_own_template(db):
    mine = _existing(db, "PJXZ")

    _wizard(db, _user(db, "PJXZ"), format_id=mine.id, name="WAF500122")

    assert mine.format_name == "WAF500122"


def test_an_admin_files_a_wizard_template_wherever_they_choose(db):
    _wizard(db, _user(db, None, role="admin"), site="WXPJ")

    assert db.query(VendorFormat).one().domain == "WXPJ"


def test_an_admin_can_edit_any_sites_template(db):
    theirs = _existing(db, "WXPJ")

    _wizard(db, _user(db, None, role="admin"), format_id=theirs.id, name="X")

    assert theirs.format_name == "X"


# ---------------------------------------------------------------------------
# The plain form
# ---------------------------------------------------------------------------

def test_a_site_user_sending_no_site_gets_their_own(db):
    """It used to be stored unassigned — 不分廠區 — although the screen
    always sends the user's own site."""
    assert _plain(db, _user(db, "PJXZ")).domain == "PJXZ"


def test_a_site_user_cannot_create_under_another_site(db):
    with pytest.raises(HTTPException) as e:
        _plain(db, _user(db, "PJXZ"), site="WXPJ")
    assert e.value.status_code == 403


def test_an_admin_may_still_leave_a_template_unassigned(db):
    assert _plain(db, _user(db, None, role="admin")).domain is None


# ---------------------------------------------------------------------------
# Moving a template between sites
# ---------------------------------------------------------------------------

def test_a_site_user_cannot_unassign_their_template(db):
    mine = _existing(db, "PJXZ")

    with pytest.raises(HTTPException) as e:
        update_format(1, mine.id, VendorFormatUpdate(domain=None),
                      db=db, user=_user(db, "PJXZ"))
    assert e.value.status_code == 403
    assert mine.domain == "PJXZ"


def test_a_site_user_can_still_rename_their_template(db):
    """Only the 廠區 field is refused."""
    mine = _existing(db, "PJXZ")

    update_format(1, mine.id, VendorFormatUpdate(format_name="WAF500122"),
                  db=db, user=_user(db, "PJXZ"))

    assert mine.format_name == "WAF500122"


def test_an_admin_can_still_move_a_template(db):
    mine = _existing(db, "PJXZ")

    update_format(1, mine.id, VendorFormatUpdate(domain=None),
                  db=db, user=_user(db, None, role="admin"))

    assert mine.domain is None
