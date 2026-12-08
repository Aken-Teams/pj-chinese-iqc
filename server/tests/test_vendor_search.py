# -*- coding: utf-8 -*-
"""Searching 廠商管理: by vendor, by template, by a sample's file name.

Eighteen vendors over two pages, each template one click away inside its
vendor: finding where "L00698" lives meant opening them one by one. The search
matches the vendor's code or name, or the name or sample file of a template the
caller may see - in traditional or simplified, since the list holds 绿星 and
广闳 while 強茂 types 綠星 and 廣閎. The matched templates come back so the
list can open their vendor on them.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.user import User
from app.models.vendor import Vendor, VendorDomain, VendorFormat, VendorFormatDomain, VendorFormatSample
from app.routers.vendors import list_vendors

XZ, WX, TW = "PJXZ", "WXPJ", "PANJIT"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _vendor(db, code, name, sites=(TW, WX)):
    v = Vendor(code=code, name=name)
    db.add(v)
    db.flush()
    for d in sites:
        db.add(VendorDomain(vendor_id=v.id, domain=d))
    db.flush()
    return v


def _template(db, vendor, name, domain, sample=None):
    f = VendorFormat(vendor_id=vendor.id, format_name=name, domain=domain,
                     header_row=1, data_start_row=2, electrical_start_col=3, bin_col=2)
    db.add(f)
    db.flush()
    if sample:
        db.add(VendorFormatSample(vendor_format_id=f.id, file_name=sample, stored_name=sample))
        db.flush()
    return f


def _user(db, domain, role="user"):
    u = User(employee_id=f"{domain or 'admin'}-{role}", name="t",
             password_hash="x", role=role, domain=domain)
    db.add(u)
    db.flush()
    return u


def _find(db, user, q, site=""):
    return {v.code: [m["id"] for m in v.matchedTemplates]
            for v in list_vendors(site=site, q=q, db=db, user=user)}


@pytest.fixture
def data(db):
    mx = _vendor(db, "MX", "莫迅")
    lx = _vendor(db, "LX", "绿星")
    _vendor(db, "GH", "广闳", sites=(WX,))
    return {
        "mx_tw": _template(db, mx, "L00698-001-Data", TW, sample="L00698-001-Data.xls"),
        "mx_wx": _template(db, mx, "莫迅 RDWK1DAAM", WX, sample="供应商：莫迅 型号RDWK1DAAM.xls"),
        "mx_tw2": _template(db, mx, "L01058-01", TW, sample="L01058-07.csv"),
        "lx_tw": _template(db, lx, "RGMGD1-01", TW),
    }


def test_no_search_lists_everything_without_matches(db, data):
    out = list_vendors(site="", q="", db=db, user=_user(db, TW))
    assert {v.code for v in out} == {"MX", "LX"}
    assert all(v.matchedTemplates == [] for v in out)


def test_by_vendor_code_or_name(db, data):
    tw = _user(db, TW)
    assert _find(db, tw, "mx") == {"MX": []}
    assert _find(db, tw, "莫迅") == {"MX": []}


def test_traditional_finds_simplified(db, data):
    assert _find(db, _user(db, TW), "綠星") == {"LX": []}


def test_by_template_name(db, data):
    assert _find(db, _user(db, TW), "L00698") == {"MX": [data["mx_tw"].id]}


def test_by_a_sample_file_name(db, data):
    """The template is named L01058-01; the file in hand is L01058-07."""
    out = list_vendors(site="", q="L01058-07", db=db, user=_user(db, TW))
    [mx] = out
    [m] = mx.matchedTemplates
    assert (m["id"], m["via"]) == (data["mx_tw2"].id, "L01058-07.csv")


def test_a_site_user_does_not_find_another_sites_templates(db, data):
    assert _find(db, _user(db, TW), "RDWK1DAAM") == {}
    assert _find(db, _user(db, WX), "RDWK1DAAM") == {"MX": [data["mx_wx"].id]}


def test_a_template_shared_with_the_site_is_found(db, data):
    db.add(VendorFormatDomain(vendor_format_id=data["mx_wx"].id, domain=TW))
    db.flush()
    assert _find(db, _user(db, TW), "RDWK1DAAM") == {"MX": [data["mx_wx"].id]}


def test_a_vendor_the_site_cannot_see_is_not_found(db, data):
    assert _find(db, _user(db, TW), "廣閎") == {}
    assert _find(db, _user(db, WX), "廣閎") == {"GH": []}


def test_admin_finds_every_site_or_one(db, data):
    admin = _user(db, None, role="admin")
    assert _find(db, admin, "RDWK1DAAM") == {"MX": [data["mx_wx"].id]}
    assert _find(db, admin, "RDWK1DAAM", site=TW) == {}


def test_nothing_matches(db, data):
    assert _find(db, _user(db, TW), "XYZ-none") == {}

