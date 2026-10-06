"""徐州's two real limits tables, imported one after the other.

They keep the limits in two files and the pair only works as a pair:

  PJXZ晶片CP data审核管控标准.xlsx   產品型號 | JJW Product ID | JJW 對外型號
                                     — carries the mapping, Q1/Q2 limits

  電性管控表 (embedded in MBU3.pptx)  晶片供應商 | 晶片型號 | 強茂型號
                                     — carries the 特規 limits, no Product ID

The second is the one holding the 特規 limits 徐州 asked to be judged on, and
on its own it cannot be keyed: 晶片型號 is the vendor's public model number,
not the Product ID the CP files carry. Importing the standard first records
that mapping, after which the 電性管控表 resolves against it.

Both files live outside the repo, so every test skips when they are absent.
"""

import os
import sys

import openpyxl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import app.models  # noqa: F401,E402
from app.database import Base  # noqa: E402
from app.models.product import Product  # noqa: E402
from app.models.vendor import Vendor  # noqa: E402
from app.services.rules_import_parser import (  # noqa: E402
    build_import_preview, parse_review_rules_excel,
)

REPO = os.path.join(os.path.dirname(__file__), "..", "..")
STANDARD = os.path.join(REPO, "data", "徐州", "PJXZ晶片CP data审核管控标准.xlsx")
DOMAIN = "PJXZ"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add_all([Vendor(code="JJW", name="捷捷微"), Vendor(code="XRW", name="祥瑞微")])
    session.flush()
    yield session
    session.close()


def _standard() -> str:
    if not os.path.exists(STANDARD):
        pytest.skip("控管標準檔不在 data/徐州/")
    return STANDARD


def _import(db, rows):
    """Apply a preview the way import-confirm does, for the rows it can."""
    vendors = {v.code: v.id for v in db.query(Vendor).all()}
    for r in rows:
        if r["status"] in ("no_vendor", "no_product_id"):
            continue
        code = r["product_code"]
        p = (db.query(Product)
             .filter(Product.product_code == code, Product.domain == DOMAIN).first())
        if p is None:
            p = Product(product_code=code, vendor_id=vendors.get(r["vendor_code"]),
                        domain=DOMAIN)
            db.add(p)
            db.flush()
        if r.get("external_code") and not p.external_code:
            p.external_code = r["external_code"]
    db.flush()


# ---------------------------------------------------------------------------

def test_the_control_standard_parses(db):
    out = parse_review_rules_excel(_standard())

    assert out["sheets_parsed"] == ["JJW", "XRW"]
    assert out["rules"], "no rules read from 徐州's control standard"
    first = out["rules"][0]
    assert first["vendor_code"] == "JJW"
    # Keyed on the Product ID, with the model number carried alongside it.
    assert first["product_code"] == "J006A"
    assert first["external_code"] == "JMT3401AJ"


def test_importing_the_standard_records_the_model_numbers(db):
    rows = build_import_preview(db, parse_review_rules_excel(_standard())["rules"], DOMAIN)
    _import(db, rows)

    mapped = {p.external_code: p.product_code
              for p in db.query(Product).filter(Product.external_code.isnot(None)).all()}

    assert mapped.get("JMT3401LJ") == "J001A"
    assert mapped.get("JMT3404LJ") == "A033A"
    # 祥瑞微's one product, proving the second sheet was read too.
    assert mapped.get("CRMTL136SKY") == "4746"


def test_a_sheet_keyed_on_model_numbers_resolves_once_the_mapping_exists(db):
    """The 電性管控表's shape, built here rather than read from the .pptx so the
    test does not depend on an embedded object: vendor in column A, model
    number in B, 強茂型號 in C, and no Product ID anywhere."""
    _import(db, build_import_preview(db, parse_review_rules_excel(_standard())["rules"], DOMAIN))

    rows = _mos_shaped_rules([
        ("JJW捷捷微", "JMT3401LJ", "PJA3401_R1_005A1"),
        (None, "JMT3404LJ", "PJA3404_R1_005A1"),
    ])
    preview = build_import_preview(db, rows, DOMAIN)

    assert [r["product_code"] for r in preview] == ["J001A", "A033A"]
    assert all(r["status"] != "no_product_id" for r in preview)
    assert all(r["q3_lower"] is not None for r in preview), "特規 limits lost"


def test_a_model_number_the_standard_never_mentioned_is_reported_not_invented(db):
    """JMT3400LJ is in 徐州's 電性管控表 but not in the standard they sent.
    Creating a product keyed on a model number would never match a CP file, so
    the row is handed back for someone to resolve."""
    _import(db, build_import_preview(db, parse_review_rules_excel(_standard())["rules"], DOMAIN))

    preview = build_import_preview(db, _mos_shaped_rules([
        ("JJW捷捷微", "JMT3400LJ", "PJA3400_R1_005A1"),
    ]), DOMAIN)

    assert [r["status"] for r in preview] == ["no_product_id"]
    assert preview[0]["product_code"] == "JMT3400LJ"
    assert db.query(Product).filter(Product.product_code == "JMT3400LJ").first() is None


