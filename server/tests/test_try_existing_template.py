# -*- coding: utf-8 -*-
"""Trying the templates that already exist before a new one is built.

強茂 adding 博盛 should not have to set a single field when 無錫 already has a
博盛 template that reads the file. Right after the sample is uploaded the
wizard asks which existing templates actually read it: this vendor's at any
site, and other vendors' of the same file type that this site may use (莫迅's
and 新順微's files come off the same tester). Picking one either files the
sample under it - this site's own, this vendor's - or copies it into this site
under this vendor, leaving the original as it was.
"""

import os
import shutil

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.config import settings
from app.database import Base
from app.models.user import User
from app.models.vendor import (
    Vendor, VendorFormat, VendorFormatDomain, VendorFormatRevision, VendorFormatSample,
)
from app.routers.format_wizard import AdoptRequest, TryExistingRequest, adopt, try_existing
from app.services.parser.grid import Grid
from app.services.parser.layout_detect import detect_param_cols

SAMPLE = os.path.join(os.path.dirname(__file__), "..", "..",
                      "test_uploads", "H2XN15.1-01.csv")
DESCRIPTOR = dict(header_row=19, lower_limit_row=23, upper_limit_row=22,
                  data_start_row=30, electrical_start_col=6, bin_col=3,
                  x_coord_col=4, y_coord_col=5, wafer_id_source="cell",
                  wafer_id_cell="4,2", wafer_id_pattern=r"-(\d+)$",
                  product_id_cell="2,2", lot_id_cell="4,2",
                  text_delimiter="comma")


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    if not os.path.exists(SAMPLE):
        pytest.skip("H2XN15.1-01.csv 不在 test_uploads/")
    shutil.copy(SAMPLE, tmp_path / "new.csv")
    shutil.copy(SAMPLE, tmp_path / "old.csv")
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add_all([Vendor(code="VIS", name="世界先进"), Vendor(code="MX", name="莫迅")])
    session.flush()
    yield session
    session.close()


def _user(db, domain="PANJIT", role="user"):
    u = User(employee_id=f"{domain}-{role}", name="測試", password_hash="x",
             role=role, domain=domain)
    db.add(u)
    db.flush()
    return u


def _template(db, vendor_id=1, domain="WXPJ", name="VIS Standard", **over):
    fmt = VendorFormat(vendor_id=vendor_id, format_name=name, domain=domain,
                       **{**DESCRIPTOR, **over})
    db.add(fmt)
    db.flush()
    db.add(VendorFormatSample(vendor_format_id=fmt.id, file_name="old.csv", stored_name="old.csv"))
    db.flush()
    return fmt


def _try(db, user, vendor_id=1, **kw):
    return try_existing(TryExistingRequest(vendor_id=vendor_id, file_token="new.csv", **kw),
                        db=db, user=user)["candidates"]


def _columns(fmt):
    return {c.name: getattr(fmt, c.name) for c in VendorFormat.__table__.columns}


# ---------------------------------------------------------------------------
# What is offered
# ---------------------------------------------------------------------------

def test_another_sites_template_of_this_vendor_is_offered(db, uploads):
    wx = _template(db)

    [c] = _try(db, _user(db))

    assert (c["format_id"], c["domain"], c["same_vendor"], c["own_site"]) == (wx.id, "WXPJ", True, False)
    assert c["params"] == 23 and c["wafers"] == 1 and c["lot"] == "H2XN15.1"


def test_this_sites_own_template_comes_first(db, uploads):
    _template(db)
    mine = _template(db, domain="PANJIT", name="VIS 強茂")

    cands = _try(db, _user(db))

    assert cands[0]["format_id"] == mine.id and cands[0]["own_site"] is True


def test_a_template_that_misreads_the_file_is_not_offered(db, uploads):
    """Clean on its own sample, the template reads stray rows in this file - a
    summary block in the middle of the dies: not the layout it was built for."""
    _template(db)
    lines = open(SAMPLE, "rb").read().splitlines()
    junk = [b"Summary,Bin%d,total,,,%d,1.5,2.5,3.5" % (k, k) for k in range(60)]
    (uploads / "new.csv").write_bytes(b"\r\n".join(lines[:200] + junk + lines[200:]))

    assert _try(db, _user(db)) == []


def test_stray_rows_a_template_always_reads_are_not_held_against_it(db, uploads):
    """Phenitec's repeated header blocks, 大中's summary lines: read on its
    own sample too, so they are how the template reads."""
    fmt = _template(db, data_start_row=20)

    assert [c["format_id"] for c in _try(db, _user(db))] == [fmt.id]


def test_another_vendors_template_of_the_same_layout_is_offered(db, uploads):
    """莫迅 and 新順微 share a tester: a template either one built reads both."""
    other = _template(db, vendor_id=2, domain="PANJIT", name="MX layout")

    [c] = _try(db, _user(db), template=DESCRIPTOR)

    assert (c["format_id"], c["same_vendor"], c["vendor_code"]) == (other.id, False, "MX")


def test_another_vendors_template_must_read_about_as_many_tests(db, uploads):
    """Detection reads 10 tests; a template finding 23 is a different layout."""
    _template(db, vendor_id=2, domain="PANJIT")

    assert _try(db, _user(db), template={**DESCRIPTOR, "param_cols": list(range(6, 16))}) == []


