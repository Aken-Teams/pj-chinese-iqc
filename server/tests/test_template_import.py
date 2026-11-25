# -*- coding: utf-8 -*-
"""Bringing a CP file's own limits into 審核規則 through a template.

Read with the template exactly as a CP upload would be, and nothing about the
template changes. Only Q1 is written; an existing rule changes only when the
person ticks it; a measurement already covered under another spelling is
skipped. The client sends choices — every value is re-read from the file.
"""

import io
import os
import shutil

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.config import settings
from app.database import Base
from app.models.product import Product
from app.models.review import ReviewRule, RuleRevision
from app.models.user import User
from app.models.vendor import Vendor, VendorFormat, VendorFormatSample
from app.routers.template_import import ConfirmRequest, _classify, confirm, preview

SAMPLE = os.path.join(os.path.dirname(__file__), "..", "..",
                      "test_uploads", "H2XN15.1-01.csv")
DESCRIPTOR = dict(header_row=19, lower_limit_row=23, upper_limit_row=22,
                  data_start_row=30, electrical_start_col=6, bin_col=3,
                  x_coord_col=4, y_coord_col=5, wafer_id_source="cell",
                  wafer_id_cell="4,2", wafer_id_pattern=r"-(\d+)$",
                  product_id_cell="2,2", lot_id_cell="4,2",
                  text_delimiter="comma")
CODE = "RDWF0DAS5"


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    if not os.path.exists(SAMPLE):
        pytest.skip("H2XN15.1-01.csv 不在 test_uploads/")
    shutil.copy(SAMPLE, tmp_path / "sample.csv")
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Vendor(code="VIS", name="世界先進"))
    session.flush()
    yield session
    session.close()


def _user(db, domain="PJXZ", role="user"):
    u = User(employee_id=f"{domain}-{role}", name="戚邦杰", password_hash="x",
             role=role, domain=domain)
    db.add(u)
    db.flush()
    return u


def _fmt(db, domain="PJXZ", sample=True, **over):
    fmt = VendorFormat(vendor_id=1, format_name="WAF500122", domain=domain,
                       **{**DESCRIPTOR, **over})
    db.add(fmt)
    db.flush()
    if sample:
        db.add(VendorFormatSample(vendor_format_id=fmt.id, file_name="H2XN15.1-01.csv",
                                  stored_name="sample.csv"))
        db.flush()
    return fmt


def _rows(out):
    return {r["param_name"]: r for r in out["rows"]}


# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------

def test_the_preview_reads_the_files_own_limits_and_product(db, uploads):
    out = preview(format_id=_fmt(db).id, file=None, db=db, user=_user(db))

    assert out["product_code"] == CODE
    assert out["product_exists"] is False
    rows = _rows(out)
    assert len(rows) == 23
    assert (rows["IGSS_OS"]["lower"], rows["IGSS_OS"]["upper"]) == (-2.0, 2.0)
    assert {r["status"] for r in rows.values()} == {"new"}


def test_the_preview_writes_nothing_and_leaves_the_template_alone(db, uploads):
    fmt = _fmt(db)
    before = {c.name: getattr(fmt, c.name) for c in VendorFormat.__table__.columns}

    preview(format_id=fmt.id, file=None, db=db, user=_user(db))

    assert db.query(Product).count() == 0
    assert db.query(ReviewRule).count() == 0
    db.refresh(fmt)
    assert {c.name: getattr(fmt, c.name) for c in VendorFormat.__table__.columns} == before


def test_a_rule_already_there_is_marked_same_or_changed(db, uploads):
    fmt = _fmt(db)
    p = Product(product_code=CODE, vendor_id=1, domain="PJXZ")
    db.add(p)
    db.flush()
    db.add_all([ReviewRule(product_id=p.id, param_name="IGSS_OS", q1_lower=-2.0, q1_upper=2.0),
                ReviewRule(product_id=p.id, param_name="IDSS_OS", q1_lower=-1.0, q1_upper=1.0)])
    db.flush()

    rows = _rows(preview(format_id=fmt.id, file=None, db=db, user=_user(db)))

    assert rows["IGSS_OS"]["status"] == "same"
    assert rows["IDSS_OS"]["status"] == "changed"
    assert (rows["IDSS_OS"]["current_lower"], rows["IDSS_OS"]["lower"]) == (-1.0, -2.0)


def test_a_measurement_covered_under_another_spelling_is_skipped():
    """An exact-name rule would take the measurement from the one holding the
    customer's numbers."""
    class Spec:
        param_name, lower_limit, upper_limit, unit = "VTH1_250uA&Bin6", 1.0, 3.0, None

    [row] = _classify([Spec()], [ReviewRule(param_name="VTH  @250uA")])

    assert (row["status"], row["existing"]) == ("equivalent", "VTH  @250uA")


# ---------------------------------------------------------------------------
# Confirm
# ---------------------------------------------------------------------------