def _embedded_control_table(tmp_path) -> str:
    """徐州 ships the 電性管控表 embedded in CP coding test-MBU3.pptx rather
    than as a loose file, so it is pulled out of the deck here."""
    deck = os.path.join(REPO, "data", "徐州", "CP coding test-MBU3.pptx")
    if not os.path.exists(deck):
        pytest.skip("CP coding test-MBU3.pptx 不在 data/徐州/")
    import zipfile
    with zipfile.ZipFile(deck) as z:
        names = [n for n in z.namelist() if n.startswith("ppt/embeddings/") and n.endswith(".xlsx")]
        for n in names:
            out = tmp_path / os.path.basename(n)
            out.write_bytes(z.read(n))
            try:
                if "MOS" in openpyxl.load_workbook(out, read_only=True).sheetnames:
                    return str(out)
            except Exception:
                continue
    pytest.skip("找不到 MOS 工作表")


def test_the_real_control_table_imports_once_the_standard_has_been_read(db, tmp_path):
    """The whole chain on both real files, in the order it has to happen.

    This is what 徐州 asked for on MBU3.pptx p4 — 请将附件统计的电性管控表导入
    到系统 — and the table holds the 特規 limits the 特規 compliance tile needs.
    """
    _import(db, build_import_preview(db, parse_review_rules_excel(_standard())["rules"], DOMAIN))

    table = _embedded_control_table(tmp_path)
    rows = build_import_preview(db, parse_review_rules_excel(table)["rules"], DOMAIN)

    importable = [r for r in rows if r["status"] != "no_product_id"]
    with_special = [r for r in importable
                    if r["q3_lower"] is not None or r["q3_upper"] is not None]

    # Every row resolved to a Product ID, not to a model number.
    assert {r["product_code"] for r in importable} <= {
        p.product_code for p in db.query(Product).all()}
    assert len(importable) >= 60, "most of the table failed to resolve"
    assert len(with_special) >= 40, "特規 limits did not survive the import"
    # The vendor came from column A, not from the sheet name.
    assert "MOS" not in {r["vendor_code"] for r in rows}


def test_the_one_model_the_standard_omits_is_the_only_casualty(db, tmp_path):
    """JMT3400LJ is in the 電性管控表 but not in the standard, so it has no
    Product ID to resolve to. It is reported, not invented."""
    _import(db, build_import_preview(db, parse_review_rules_excel(_standard())["rules"], DOMAIN))

    rows = build_import_preview(
        db, parse_review_rules_excel(_embedded_control_table(tmp_path))["rules"], DOMAIN)

    unresolved = {r["product_code"] for r in rows if r["status"] == "no_product_id"}
    assert unresolved == {"JMT3400LJ"}


def _mos_shaped_rules(data):
    """Rules as the parser produces them from a 電性管控表-shaped sheet."""
    return [{
        "product_code": "",
        "product_code_pjxz": pjxz,
        "external_code": model,
        "vendor_code": "JJW",
        "param_name_excel": "VTH",
        "q1_lower": 0.5, "q1_upper": 1.4,
        "q2_lower": 0.53, "q2_upper": 1.24,
        "q3_lower": 0.53, "q3_upper": 1.1,
    } for _vendor, model, pjxz in data]


def test_an_export_carries_the_mapping_back_out(db):
    """So the knowledge stops living only in 徐州's own spreadsheet."""
    from app.services.rules_export import build_rules_workbook
    from app.models.lot import Lot
    from app.models.spec import CpSpec
    from app.models.wafer import Wafer

    _import(db, build_import_preview(db, parse_review_rules_excel(_standard())["rules"], DOMAIN))
    product = db.query(Product).filter(Product.product_code == "J001A").first()
    lot = Lot(lot_id="J660101", product_id=product.id, domain=DOMAIN)
    db.add(lot)
    db.flush()
    db.add(Wafer(lot_id=lot.id, wafer_id="01"))
    db.add(CpSpec(lot_id=lot.id, param_name="VTH", lower_limit=0.3, upper_limit=5.1))
    db.commit()

    import io as _io
    data, _ = build_rules_workbook(db, DOMAIN)
    ws = openpyxl.load_workbook(_io.BytesIO(data))["JJW"]

    row = next(r for r in range(5, ws.max_row + 1) if ws.cell(r, 2).value == "J001A")
    assert ws.cell(row, 3).value == "JMT3401LJ"
