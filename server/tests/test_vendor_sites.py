# -*- coding: utf-8 -*-
"""Sharing a vendor between 廠區, and seeing - not editing - the others' templates.

A vendor is a company, shared; a template is the site's own. Any site using a
vendor may share it with another site, which then sees the company and can
build or copy its own template. Taking a site off is that site's own call (or
an administrator's), and not while it keeps templates or lots for the vendor.
"""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.database import Base
from app.models.lot import Lot
from app.models.product import Product
from app.models.user import User
from app.models.vendor import (
    Vendor, VendorDomain, VendorFormat, VendorFormatDomain, VendorFormatRevision, VendorFormatSample,
)
from app.routers.vendors import (
    VendorSitesUpdate, copy_to_my_site, other_site_templates, set_vendor_sites, vendor_sites,
)

TW, WX, XZ = "PANJIT", "WXPJ", "PJXZ"


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _user(db, domain, role="user"):
    u = User(employee_id=f"{domain or 'admin'}-{role}", name="t", password_hash="x",
             role=role, domain=domain)
    db.add(u)
    db.flush()
    return u


@pytest.fixture
def mx(db):
    v = Vendor(code="MX", name="莫迅")
    db.add(v)
    db.flush()
    for d in (TW, WX):
        db.add(VendorDomain(vendor_id=v.id, domain=d))
    db.flush()
    return v


def _template(db, vendor, domain, name="T", sample=None):
    f = VendorFormat(vendor_id=vendor.id, format_name=name, domain=domain,
                     header_row=1, data_start_row=2, electrical_start_col=3, bin_col=2)
    db.add(f)
    db.flush()
    if sample:
        db.add(VendorFormatSample(vendor_format_id=f.id, file_name=sample, stored_name=sample))
        db.flush()
    return f


def _linked(db, vendor):
    return sorted(d.domain for d in db.query(VendorDomain).filter(VendorDomain.vendor_id == vendor.id))


def _set(db, vendor, user, sites):
    return set_vendor_sites(vendor.id, VendorSitesUpdate(sites=sites), db=db, user=user)


# ---------------------------------------------------------------------------
# Which sites
# ---------------------------------------------------------------------------

def test_shows_every_site_and_who_uses_the_vendor(db, mx):
    _template(db, mx, WX)
    out = vendor_sites(mx.id, db=db, user=_user(db, TW))
    by = {s["site"]: s for s in out["sites"]}
    assert (by[TW]["linked"], by[WX]["linked"], by[XZ]["linked"]) == (True, True, False)
    assert by[WX]["templates"] == 1 and by[WX]["removable"] is False   # in use
    assert by[TW]["removable"] is True and by[TW]["mine"] is True


def test_a_site_that_does_not_use_the_vendor_cannot_manage_it(db, mx):
    with pytest.raises(HTTPException) as e:
        vendor_sites(mx.id, db=db, user=_user(db, XZ))
    assert e.value.status_code == 403


def test_a_site_may_share_the_vendor_with_another(db, mx):
    _set(db, mx, _user(db, TW), [TW, WX, XZ])
    assert _linked(db, mx) == sorted([TW, WX, XZ])


def test_a_site_may_take_itself_off_when_it_keeps_nothing(db, mx):
    _set(db, mx, _user(db, TW), [WX])
    assert _linked(db, mx) == [WX]


def test_not_while_it_keeps_templates(db, mx):
    _template(db, mx, TW)
    with pytest.raises(HTTPException) as e:
        _set(db, mx, _user(db, TW), [WX])
    assert "模板" in e.value.detail and _linked(db, mx) == [TW, WX]


def test_not_while_it_keeps_lots(db, mx):
    p = Product(product_code="P1", vendor_id=mx.id, domain=TW)
    db.add(p)
    db.flush()
    db.add(Lot(lot_id="L1", product_id=p.id, domain=TW))
    db.flush()
    with pytest.raises(HTTPException) as e:
        _set(db, mx, _user(db, TW), [WX])
    assert "批次" in e.value.detail


