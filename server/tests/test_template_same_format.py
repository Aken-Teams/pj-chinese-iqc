# -*- coding: utf-8 -*-
"""Noticing, before a template is created, that the vendor already has one.

徐州 built one template per Product ID — WAF500062 for 4746's file,
WAF500122 for 4845's — though either reads both files identically. The
wizard now asks before saving: keep the existing template and file this
file under it, or create another.

"Same format" is a real reading, not a resemblance: the existing template
parses the new file and must find wafers, no stray rows, and exactly the
electrical items the new template would. A near-miss layout reads something,
but not that.
"""

import os
import shutil

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.config import settings
from app.database import Base
from app.models.user import User
from app.models.vendor import Vendor, VendorFormat, VendorFormatRevision, VendorFormatSample
from app.routers.format_wizard import (
    AttachSampleRequest, SameFormatRequest, attach_sample, same_format, save_template,
)
from app.routers.template_import import list_samples
from app.schemas.format_wizard import SaveTemplateRequest, TemplateDraft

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
    session.add(Vendor(code="XRW", name="祥瑞微"))
    session.flush()
    yield session
    session.close()


def _user(db, domain="PJXZ", role="user"):
    u = User(employee_id=f"{domain}-{role}", name="戚邦杰", password_hash="x",
             role=role, domain=domain)
    db.add(u)
    db.flush()
    return u


def _template(db, name="WAF500062", domain="PJXZ", sample="old.csv", **over):
    fmt = VendorFormat(vendor_id=1, format_name=name, domain=domain,
                       **{**DESCRIPTOR, **over})
    db.add(fmt)
    db.flush()
    if sample:
        db.add(VendorFormatSample(vendor_format_id=fmt.id, file_name=sample, stored_name=sample))
        db.flush()
    return fmt


def _ask(db, user, **draft_over):
    return same_format(SameFormatRequest(
        vendor_id=1, file_token="new.csv",
        template=TemplateDraft(**{**DESCRIPTOR, **draft_over})), db=db, user=user)


# ---------------------------------------------------------------------------
# Finding the existing template
# ---------------------------------------------------------------------------

def test_a_template_that_reads_the_file_identically_is_found(db, uploads):
    existing = _template(db)

    out = _ask(db, _user(db))

    [m] = out["matches"]
    assert (m["format_id"], m["format_name"]) == (existing.id, "WAF500062")
    assert m["wafers"] > 0 and m["params"] == 23
    assert out["file_product"] == "RDWF0DAS5"
    assert m["current_product"] == "RDWF0DAS5"     # what it reads today


def test_the_template_already_reading_this_product_is_offered_first(db, uploads):
    """Two that read the file alike: the screen shows one, so the one already
    reading this 型號 comes first — not simply the older one."""
    _template(db, name="WAF500122", sample=None)     # older, reads nothing today
    reading = _template(db, name="WAF500062")         # reads RDWF0DAS5 today

    out = _ask(db, _user(db))

    assert [m["format_id"] for m in out["matches"]][0] == reading.id
    assert len(out["matches"]) == 2


def test_a_near_miss_layout_is_not_the_same_format(db, uploads):
    """Pointed one column late it still reads something — just not the same
    electrical items."""
    _template(db, electrical_start_col=7)

    assert _ask(db, _user(db))["matches"] == []


def test_a_layout_aimed_at_the_wrong_rows_is_not_the_same_format(db, uploads):
    _template(db, data_start_row=20)

    assert _ask(db, _user(db))["matches"] == []


def test_another_sites_template_is_not_offered(db, uploads):
    """Templates are per site; 無錫's is not 徐州's to keep."""
    _template(db, domain="WXPJ")

    assert _ask(db, _user(db))["matches"] == []


def test_another_vendors_template_is_not_offered(db, uploads):
    db.add(Vendor(code="DBH", name="東部高科"))
    db.flush()
    fmt = _template(db)
    fmt.vendor_id = 2
    db.flush()

    assert _ask(db, _user(db))["matches"] == []


def test_a_draft_that_reads_nothing_finds_nothing(db, uploads):
    _template(db)

    assert _ask(db, _user(db), header_row=1, electrical_start_col=40)["matches"] == []


# ---------------------------------------------------------------------------
# Keeping the existing template
# ---------------------------------------------------------------------------

def test_keeping_the_template_files_the_new_file_under_it(db, uploads):
    fmt = _template(db)
    before = {c.name: getattr(fmt, c.name) for c in VendorFormat.__table__.columns}

    out = attach_sample(AttachSampleRequest(format_id=fmt.id, file_token="new.csv",
                                            file_name="APAJ98.csv"), db=db, user=_user(db))

    sample = db.query(VendorFormatSample).filter(VendorFormatSample.id == out["sample_id"]).one()
    assert (sample.vendor_format_id, sample.file_name) == (fmt.id, "APAJ98.csv")
    db.refresh(fmt)
    assert {c.name: getattr(fmt, c.name) for c in VendorFormat.__table__.columns} == before
    rev = db.query(VendorFormatRevision).one()
    assert rev.sample_id == sample.id and "APAJ98.csv" in rev.note


def test_the_kept_file_is_offered_for_import(db, uploads):
    fmt = _template(db)
    user = _user(db)

    attach_sample(AttachSampleRequest(format_id=fmt.id, file_token="new.csv",
                                      file_name="APAJ98.csv"), db=db, user=user)

    assert [s["file_name"] for s in list_samples(format_id=fmt.id, db=db, user=user)] \
        == ["APAJ98.csv", "old.csv"]


def test_a_site_cannot_file_under_another_sites_template(db, uploads):
    fmt = _template(db, domain="WXPJ")

    with pytest.raises(HTTPException) as e:
        attach_sample(AttachSampleRequest(format_id=fmt.id, file_token="new.csv"),
                      db=db, user=_user(db))
    assert e.value.status_code == 404


# ---------------------------------------------------------------------------
# Saving says whether the file is new
# ---------------------------------------------------------------------------

def _save(db, user, token, format_id=None):
    return save_template(SaveTemplateRequest(
        vendor_id=1, format_id=format_id, file_token=token, file_name=token,
        template=TemplateDraft(format_name="T", **DESCRIPTOR)), db=db, user=user)


def test_a_new_template_reports_its_sample(db, uploads):
    out = _save(db, _user(db), "new.csv")

    assert out["sample_id"] is not None and out["new_sample"] is True


def test_resaving_the_same_file_is_not_a_new_sample(db, uploads):
    """Fixing a column and saving again should not ask to import specs again."""
    user = _user(db)
    first = _save(db, user, "new.csv")

    again = _save(db, user, "new.csv", format_id=first["id"])

    assert again["new_sample"] is False


def test_a_different_file_on_an_existing_template_is_a_new_sample(db, uploads):
    user = _user(db)
    first = _save(db, user, "old.csv")

    again = _save(db, user, "new.csv", format_id=first["id"])

    assert again["new_sample"] is True
