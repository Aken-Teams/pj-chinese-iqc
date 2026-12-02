# -*- coding: utf-8 -*-
"""Bringing a CP file's own limits into 審核規則 through a template.

The file is always one of the template's own samples, which came in through
the wizard; nothing is uploaded here. Read with the template exactly as a CP
upload would be, and the template does not change. Only Q1 is written; an
existing rule changes only when ticked; a measurement already covered under
another spelling is skipped. The client sends choices — every value is re-read.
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
from app.models.product import Product
from app.models.review import ReviewRule, RuleRevision
from app.models.user import User
from app.models.vendor import Vendor, VendorFormat, VendorFormatSample
from app.routers.template_import import (
    ConfirmRequest, PreviewRequest, _classify, confirm, list_samples, preview,
)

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
    shutil.copy(SAMPLE, tmp_path / "sample2.csv")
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


def _fmt(db, domain="PJXZ", sample="sample.csv", **over):
    fmt = VendorFormat(vendor_id=1, format_name="WAF500122", domain=domain,
                       **{**DESCRIPTOR, **over})
    db.add(fmt)
    db.flush()
    if sample:
        _add_sample(db, fmt, sample)
    return fmt


def _add_sample(db, fmt, stored, name=None):
    s = VendorFormatSample(vendor_format_id=fmt.id, file_name=name or stored,
                           stored_name=stored)
    db.add(s)
    db.flush()
    return s


def _preview(db, fmt, user, sample_id=None):
    return preview(PreviewRequest(format_id=fmt.id, sample_id=sample_id), db=db, user=user)


def _rows(out):
    return {r["param_name"]: r for r in out["rows"]}


# ---------------------------------------------------------------------------
# The samples to choose from
# ---------------------------------------------------------------------------

def test_each_sample_is_listed_with_the_product_it_would_import_to(db, uploads):
    fmt = _fmt(db, sample=None)
    _add_sample(db, fmt, "sample.csv", "4746.csv")
    _add_sample(db, fmt, "sample2.csv", "APAJ98.csv")
    db.add(Product(product_code=CODE, vendor_id=1, domain="PJXZ", display_name="CRMTL136SKY"))
    db.flush()

    out = list_samples(format_id=fmt.id, db=db, user=_user(db))

    assert [s["file_name"] for s in out] == ["APAJ98.csv", "4746.csv"]   # newest first
    assert {(s["product_code"], s["display_name"]) for s in out} == {(CODE, "CRMTL136SKY")}


def test_a_sample_whose_file_is_gone_is_not_offered(db, uploads):
    fmt = _fmt(db)
    _add_sample(db, fmt, "gone.csv")

    assert [s["file_name"] for s in list_samples(format_id=fmt.id, db=db, user=_user(db))] \
        == ["sample.csv"]


def test_a_template_with_no_sample_points_to_the_wizard(db, uploads):
    with pytest.raises(HTTPException) as e:
        _preview(db, _fmt(db, sample=None), _user(db))
    assert e.value.status_code == 400
    assert "打開模板" in e.value.detail


def test_another_templates_sample_cannot_be_named(db, uploads):
    """Every file read here must have come in through this template."""
    mine = _fmt(db)
    other = _fmt(db, sample=None)
    theirs = _add_sample(db, other, "sample2.csv")

    with pytest.raises(HTTPException) as e:
        _preview(db, mine, _user(db), sample_id=theirs.id)
    assert e.value.status_code == 404


# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------

def test_the_preview_reads_the_files_own_limits_and_says_where_they_go(db, uploads):
    out = _preview(db, _fmt(db), _user(db))

    assert (out["product_code"], out["vendor_code"], out["domain"]) == (CODE, "VIS", "PJXZ")
    assert out["product_exists"] is False
    rows = _rows(out)
    assert len(rows) == 23
    assert (rows["IGSS_OS"]["lower"], rows["IGSS_OS"]["upper"]) == (-2.0, 2.0)
    assert {r["status"] for r in rows.values()} == {"new"}


def test_the_preview_names_the_product_as_people_know_it(db, uploads):
    db.add(Product(product_code=CODE, vendor_id=1, domain="PJXZ", display_name="CRMTL136SKY"))
    db.flush()

    out = _preview(db, _fmt(db), _user(db))

    assert (out["display_name"], out["product_exists"]) == ("CRMTL136SKY", True)
    assert out["product_id"] is not None


def test_the_preview_writes_nothing_and_leaves_the_template_alone(db, uploads):
    fmt = _fmt(db)
    before = {c.name: getattr(fmt, c.name) for c in VendorFormat.__table__.columns}

    _preview(db, fmt, _user(db))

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

    rows = _rows(_preview(db, fmt, _user(db)))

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


def test_two_numbered_tests_are_not_one_measurement():
    """VTH1_250UA and VTH2_250UA are different tests in the same file. CP review
    gives VTH2 no rule even when VTH1 has one, so importing must offer it."""
    class Spec:
        def __init__(self, name):
            self.param_name, self.lower_limit, self.upper_limit, self.unit = name, 0.8, 1.5, None

    rows = {r["param_name"]: r for r in _classify(
        [Spec("VTH1_250UA"), Spec("VTH2_250UA")],
        [ReviewRule(param_name="VTH1_250UA", q1_lower=0.8, q1_upper=1.5)])}

    assert rows["VTH1_250UA"]["status"] == "same"
    assert rows["VTH2_250UA"]["status"] == "new"


def test_covered_means_what_cp_review_would_apply():
    """The rule shown as covering a test is the one review resolves to it."""
    from app.services.param_resolve import resolve

    class Spec:
        param_name, lower_limit, upper_limit, unit = "VTH1_250uA&Bin6", 1.0, 3.0, None

    [row] = _classify([Spec()], [ReviewRule(param_name="VTH  @250uA")])

    assert row["existing"] == resolve(["VTH  @250uA"], ["VTH1_250uA&Bin6"])["VTH1_250uA&Bin6"]


# ---------------------------------------------------------------------------
# A file that names no 型號 (广闳: the template takes it at upload)
# ---------------------------------------------------------------------------

def test_a_file_with_no_product_asks_for_one(db, uploads):
    """Not an error: the file says nothing of its 型號, so the person is asked.
    It used to fail with "請確認型號來源的設定", as if the template were wrong."""
    out = _preview(db, _fmt(db, product_id_cell=None, product_at_upload=True), _user(db))
    assert out["needs_product"] is True
    assert out["product_from_file"] is False
    assert out["rows"] == []


def test_such_a_sample_is_offered_not_disabled(db, uploads):
    fmt = _fmt(db, product_id_cell=None, product_at_upload=True)
    [s] = list_samples(format_id=fmt.id, db=db, user=_user(db))
    assert (s["product_code"], s["needs_product"]) == (None, True)


def test_with_a_product_chosen_the_preview_reads_the_limits(db, uploads):
    fmt = _fmt(db, product_id_cell=None, product_at_upload=True)
    out = preview(PreviewRequest(format_id=fmt.id, product_code="iW8564MA"), db=db, user=_user(db))
    assert out["needs_product"] is False
    assert (out["product_code"], out["product_exists"]) == ("iW8564MA", False)
    assert _rows(out)["IGSS_OS"]["status"] == "new"


def test_confirm_files_the_limits_under_the_chosen_product(db, uploads):
    fmt = _fmt(db, product_id_cell=None, product_at_upload=True)
    out = confirm(ConfirmRequest(format_id=fmt.id, product_code="iW8564MA", create=["IGSS_OS"]),
                  db=db, user=_user(db))
    assert out["product_code"] == "iW8564MA"
    product = db.query(Product).one()
    assert (product.product_code, product.domain) == ("iW8564MA", "PJXZ")


def test_confirm_without_a_product_is_refused(db, uploads):
    fmt = _fmt(db, product_id_cell=None, product_at_upload=True)
    with pytest.raises(HTTPException) as e:
        confirm(ConfirmRequest(format_id=fmt.id, create=["IGSS_OS"]), db=db, user=_user(db))
    assert e.value.status_code == 400
    assert db.query(ReviewRule).count() == 0


def test_a_file_that_names_its_product_cannot_be_redirected(db, uploads):
    """The file's own Product ID is never overridden by a choice."""
    user = _user(db)
    with pytest.raises(HTTPException):
        preview(PreviewRequest(format_id=_fmt(db).id, product_code="SOMETHING-ELSE"),
                db=db, user=user)
    out = preview(PreviewRequest(format_id=_fmt(db, sample="sample2.csv").id, product_code=CODE),
                  db=db, user=user)
    assert (out["product_code"], out["product_from_file"]) == (CODE, True)


