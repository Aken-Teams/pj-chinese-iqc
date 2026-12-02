# -*- coding: utf-8 -*-
"""The 型號 chosen at upload, for files that do not name one.

广闳 (無錫, 2026-12) ships CGNFP7-01_1992_9960_1341.xls: lot and wafer in the
name, product nowhere in name or content. 無錫 knows it from the shipping list
and asked to choose it when uploading rather than rename every file. Before,
such a lot went to "GH_default" with every other unnamed lot of the vendor.

The rules, agreed with the user:
  file names none, one chosen   -> the chosen one
  file names one, none chosen   -> the file's (every other vendor, unchanged)
  both, and they differ         -> refused: the wrong product means the wrong rules
  neither                       -> "<vendor>_default", as before
"""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.lot import Lot
from app.models.product import Product
from app.models.vendor import Vendor
from app.routers.upload import _ERR, _choose_product, _persist_result
from app.schemas.upload import UploadConfirmRequest, UploadPreview
from app.services.parser.base import ParsedDie, ParsedWafer, ParseResult

ERR = _ERR["zh-TW"]
SITE = "PJWX"


# ---------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------

def test_the_chosen_product_fills_in_for_the_file():
    assert _choose_product("", "iW8564MA", ERR) == "iW8564MA"
    assert _choose_product(None, "iW8564MA", ERR) == "iW8564MA"


def test_the_file_still_decides_when_nothing_is_chosen():
    assert _choose_product("4845", "", ERR) == "4845"
    assert _choose_product("4845", None, ERR) == "4845"


def test_the_same_product_both_ways_is_fine():
    assert _choose_product("iW8564MA", "iw8564ma", ERR) == "iW8564MA"


def test_a_disagreement_is_refused():
    with pytest.raises(HTTPException) as e:
        _choose_product("iW8742MA", "iW8564MA", ERR)
    assert e.value.status_code == 400
    assert "iW8742MA" in e.value.detail and "iW8564MA" in e.value.detail


def test_neither_leaves_it_to_the_default_bucket():
    assert _choose_product("", "", ERR) is None


def test_a_stray_label_in_the_file_does_not_block_a_choice():
    """A misaimed cell reads "End Time:"; it is not a product to disagree with."""
    assert _choose_product("End Time:", "iW8564MA", ERR) == "iW8564MA"


def test_a_choice_that_is_not_an_id_is_refused():
    with pytest.raises(HTTPException):
        _choose_product("", "Start Time: 12:00", ERR)


def test_the_request_shapes_carry_it():
    assert UploadConfirmRequest(file_path="a.xls", vendor_code="GH", product_code="iW8564MA").product_code == "iW8564MA"
    assert UploadConfirmRequest(file_path="a.xls", vendor_code="GH").product_code is None
    assert UploadPreview(fileName="a", wafersDetected=1, diePerWafer=1, dataRows=1, format="GH").productFromFile is True


# ---------------------------------------------------------------------------
# Filing a lot
# ---------------------------------------------------------------------------

@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Vendor(code="GH", name="广闳"))
    s.commit()
    yield s
    s.close()


def _result(product_id=""):
    # No dies: die_data's BigInteger key does not auto-number on SQLite, and the
    # product is settled before any die is written.
    dies: list[ParsedDie] = []
    return ParseResult(product_id=product_id, lot_id="CGNFP7", mark_lot_id=None, test_program=None,
                       vendor_code="GH", wafers=[ParsedWafer(wafer_id="01", gross_die=5, bin1_count=5,
                                                             dies=dies)],
                       cp_specs=[], param_names=["VGS(TH)"], total_rows=5)


def _filed_under(db):
    lot = db.query(Lot).filter(Lot.lot_id == "CGNFP7").one()
    return db.query(Product).get(lot.product_id).product_code


def test_a_lot_is_filed_under_the_chosen_product(db):
    out = _persist_result(_result(), db, ERR, domain=SITE, file_name="CGNFP7-01.xls",
                          product_code="iW8564MA")
    assert out["productCode"] == "iW8564MA"
    assert _filed_under(db) == "iW8564MA"


def test_without_a_choice_it_still_goes_to_the_default(db):
    _persist_result(_result(), db, ERR, domain=SITE, file_name="CGNFP7-01.xls")
    assert _filed_under(db) == "GH_default"


def test_a_disagreement_writes_nothing(db):
    with pytest.raises(HTTPException):
        _persist_result(_result("iW8742MA"), db, ERR, domain=SITE, product_code="iW8564MA")
    assert db.query(Lot).count() == 0
    assert db.query(Product).count() == 0


# ---------------------------------------------------------------------------
# A template marked 「上傳時選擇」 (product_at_upload)
# ---------------------------------------------------------------------------

from types import SimpleNamespace  # noqa: E402

from app.routers.upload import _require_product  # noqa: E402
from app.services.parser.dynamic_parser import DynamicParser  # noqa: E402


def _fmt(**more):
    base = dict(header_row=1, data_start_row=3, lower_limit_row=None, upper_limit_row=None,
                electrical_start_col=9, wafer_id_col=None, bin_col=4, x_coord_col=6, y_coord_col=7,
                product_id_col=None, lot_id_col=None, fixed_die_count=None)
    base.update(more)
    return SimpleNamespace(**base)


def test_the_template_flag_reaches_the_parser():
    assert DynamicParser.from_vendor_format("GH", _fmt(product_at_upload=True)).PRODUCT_AT_UPLOAD is True
    # A row from before migration 033.
    assert DynamicParser.from_vendor_format("GH", _fmt()).PRODUCT_AT_UPLOAD is False


def test_such_a_template_refuses_an_upload_without_a_product():
    parser = DynamicParser.from_vendor_format("GH", _fmt(product_at_upload=True))
    with pytest.raises(HTTPException) as e:
        _require_product(parser, "", ERR)
    assert e.value.status_code == 400
    _require_product(parser, "iW8564MA", ERR)          # chosen: fine


def test_other_templates_never_ask():
    _require_product(DynamicParser.from_vendor_format("GH", _fmt()), "", ERR)


def test_the_saved_template_keeps_the_flag():
    from app.schemas.vendor import VendorFormatCreate
    fields = VendorFormatCreate.model_fields
    assert "product_at_upload" in fields and fields["product_at_upload"].default is False


def test_migration_033_adds_the_column_off():
    import importlib.util
    import os
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import inspect, text
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    with e.begin() as c:
        c.execute(text("ALTER TABLE vendor_formats DROP COLUMN product_at_upload"))
        c.execute(text("INSERT INTO vendors (id, code, name) VALUES (1, 'GH', '广闳')"))
        c.execute(text("INSERT INTO vendor_formats (id, vendor_id, format_name, header_row, data_start_row, "
                       "lower_limit_row, upper_limit_row, electrical_start_col, bin_col) "
                       "VALUES (1, 1, 'old', 1, 3, 1, 1, 9, 4)"))
    path = os.path.join(os.path.dirname(__file__), "..", "alembic", "versions",
                        "033_vendor_format_product_at_upload.py")
    spec = importlib.util.spec_from_file_location("m033", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for _ in range(2):          # and again: create_all may have got there first
        with e.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                mod.upgrade()
    assert "product_at_upload" in {c["name"] for c in inspect(e).get_columns("vendor_formats")}
    with e.connect() as c:
        assert c.execute(text("SELECT product_at_upload FROM vendor_formats")).scalar() in (0, False)
