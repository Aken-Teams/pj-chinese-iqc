# -*- coding: utf-8 -*-
"""Adding a vendor whose code another site already uses.

A vendor is a company and its code is shared; a site sees the vendors linked
to it. 無錫 went to add 莫迅 as MX — 徐州 had created it, so 無錫 could not see
it and the create was refused ("already exists", shown only in the console).
Same code and same name now links 無錫 to it; a different name is refused with
the name in the way. Templates stay per site either way.
"""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.user import User
from app.models.vendor import Vendor, VendorDomain, VendorFormat
from app.routers.vendors import create_vendor, list_vendors
from app.schemas.vendor import VendorCreate


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    mx = Vendor(code="MX", name="莫迅")
    s.add(mx)
    s.flush()
    s.add(VendorDomain(vendor_id=mx.id, domain="PJXZ"))
    s.add(VendorFormat(vendor_id=mx.id, format_name="徐州的", header_row=13, data_start_row=25,
                       lower_limit_row=17, upper_limit_row=18, electrical_start_col=6, bin_col=2,
                       domain="PJXZ"))
    s.commit()
    yield s
    s.close()


def _user(db, site, role="user"):
    u = User(employee_id="u-%s-%s" % (site, role), name="測試", password_hash="x", role=role, domain=site)
    db.add(u)
    db.commit()
    return u


def _sites(db, code):
    v = db.query(Vendor).filter(Vendor.code == code).one()
    return sorted(d.domain for d in db.query(VendorDomain).filter(VendorDomain.vendor_id == v.id))


def test_same_code_and_name_links_this_site(db):
    wx = _user(db, "WXPJ")
    out = create_vendor(VendorCreate(code="MX", name="莫迅"), db=db, user=wx)
    assert out.linkedExisting is True
    assert db.query(Vendor).filter(Vendor.code == "MX").count() == 1
    assert _sites(db, "MX") == ["PJXZ", "WXPJ"]


def test_the_code_is_matched_whatever_the_case(db):
    out = create_vendor(VendorCreate(code="mx", name=" 莫迅 "), db=db, user=_user(db, "WXPJ"))
    assert out.linkedExisting is True


def test_linked_it_appears_in_this_sites_list_without_the_other_sites_templates(db):
    wx = _user(db, "WXPJ")
    create_vendor(VendorCreate(code="MX", name="莫迅"), db=db, user=wx)
    mx = next(v for v in list_vendors(site="", db=db, user=wx) if v.code == "MX")
    assert mx.formatCount == 0           # 徐州's template is not 無錫's
    assert mx.domains == ["WXPJ"]        # nor is 徐州 named


def test_a_different_name_is_refused(db):
    with pytest.raises(HTTPException) as e:
        create_vendor(VendorCreate(code="MX", name="明芯"), db=db, user=_user(db, "WXPJ"))
    assert e.value.status_code == 400
    assert "莫迅" in e.value.detail
    assert _sites(db, "MX") == ["PJXZ"]


def test_a_site_that_already_has_it_is_told_so(db):
    with pytest.raises(HTTPException):
        create_vendor(VendorCreate(code="MX", name="莫迅"), db=db, user=_user(db, "PJXZ"))
    assert _sites(db, "MX") == ["PJXZ"]


def test_an_administrator_still_gets_already_exists(db):
    with pytest.raises(HTTPException):
        create_vendor(VendorCreate(code="MX", name="莫迅"), db=db, user=_user(db, None, role="admin"))


def test_a_new_code_is_created_as_before(db):
    out = create_vendor(VendorCreate(code="GH", name="广闳"), db=db, user=_user(db, "WXPJ"))
    assert out.linkedExisting is False
    assert _sites(db, "GH") == ["WXPJ"]
