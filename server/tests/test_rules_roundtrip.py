"""導出模板 → 編輯 → 導入 Excel, the way 無錫 did it on 2026-09-21 (p9-p11).

They exported 無錫's rules, added a new 東部高科 型號 (PJ0074N600F1R3) to the
DBH sheet, and re-imported. Every one of the 16 rows came back 無匹配 and the
panel offered 0 條可導入, because the new product had no CP data and therefore
no parameter names to fuzzy-match against. The round trip is pinned here end
to end — a workbook built by the real exporter, re-read by the real importer —
rather than against a hand-written sheet that could drift from either.
"""

import io

import openpyxl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.die_data import DieData, ElectricalValue
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewRule
from app.models.spec import CpSpec
from app.models.vendor import Vendor
from app.models.wafer import Wafer
from app.services.rules_export import build_rules_workbook
from app.services.rules_import_parser import (
    build_import_preview, parse_review_rules_excel,
)

DOMAIN = "WXPJ"
PARAMS = ["OS", "IGSSF1", "VTH1"]


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


@pytest.fixture
def seeded(db):
    """One 東部高科 product with CP data and rules — enough for the exporter,
    which only writes products that actually carry a lot."""
    vendor = Vendor(code="DBH", name="東部高科")
    db.add(vendor)
    db.flush()
    product = Product(product_code="PJ0120N600G1", vendor_id=vendor.id, domain=DOMAIN)
    db.add(product)
    db.flush()
    lot = Lot(lot_id="1B4G01", product_id=product.id, domain=DOMAIN)
    db.add(lot)
    db.flush()
    wafer = Wafer(lot_id=lot.id, wafer_id="01")
    db.add(wafer)
    db.flush()
    # BigInteger keys are not auto-incremented by SQLite; irrelevant on MySQL.
    db.add(DieData(id=1, wafer_id=wafer.id, bin=1))
    db.flush()
    for i, name in enumerate(PARAMS, start=1):
        db.add(ElectricalValue(id=i, die_id=1, param_name=name, value=1.0))
        db.add(ReviewRule(product_id=product.id, param_name=name,
                          q1_lower=0.3, q1_upper=5.1))
        # The exporter names its columns from the lot's CpSpec rows, while the
        # importer matches against electrical_values. A real upload writes
        # both; the fixture has to as well or the sheet comes out empty.
        db.add(CpSpec(lot_id=lot.id, param_name=name,
                      lower_limit=0.3, upper_limit=5.1))
    db.commit()
    return db


def _export(db) -> openpyxl.Workbook:
    data, _version = build_rules_workbook(db, DOMAIN)
    return openpyxl.load_workbook(io.BytesIO(data))


def _save(wb) -> io.BytesIO:
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _add_product_row(ws, code: str):
    """What 無錫 typed in: a new 型號 on the DBH sheet, limits copied down."""
    row = ws.max_row + 1
    ws.cell(row, 1, code)
    ws.cell(row, 2, code)
    for col in range(4, ws.max_column + 1):
        template = ws.cell(5, col).value
        ws.cell(row, col, template)


# ---------------------------------------------------------------------------

def test_the_export_is_headed_in_the_new_vocabulary(seeded):
    """徐州 asked for one naming across the system, so the sheet goes out
    headed CP / TMTT / 特規 over Min / Max rather than Q1 / Q2 / Q3 over
    L LIMIT / U LIMIT."""
    ws = _export(seeded)["DBH"]

    levels = [ws.cell(3, 4 + i * 2).value for i in range(3)]
    limits = [ws.cell(4, 4).value, ws.cell(4, 5).value]

    assert levels == ["CP", "TMTT", "特規"]
    assert limits == ["Min", "Max"]