# ---------------------------------------------------------------------------
# Confirm
# ---------------------------------------------------------------------------

def test_confirm_creates_the_product_and_q1_rules(db, uploads):
    fmt = _fmt(db)

    out = confirm(ConfirmRequest(format_id=fmt.id, create=["IGSS_OS", "IDSS_OS"]),
                  db=db, user=_user(db))

    assert (out["created"], out["updated"]) == (2, 0)
    assert (out["vendor_code"], out["domain"]) == ("VIS", "PJXZ")
    product = db.query(Product).one()
    assert (product.product_code, product.domain, product.id) == (CODE, "PJXZ", out["product_id"])
    rule = db.query(ReviewRule).filter(ReviewRule.param_name == "IGSS_OS").one()
    assert (rule.q1_lower, rule.q1_upper) == (-2.0, 2.0)
    assert rule.q2_lower is None and rule.q3_upper is None


def test_confirm_reads_the_sample_that_was_chosen(db, uploads):
    fmt = _fmt(db, sample=None)
    _add_sample(db, fmt, "sample.csv", "older.csv")
    newest = _add_sample(db, fmt, "sample2.csv", "newer.csv")
    older_id = newest.id - 1

    confirm(ConfirmRequest(format_id=fmt.id, sample_id=older_id, create=["IGSS_OS"]),
            db=db, user=_user(db))

    assert db.query(RuleRevision).one().file_name == "older.csv"


def test_the_whole_import_is_one_version_named_after_the_file(db, uploads):
    fmt = _fmt(db)

    confirm(ConfirmRequest(format_id=fmt.id, create=["IGSS_OS", "IDSS_OS"]),
            db=db, user=_user(db))

    [rev] = db.query(RuleRevision).all()
    assert rev.action == "template"
    assert rev.file_name == "sample.csv"
    assert rev.rules_after - rev.rules_before == 2


def test_the_version_names_the_product_as_people_know_it(db, uploads):
    db.add(Product(product_code=CODE, vendor_id=1, domain="PJXZ", display_name="CRMTL136SKY"))
    db.flush()

    confirm(ConfirmRequest(format_id=_fmt(db).id, create=["IGSS_OS"]), db=db, user=_user(db))

    assert db.query(RuleRevision).one().note.startswith("CRMTL136SKY（%s）" % CODE)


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
# 廠區
# ---------------------------------------------------------------------------

def test_another_sites_template_is_not_found(db, uploads):
    with pytest.raises(HTTPException) as e:
        _preview(db, _fmt(db, domain="WXPJ"), _user(db))
    assert e.value.status_code == 404


def test_an_unassigned_template_cannot_say_where_the_product_belongs(db, uploads):
    with pytest.raises(HTTPException) as e:
        _preview(db, _fmt(db, domain=None), _user(db, None, role="admin"))
    assert e.value.status_code == 400