def test_another_vendors_template_must_read_the_same_lot(db, uploads):
    """微矽's template reads 廣閎's file - but its lot as "2"."""
    _template(db, vendor_id=2, domain="PANJIT", lot_id_cell="5,2")

    assert _try(db, _user(db), template=DESCRIPTOR) == []


def test_without_a_draft_the_file_is_detected_here(db, uploads):
    other = _template(db, vendor_id=2, domain="PANJIT")

    assert [c["format_id"] for c in _try(db, _user(db))] == [other.id]


def test_another_vendors_template_this_site_cannot_use_is_not_offered(db, uploads):
    _template(db, vendor_id=2, domain="WXPJ")

    assert _try(db, _user(db), template=DESCRIPTOR) == []


def test_one_shared_with_this_site_is(db, uploads):
    shared = _template(db, vendor_id=2, domain="WXPJ")
    db.add(VendorFormatDomain(vendor_format_id=shared.id, domain="PANJIT"))
    db.flush()

    assert [c["format_id"] for c in _try(db, _user(db), template=DESCRIPTOR)] == [shared.id]


def test_another_vendors_template_of_another_file_type_is_not_tried(db, uploads):
    fmt = _template(db, vendor_id=2, domain="PANJIT")
    db.query(VendorFormatSample).filter(VendorFormatSample.vendor_format_id == fmt.id) \
        .update({"file_name": "old.xls"})
    db.flush()

    assert _try(db, _user(db), template=DESCRIPTOR) == []


# ---------------------------------------------------------------------------
# Using one
# ---------------------------------------------------------------------------

def test_using_this_sites_own_template_files_the_sample_under_it(db, uploads):
    mine = _template(db, domain="PANJIT")
    before = _columns(mine)

    out = adopt(AdoptRequest(format_id=mine.id, vendor_id=1, file_token="new.csv",
                             file_name="H2XR46.csv"), db=db, user=_user(db))

    assert (out["format_id"], out["copied"], out["new_sample"]) == (mine.id, False, True)
    assert db.query(VendorFormat).count() == 1
    sample = db.get(VendorFormatSample, out["sample_id"])
    assert (sample.vendor_format_id, sample.file_name) == (mine.id, "H2XR46.csv")
    db.refresh(mine)
    assert _columns(mine) == before


def test_using_another_sites_template_copies_it_for_this_site(db, uploads):
    wx = _template(db)
    before = _columns(wx)

    out = adopt(AdoptRequest(format_id=wx.id, vendor_id=1, file_token="new.csv",
                             file_name="H2XR46.csv"), db=db, user=_user(db))

    assert out["copied"] is True and out["format_id"] != wx.id
    copy = db.get(VendorFormat, out["format_id"])
    assert (copy.domain, copy.vendor_id, copy.format_name) == ("PANJIT", 1, "VIS Standard")
    assert all(getattr(copy, k) == v for k, v in DESCRIPTOR.items())
    db.refresh(wx)
    assert _columns(wx) == before                      # 無錫's own is untouched
    assert db.query(VendorFormatSample).filter(
        VendorFormatSample.vendor_format_id == wx.id).count() == 1
    rev = db.query(VendorFormatRevision).one()
    assert rev.vendor_format_id == copy.id and rev.action == "create" and "WXPJ" in rev.note


def test_using_another_vendors_template_files_the_copy_under_this_vendor(db, uploads):
    mx = _template(db, vendor_id=2, domain="PANJIT", name="MX layout")

    out = adopt(AdoptRequest(format_id=mx.id, vendor_id=1, file_token="new.csv"),
                db=db, user=_user(db))

    copy = db.get(VendorFormat, out["format_id"])
    assert (copy.vendor_id, copy.domain, out["copied"]) == (1, "PANJIT", True)
    assert db.get(VendorFormat, mx.id).vendor_id == 2


def test_a_site_user_cannot_adopt_into_another_site(db, uploads):
    """`site` is the admin's choice; for anyone else it is their own site."""
    wx = _template(db, domain="PJXZ")

    out = adopt(AdoptRequest(format_id=wx.id, vendor_id=1, file_token="new.csv", site="WXPJ"),
                db=db, user=_user(db, domain="PANJIT"))

    assert db.get(VendorFormat, out["format_id"]).domain == "PANJIT"


# ---------------------------------------------------------------------------
# Numbered test names that read like values (徐州 JXW)
# ---------------------------------------------------------------------------

def _grid(header):
    return Grid([header, ["1"] * len(header)], ["-"], "-", None, None)


def test_numbered_names_that_look_like_values_are_still_tests():
    """"6 KV" and "29 K" parse as 6 kV and 29 thousand; between "5 BVCBO2" and
    "7 BVCEO" they are test names - and the default scan stopped at them."""
    header = ["ID", "2 VFBE", "", "4 BVCBO1", "5 BVCBO2", "6 KV", "7 BVCEO", "10 100-120", "29 K"]
    assert detect_param_cols(_grid(header), 1, 2, len(header)) == [2, 4, 5, 6, 7, 8, 9]


def test_a_number_with_a_unit_is_not_a_name_among_plain_names():
    header = ["ID", "VF", "", "IR", "BV", "6 KV"]
    assert detect_param_cols(_grid(header), 1, 2, len(header)) == [2, 4, 5]
