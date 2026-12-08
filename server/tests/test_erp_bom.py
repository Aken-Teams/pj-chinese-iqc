# -*- coding: utf-8 -*-
"""ERP 用料表 PJBMR011: read chip lines, replace a site's, link products."""

import io

import openpyxl
import pytest
from fastapi import UploadFile
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.erp_bom import ErpBomItem
from app.models.product import Product
from app.models.user import User
from app.routers.erp_bom import chip_lines, import_bom, search
from app.services.erp_bom import chip_model, read_bom

HEADER = ["成品料號", "摘要", "Item Status", "所屬專案替代結構狀態", "PJ Type", "PJ Package",
          "PJ Function", "Family", "Line", "文件編號", "元件(罐頭/晶片)料號", "元件(晶片)供應商",
          "大分類", "Wafer Type", "元件料號"]


def _report(path, lines):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["PJBMR011-ERP用料表資訊　報表執行時間：2026/11/17"])
    ws.append(HEADER)
    for part, pj, doc, waf, vendor, wtype in lines:
        ws.append([part, "", "Active", "", pj, "SOT-23", "MOSFET", "", "", doc, waf, vendor,
                   "原料_晶片", wtype, "IGNORED-LOWER-LEVEL"])
    wb.save(path)


LINES = [
    ("AZPJA3407_R1_000A1", "AZPJA3407", "NF30T-QI27", "WAF907958", "莫迅", "MMP9435M-K"),
    ("PJA3407_R1_00001", "PJA3407", "NF30T-QI01", "WAF007958", "莫迅", "MMP9435M-K"),
    ("PJA3407_R1_00001", "PJA3407", "NF30T-QI01", "WAF007958", "莫迅", "MMP9435M-K"),  # dup
    ("CAP-100", "CAP", "X", "CHP000017", "某廠", "CAP"),                              # not a chip
]


def test_read_keeps_chip_lines_once_and_folds_k_numbers(tmp_path):
    p = tmp_path / "bom.xlsx"
    _report(p, LINES)
    b = read_bom(str(p))
    assert b.header_row == 2 and b.missing == []
    assert [(r["product_part_no"], r["wafer_part_no"]) for r in b.rows] == [
        ("AZPJA3407_R1_000A1", "WAF007958"), ("PJA3407_R1_00001", "WAF007958")]
    assert b.rows[0]["doc_no"] == "NF30T-QI27" and b.rows[0]["wafer_type"] == "MMP9435M-K"


def test_chip_model_drops_the_packing_suffix():
    assert chip_model("MMP9435M-K") == "MMP9435M"
    assert chip_model("4TRN118010CAGGK-AU-K") == "4TRN118010CAGGK-AU"
    assert chip_model(None) is None


@pytest.fixture
def db():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e)()
    s.add(Product(id=1, product_code="MMP9435M", domain="PANJIT"))
    s.add(Product(id=2, product_code="MMP9435M", domain="PJXZ"))      # other site: untouched
    s.add(Product(id=3, product_code="MMP4569M", domain="PANJIT", wafer_part_no="WAF000001"))
    s.add(ErpBomItem(domain="PANJIT", wafer_part_no="WAF000009", product_part_no="OLD"))
    s.add(ErpBomItem(domain="PJXZ", wafer_part_no="WAF000009", product_part_no="KEEP"))
    s.add(User(id=1, employee_id="pj", name="強茂", password_hash="x", role="user", domain="PANJIT"))
    s.commit()
    yield s
    s.close()


def test_import_replaces_the_sites_lines_and_links_the_product(db, tmp_path):
    p = tmp_path / "bom.xlsx"
    _report(p, LINES)
    up = UploadFile(filename="PJBMR011.xlsx", file=io.BytesIO(p.read_bytes()))
    out = import_bom(file=up, site="", db=db, user=db.get(User, 1))
    assert (out["chips"], out["lines"]) == (1, 2)
    assert out["linked"] == [{"product_code": "MMP9435M", "wafer_part_no": "WAF007958"}]
    assert db.get(Product, 1).wafer_part_no == "WAF007958"
    assert db.get(Product, 2).wafer_part_no is None                  # 徐州's product
    assert db.get(Product, 3).wafer_part_no == "WAF000001"           # set by hand: kept
    assert {r.product_part_no for r in db.query(ErpBomItem).filter_by(domain="PANJIT")} == {
        "AZPJA3407_R1_000A1", "PJA3407_R1_00001"}                      # OLD gone
    assert db.query(ErpBomItem).filter_by(domain="PJXZ").count() == 1  # 徐州's kept

    lines = chip_lines("WAF907958", site="", db=db, user=db.get(User, 1))  # k number
    assert [l["pj_type"] for l in lines] == ["AZPJA3407", "PJA3407"]
    found = search(q="MMP9435", site="", db=db, user=db.get(User, 1))
    assert found[0]["chip_model"] == "MMP9435M" and found[0]["finished_products"] == 2
