# -*- coding: utf-8 -*-
"""One template, several 廠區 (migration 034).

徐州 asked that 岡山 use their 新順微 and 晶新微 templates; 無錫 that all of
theirs but 祥瑞微 and 天狼芯 be shared with 岡山. A shared template is read,
used for upload detection and editable by every site it is shared with. Only
the owning site (or an administrator) decides who it is shared with, and only
the owner may delete it. Rules imported through it land in the importer's own
site.
"""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.dependencies import format_sites, scope_formats_by_domain
from app.models.user import User
from app.models.vendor import Vendor, VendorFormat, VendorFormatDomain
from app.routers.template_import import _site
from app.routers.vendors import delete_format, list_formats, list_vendors, update_format
from app.schemas.vendor import VendorFormatUpdate

LAYOUT = dict(header_row=1, data_start_row=2, lower_limit_row=1,
              upper_limit_row=1, electrical_start_col=3, bin_col=2)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Vendor(code="XSW", name="新順微"))
    session.flush()
    yield session
    session.close()


def _user(db, domain, role="user"):
    found = db.query(User).filter(User.employee_id == f"{domain}-{role}").first()
    if found:
        return found
    u = User(employee_id=f"{domain}-{role}", name="測試員", password_hash="x",
             role=role, domain=domain)
    db.add(u)
    db.flush()
    return u


def _fmt(db, domain, name="T"):
    fmt = VendorFormat(vendor_id=1, format_name=name, domain=domain, **LAYOUT)
    db.add(fmt)
    db.flush()
    return fmt


def _visible(db, user):
    return sorted(f.format_name for f in scope_formats_by_domain(db.query(VendorFormat), user))


def test_shared_site_sees_the_template_others_do_not(db):
    xz = _fmt(db, "PJXZ", "XSW Standard")
    _fmt(db, "WXPJ", "無錫自己的")
    update_format(1, xz.id, VendorFormatUpdate(shared_domains=["PANJIT"]),
                  db=db, user=_user(db, "PJXZ"))

    assert _visible(db, _user(db, "PANJIT")) == ["XSW Standard"]
    assert _visible(db, _user(db, "PJXZ")) == ["XSW Standard"]
    # Not shared with 無錫: still invisible there.
    assert _visible(db, _user(db, "WXPJ")) == ["無錫自己的"]
    assert format_sites(xz) == {"PJXZ", "PANJIT"}


def test_response_lists_the_shared_sites(db):
    xz = _fmt(db, "PJXZ")
    owner = _user(db, "PJXZ")
    out = update_format(1, xz.id, VendorFormatUpdate(shared_domains=["wxpj", "PANJIT", "PJXZ"]),
                        db=db, user=owner)
    # Codes normalised, the owner itself dropped.
    assert out.shared_domains == ["PANJIT", "WXPJ"]
    rows = list_formats(1, site="", db=db, user=_user(db, "PANJIT"))
    assert [r.shared_domains for r in rows] == [["PANJIT", "WXPJ"]]


def test_sending_the_list_replaces_it(db):
    xz = _fmt(db, "PJXZ")
    owner = _user(db, "PJXZ")
    update_format(1, xz.id, VendorFormatUpdate(shared_domains=["PANJIT", "WXPJ"]), db=db, user=owner)
    update_format(1, xz.id, VendorFormatUpdate(shared_domains=["WXPJ"]), db=db, user=owner)
    assert xz.shared_domains == ["WXPJ"]
    assert _visible(db, _user(db, "PANJIT")) == []
    update_format(1, xz.id, VendorFormatUpdate(shared_domains=[]), db=db, user=owner)
    assert db.query(VendorFormatDomain).count() == 0


def test_unknown_site_is_refused(db):
    xz = _fmt(db, "PJXZ")
    with pytest.raises(HTTPException) as e:
        update_format(1, xz.id, VendorFormatUpdate(shared_domains=["MARS"]),
                      db=db, user=_user(db, "PJXZ"))
    assert e.value.status_code == 400


def test_a_shared_site_may_edit_the_layout_but_not_the_sharing(db):
    xz = _fmt(db, "PJXZ")
    update_format(1, xz.id, VendorFormatUpdate(shared_domains=["PANJIT"]),
                  db=db, user=_user(db, "PJXZ"))
    gs = _user(db, "PANJIT")

    update_format(1, xz.id, VendorFormatUpdate(data_start_row=5), db=db, user=gs)
    assert xz.data_start_row == 5

    with pytest.raises(HTTPException) as e:
        update_format(1, xz.id, VendorFormatUpdate(shared_domains=["PANJIT", "WXPJ"]),
                      db=db, user=gs)
    assert e.value.status_code == 403
    # And cannot move it to itself either (the existing 廠區 rule).
    with pytest.raises(HTTPException):
        update_format(1, xz.id, VendorFormatUpdate(domain="PANJIT"), db=db, user=gs)


def test_only_the_owner_deletes(db):
    xz = _fmt(db, "PJXZ")
    update_format(1, xz.id, VendorFormatUpdate(shared_domains=["PANJIT"]),
                  db=db, user=_user(db, "PJXZ"))
    with pytest.raises(HTTPException) as e:
        delete_format(1, xz.id, db=db, user=_user(db, "PANJIT"))
    assert e.value.status_code == 403

    delete_format(1, xz.id, db=db, user=_user(db, "PJXZ"))
    assert db.query(VendorFormat).count() == 0
    assert db.query(VendorFormatDomain).count() == 0


def test_admin_may_share_any_template(db):
    xz = _fmt(db, "PJXZ")
    update_format(1, xz.id, VendorFormatUpdate(shared_domains=["PANJIT"]),
                  db=db, user=_user(db, None, role="admin"))
    assert xz.shared_domains == ["PANJIT"]


def test_admin_site_filter_includes_shared_templates(db):
    xz = _fmt(db, "PJXZ", "共用的")
    _fmt(db, "PJXZ", "沒共用")
    update_format(1, xz.id, VendorFormatUpdate(shared_domains=["PANJIT"]),
                  db=db, user=_user(db, "PJXZ"))
    rows = list_formats(1, site="PANJIT", db=db, user=_user(db, None, role="admin"))
    assert [r.format_name for r in rows] == ["共用的"]


def test_vendor_list_counts_a_shared_template_for_the_shared_site(db):
    xz = _fmt(db, "PJXZ")
    update_format(1, xz.id, VendorFormatUpdate(shared_domains=["PANJIT"]),
                  db=db, user=_user(db, "PJXZ"))
    (row,) = list_vendors(site="", db=db, user=_user(db, "PANJIT"))
    assert row.formatCount == 1
    assert row.templateSites == ["PANJIT"]


def test_import_through_a_shared_template_writes_the_importers_site(db):
    xz = _fmt(db, "PJXZ")
    assert _site(xz, _user(db, "PANJIT")) == "PANJIT"
    assert _site(xz, _user(db, "PJXZ")) == "PJXZ"
    assert _site(xz, _user(db, None, role="admin")) == "PJXZ"