def test_a_sheet_from_before_the_rename_still_imports(seeded, tmp_path):
    """The reason the exporter could be switched at all: sheets 無錫 and 徐州
    already have on disk are headed the old way, and must keep working."""
    wb = _export(seeded)
    ws = wb["DBH"]
    for i, old in enumerate(("Q1", "Q2", "Q3")):
        ws.cell(3, 4 + i * 2, old)
    ws.cell(4, 4, "L LIMIT")
    ws.cell(4, 5, "U LIMIT")
    path = tmp_path / "rules-old-headers.xlsx"
    wb.save(path)

    parsed = parse_review_rules_excel(str(path))
    rows = build_import_preview(seeded, parsed["rules"], DOMAIN)

    assert [r["param_name_excel"] for r in rows] == PARAMS
    assert {r["status"] for r in rows} == {"update_existing"}


def test_an_untouched_export_reimports_cleanly(seeded, tmp_path):
    """The baseline: what goes out comes back in, matched to the same
    parameters."""
    wb = _export(seeded)
    path = tmp_path / "rules.xlsx"
    wb.save(path)

    parsed = parse_review_rules_excel(str(path))
    rows = build_import_preview(seeded, parsed["rules"], DOMAIN)

    assert parsed["sheets_parsed"] == ["DBH"]
    assert rows, "the exporter's own output parsed to nothing"
    assert {r["status"] for r in rows} == {"update_existing"}


def test_a_new_product_added_to_the_export_is_importable(seeded, tmp_path):
    """The 無錫 regression, end to end. PJ0074N600F1R3 has no CP data, so none
    of its parameters can be fuzzy-matched — every row used to come back
    blocked, leaving 0 條可導入."""
    wb = _export(seeded)
    _add_product_row(wb["DBH"], "PJ0074N600F1R3")
    path = tmp_path / "rules-edited.xlsx"
    wb.save(path)

    parsed = parse_review_rules_excel(str(path))
    rows = build_import_preview(seeded, parsed["rules"], DOMAIN)

    new_rows = [r for r in rows if r["product_code"] == "PJ0074N600F1R3"]
    assert new_rows, "the added 型號 did not survive the round trip"
    # Product does not exist at all -> auto_create; it exists but has no CP
    # data -> new_param. Both are importable; neither may be blocked.
    assert {r["status"] for r in new_rows} <= {"auto_create", "new_param"}
    assert all(r["param_name_excel"] in PARAMS for r in new_rows)


def test_a_new_product_that_already_exists_lands_on_new_param(seeded, tmp_path):
    """無錫's actual state: the 型號 had been created (its format template was
    set up) but no CP file had arrived yet."""
    vendor = seeded.query(Vendor).filter(Vendor.code == "DBH").first()
    seeded.add(Product(product_code="PJ0074N600F1R3", vendor_id=vendor.id, domain=DOMAIN))
    seeded.commit()

    wb = _export(seeded)
    _add_product_row(wb["DBH"], "PJ0074N600F1R3")
    path = tmp_path / "rules-edited.xlsx"
    wb.save(path)

    parsed = parse_review_rules_excel(str(path))
    rows = build_import_preview(seeded, parsed["rules"], DOMAIN)
    new_rows = [r for r in rows if r["product_code"] == "PJ0074N600F1R3"]

    assert new_rows
    assert {r["status"] for r in new_rows} == {"new_param"}


def test_the_importable_count_is_no_longer_zero(seeded, tmp_path):
    """The number 無錫 actually saw on screen: "0 條可導入 / 16 個警告"."""
    vendor = seeded.query(Vendor).filter(Vendor.code == "DBH").first()
    seeded.add(Product(product_code="PJ0074N600F1R3", vendor_id=vendor.id, domain=DOMAIN))
    seeded.commit()

    wb = _export(seeded)
    _add_product_row(wb["DBH"], "PJ0074N600F1R3")
    path = tmp_path / "rules-edited.xlsx"
    wb.save(path)

    rows = build_import_preview(seeded, parse_review_rules_excel(str(path))["rules"], DOMAIN)

    # Mirrors the router's own tally.
    importable = [r for r in rows if r["status"] in (
        "ready", "update_existing", "auto_create", "new_param", "no_param_match")]
    blocked = [r for r in rows if r["status"] == "no_vendor"]

    assert len(importable) == len(rows)
    assert blocked == []