def test_confirm_creates_the_product_and_q1_rules(db, uploads):
    fmt = _fmt(db)
    user = _user(db)

    out = confirm(ConfirmRequest(format_id=fmt.id, create=["IGSS_OS", "IDSS_OS"]),
                  db=db, user=user)

    assert (out["created"], out["updated"]) == (2, 0)
    product = db.query(Product).one()
    assert (product.product_code, product.domain) == (CODE, "PJXZ")
    rule = db.query(ReviewRule).filter(ReviewRule.param_name == "IGSS_OS").one()
    assert (rule.q1_lower, rule.q1_upper) == (-2.0, 2.0)
    assert rule.q2_lower is None and rule.q3_upper is None


def test_the_whole_import_is_one_version_named_after_the_file(db, uploads):
    fmt = _fmt(db)

    confirm(ConfirmRequest(format_id=fmt.id, create=["IGSS_OS", "IDSS_OS"]),
            db=db, user=_user(db))

    [rev] = db.query(RuleRevision).all()
    assert rev.action == "template"
    assert rev.file_name == "H2XN15.1-01.csv"
    assert rev.rules_after - rev.rules_before == 2


def test_update_changes_q1_only_and_only_what_was_ticked(db, uploads):
    fmt = _fmt(db)
    p = Product(product_code=CODE, vendor_id=1, domain="PJXZ")
    db.add(p)
    db.flush()
    ticked = ReviewRule(product_id=p.id, param_name="IDSS_OS", q1_lower=-1.0, q1_upper=1.0,
                        q2_lower=-0.5, q3_upper=0.8)
    unticked = ReviewRule(product_id=p.id, param_name="IGSS_OS", q1_lower=-9.0, q1_upper=9.0)
    db.add_all([ticked, unticked])
    db.flush()

    confirm(ConfirmRequest(format_id=fmt.id, update=["IDSS_OS"]), db=db, user=_user(db))

    assert (ticked.q1_lower, ticked.q1_upper) == (-2.0, 2.0)
    assert (float(ticked.q2_lower), float(ticked.q3_upper)) == (-0.5, 0.8)   # the customer's own
    assert (unticked.q1_lower, unticked.q1_upper) == (-9.0, 9.0)


def test_a_client_cannot_overwrite_by_asking_to_create(db, uploads):
    """Choices are checked against what the file and the rules actually say."""
    fmt = _fmt(db)
    p = Product(product_code=CODE, vendor_id=1, domain="PJXZ")
    db.add(p)
    db.flush()
    rule = ReviewRule(product_id=p.id, param_name="IGSS_OS", q1_lower=-9.0, q1_upper=9.0)
    db.add(rule)
    db.flush()

    with pytest.raises(HTTPException) as e:
        confirm(ConfirmRequest(format_id=fmt.id, create=["IGSS_OS"]), db=db, user=_user(db))
    assert e.value.status_code == 400
    assert (rule.q1_lower, db.query(ReviewRule).count()) == (-9.0, 1)


# ---------------------------------------------------------------------------
# An uploaded file instead of the template's sample
# ---------------------------------------------------------------------------

def _upload():
    with open(SAMPLE, "rb") as f:
        return UploadFile(filename="APAJ98.csv", file=io.BytesIO(f.read()))


def test_an_uploaded_file_is_read_and_removed_after_confirm(db, uploads):
    fmt = _fmt(db, sample=False)
    user = _user(db)

    out = preview(format_id=fmt.id, file=_upload(), db=db, user=user)
    token = out["file_token"]
    assert token and (uploads / token).exists()

    confirm(ConfirmRequest(format_id=fmt.id, file_token=token, create=["IGSS_OS"]),
            db=db, user=user)

    assert not (uploads / token).exists()
    assert db.query(RuleRevision).one().file_name == "APAJ98.csv"
    assert db.query(VendorFormatSample).count() == 0    # not filed as a sample


@pytest.mark.parametrize("token", ["../sample.csv", "sample.csv", "tplimport_missing.csv"])
def test_a_token_must_be_one_this_feature_wrote(db, uploads, token):
    fmt = _fmt(db)

    with pytest.raises(HTTPException) as e:
        confirm(ConfirmRequest(format_id=fmt.id, file_token=token, create=["IGSS_OS"]),
                db=db, user=_user(db))
    assert e.value.status_code == 400


def test_a_template_with_no_sample_asks_for_a_file(db, uploads):
    with pytest.raises(HTTPException) as e:
        preview(format_id=_fmt(db, sample=False).id, file=None, db=db, user=_user(db))
    assert e.value.status_code == 400


def test_a_file_with_no_readable_product_is_refused(db, uploads):
    """Without a Product ID there is nowhere to put the limits."""
    fmt = _fmt(db, product_id_cell=None)

    with pytest.raises(HTTPException) as e:
        preview(format_id=fmt.id, file=None, db=db, user=_user(db))
    assert e.value.status_code == 400


# ---------------------------------------------------------------------------
# 廠區
# ---------------------------------------------------------------------------

def test_another_sites_template_is_not_found(db, uploads):
    with pytest.raises(HTTPException) as e:
        preview(format_id=_fmt(db, domain="WXPJ").id, file=None, db=db, user=_user(db))
    assert e.value.status_code == 404


def test_an_unassigned_template_cannot_say_where_the_product_belongs(db, uploads):
    admin = _user(db, None, role="admin")

    with pytest.raises(HTTPException) as e:
        preview(format_id=_fmt(db, domain=None).id, file=None, db=db, user=admin)
    assert e.value.status_code == 400