def test_a_site_may_undo_another_sites_wrong_tick(db, mx):
    """強茂 ticked 無錫 on 創圓 by mistake: 強茂 untick it again, no admin needed."""
    _set(db, mx, _user(db, TW), [TW])
    assert _linked(db, mx) == [TW]


def test_but_never_a_site_that_keeps_templates(db, mx):
    _template(db, mx, WX)
    with pytest.raises(HTTPException) as e:
        _set(db, mx, _user(db, TW), [TW])
    assert "模板" in e.value.detail and _linked(db, mx) == [TW, WX]


def test_an_admin_can_take_any_unused_site_off(db, mx):
    _set(db, mx, _user(db, None, role="admin"), [TW])
    assert _linked(db, mx) == [TW]


def test_at_least_one_site_stays(db, mx):
    """No link at all would make it every site's - the opposite."""
    with pytest.raises(HTTPException):
        _set(db, mx, _user(db, None, role="admin"), [])


def test_an_unknown_site_is_refused(db, mx):
    with pytest.raises(HTTPException):
        _set(db, mx, _user(db, TW), [TW, "NOPE"])


# ---------------------------------------------------------------------------
# The other sites' templates: seen, copied, not edited
# ---------------------------------------------------------------------------

def test_lists_other_sites_templates_not_shared_with_mine(db, mx):
    _template(db, mx, TW, name="mine")
    wx = _template(db, mx, WX, name="無錫的", sample="RDWK1DAAM.xls")
    shared = _template(db, mx, XZ, name="徐州共用的")
    db.add(VendorFormatDomain(vendor_format_id=shared.id, domain=TW))
    db.flush()

    out = other_site_templates(mx.id, db=db, user=_user(db, TW))

    assert [(t["id"], t["domain"], t["sample"]) for t in out] == [(wx.id, WX, "RDWK1DAAM.xls")]


def test_copy_to_my_site_leaves_the_original(db, mx):
    wx = _template(db, mx, WX, name="無錫的", sample="RDWK1DAAM.xls")
    user = _user(db, TW)

    copy = copy_to_my_site(mx.id, wx.id, db=db, user=user)

    assert (copy.domain, copy.vendor_id, copy.format_name) == (TW, mx.id, "無錫的")
    assert db.get(VendorFormat, wx.id).domain == WX
    sample = db.query(VendorFormatSample).filter(VendorFormatSample.vendor_format_id == copy.id).one()
    assert sample.file_name == "RDWK1DAAM.xls"
    rev = db.query(VendorFormatRevision).filter(VendorFormatRevision.vendor_format_id == copy.id).one()
    assert "無錫" in rev.note
    assert other_site_templates(mx.id, db=db, user=user)[0]["id"] == wx.id   # still listed, still theirs


def test_preview_shows_settings_but_hands_out_no_file(db, mx, tmp_path, monkeypatch):
    from app.config import settings
    from app.routers.vendors import preview_other_site_template
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    (tmp_path / "wx.csv").write_text("H,A,B\nL,0,0\nU,9,9\n1,1,2\n2,1,3\n", encoding="utf-8")
    wx = _template(db, mx, WX, name="無錫的", sample="wx.csv")

    out = preview_other_site_template(mx.id, wx.id, db=db, user=_user(db, TW))

    assert out["format"]["format_name"] == "無錫的" and out["sample"] == "wx.csv"
    assert out["grid"]["rows"][0][:3] == ["H", "A", "B"]
    assert "wx.csv" not in str({k: v for k, v in out.items() if k != "sample"})   # no token anywhere


def test_preview_is_for_sites_using_the_vendor(db, mx):
    from app.routers.vendors import preview_other_site_template
    wx = _template(db, mx, WX)
    with pytest.raises(HTTPException) as e:
        preview_other_site_template(mx.id, wx.id, db=db, user=_user(db, XZ))
    assert e.value.status_code == 403


def test_the_list_says_which_sites_share_the_vendor(db, mx):
    """晶新微 shared with 徐州 must not look like 台灣's alone in 台灣's list."""
    from app.routers.vendors import list_vendors
    [v] = list_vendors(site="", db=db, user=_user(db, TW))
    assert v.linkedSites == sorted([TW, WX])
