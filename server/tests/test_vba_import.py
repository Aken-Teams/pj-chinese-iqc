# -*- coding: utf-8 -*-
"""VBA workbook limits -> review rules (岡山, phase 2)."""

import os
import shutil

import openpyxl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.erp_bom import ErpBomItem
from app.models.product import Product, ProductGroup
from app.models.review import ReviewRule
from app.models.vendor import Vendor, VendorFormat, VendorFormatSample
from app.services import vba_import
from app.services.vba_import import apply_rules, plan_rules, resembles, resolve, vendor_by_name
from app.services.vba_rules import read_totallist

HERE = os.path.dirname(__file__)
VBA = os.path.join(HERE, "..", "..", "data", "CP Data")
MOXUN = os.path.join(VBA, "資料彙整", "3.巨集", "CP Data Analysis _莫迅_MMP3136E.xlsm")
JM_DBF = os.path.join(VBA, "資料彙整", "1.供應商格式", "01.璟茂", "SK268218-01-01.dbf")


@pytest.mark.skipif(not os.path.exists(MOXUN), reason="sample missing")
def test_multi_group_workbook():
    s = read_totallist(MOXUN)
    assert s.wafer_part_no == "WAF004595" and s.multi_group
    assert s.items[0].name == "3 Igss_8" and s.items[0].column == 8 and s.items[0].scale == 1000000
    assert len(s.groups) >= 3
    g = s.groups[0]
    assert "PJA3432-AU_R1_000A1" in g.pj_types
    assert g.q2[0] == (0, 4) and g.q3[0] == (0, 5)       # IGSS 內規 0~4, QC 0~5
    assert s.acceptance_yield == 0.95


def _single(path, limits_label="PJ 內規上限 :"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "TotalList"
    ws["A2"], ws["B2"] = "晶片料號 : ", "WAF902552"
    ws["A5"], ws["B5"] = "成品型號 : ", "SB36_R1_00001"
    rows = {14: ("電性項目 : ", ["RXDATA1--VF", "RXDATA7--VZ2", "RXDATA9--IR"]),
            15: ("欄位 : ", [4, 10, 12]),
            16: ("需乘上數值 : ", [1, -1, 1000]),
            17: ("PJ 點測站PAT規格上限 : ", [1, 1, 1]),          # not a review limit
            19: (limits_label, [310, 150, 1]),
            20: ("PJ 內規下限 : ", [0, 33, 0]),
            21: ("PJ QC上限 : ", [320, None, None]),
            22: ("PJ QC下限 : ", [0, None, None])}
    for r, (label, vals) in rows.items():
        ws.cell(r, 1, label)
        for j, v in enumerate(vals):
            ws.cell(r, 2 + j, v)
    wb.save(path)


def test_single_product_workbook(tmp_path):
    p = tmp_path / "v.xlsm"
    _single(p)
    s = read_totallist(str(p))
    assert s.wafer_part_no == "WAF002552"                  # k number folded
    assert [i.column for i in s.items] == [4, 10, 12]
    assert len(s.groups) == 1
    g = s.groups[0]
    assert g.q2 == {0: (0, 310), 1: (33, 150), 2: (0, 1)}
    assert g.q3 == {0: (0, 320)}                           # 點測站 PAT ignored


def test_item_and_param_names_resemble():
    assert resembles("RXDATA7--VZ2", "RXDATA7")
    assert resembles("3 Igss_8", "IGSS")
    assert resembles("VTH1_250uA", "VTH1")
    assert not resembles("RXDATA7--VZ2", "RXDATA1")


@pytest.fixture
def db(tmp_path, monkeypatch):
    if not os.path.exists(JM_DBF):
        pytest.skip("sample missing")
    monkeypatch.setattr(vba_import.settings, "UPLOAD_DIR", str(tmp_path))
    vba_import._COLMAP_CACHE.clear()
    shutil.copy(JM_DBF, tmp_path / "jm.dbf")
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e)()
    s.add(Vendor(id=1, code="JM", name="璟茂"))
    s.add(VendorFormat(id=1, vendor_id=1, format_name="JM", domain="PANJIT", header_row=1,
                       data_start_row=2, electrical_start_col=4, bin_col=3,
                       wafer_id_source="single"))
    s.add(VendorFormatSample(vendor_format_id=1, file_name="jm.dbf", stored_name="jm.dbf"))
    s.add(ErpBomItem(domain="PANJIT", wafer_part_no="WAF002552", wafer_type="5SM011030ATA-K",
                     wafer_vendor="璟茂", product_part_no="SB36_R1_00001", pj_type="SB36"))
    s.commit()
    yield s
    s.close()


def test_resolve_plan_apply(db, tmp_path):
    p = tmp_path / "v.xlsm"
    _single(p)
    res = resolve(db, "PANJIT", read_totallist(str(p)))
    assert res.problems == []
    assert (res.product, res.product_code, res.vendor.code) == (None, "5SM011030ATA", "JM")
    assert [(m.param, m.sure) for m in res.matches] == [
        ("RXDATA1", True), ("RXDATA7", True), ("RXDATA9", True)]

    plans = plan_rules(db, res)
    assert [(pl.param, pl.q2, pl.q3, pl.scale, pl.status) for pl in plans] == [
        ("RXDATA1", (0, 310), (0, 320), None, "new"),
        ("RXDATA7", (33, 150), (None, None), -1, "new"),
        ("RXDATA9", (0, 1), (None, None), 1000, "new")]

    out = apply_rules(db, "PANJIT", res, plans, user_id=1)
    db.commit()
    assert (out["created"], out["updated"]) == (3, 0)
    prod = db.query(Product).one()
    assert (prod.product_code, prod.wafer_part_no, prod.vendor_id) == ("5SM011030ATA", "WAF002552", 1)
    r = db.query(ReviewRule).filter_by(param_name="RXDATA7").one()
    # One workbook per finished product: filed under that product (SB36).
    group = db.query(ProductGroup).one()
    assert (group.name, group.pj_types) == ("SB36", '["SB36"]')
    assert (r.q2_lower, r.q2_upper, r.scale, r.group_id) == (33, 150, -1, group.id)

    # Again: nothing changes.
    res2 = resolve(db, "PANJIT", read_totallist(str(p)))
    assert {pl.status for pl in plan_rules(db, res2)} == {"same"}


def test_multi_group_rules_go_to_groups(db, tmp_path):
    p = tmp_path / "m.xlsm"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "TotalList"
    ws["A2"], ws["B2"] = "Wafer Type : ", "WAF002552"
    ws["A22"], ws["B22"], ws["C22"] = "成品型號 : ", "電性項目 : ", "RXDATA1"
    ws["B23"], ws["C23"] = "欄位 : ", 4
    ws["B24"], ws["C24"] = "需乘上數值 : ", 1
    for r, (g, label, v) in enumerate([("A/B", "內規上限", 10), ("A/B", "內規下限", 1),
                                       ("C", "內規上限", 20), ("C", "內規下限", 2)], start=27):
        ws.cell(r, 1, g)
        ws.cell(r, 2, label)
        ws.cell(r, 3, v)
    wb.save(p)
    res = resolve(db, "PANJIT", read_totallist(str(p)))
    plans = plan_rules(db, res)
    assert [(pl.group, pl.q2) for pl in plans] == [("A/B", (1, 10)), ("C", (2, 20))]
    apply_rules(db, "PANJIT", res, plans, user_id=1)
    db.commit()
    groups = {g.name: g for g in db.query(ProductGroup)}
    assert set(groups) == {"A/B", "C"} and groups["A/B"].pj_types == '["A", "B"]'
    assert db.query(ReviewRule).filter(ReviewRule.group_id.isnot(None)).count() == 2
    assert db.query(ReviewRule).filter(ReviewRule.group_id.is_(None)).count() == 0


def test_supplier_names_traditional_and_simplified(db):
    db.add(Vendor(id=2, code="GH", name="广闳"))
    db.commit()
    assert vendor_by_name(db, "PANJIT", "廣閎").code == "GH"
    assert vendor_by_name(db, "PANJIT", "不存在") is None


def test_preview_then_confirm_through_the_api(db, tmp_path, monkeypatch):
    import io
    from fastapi import UploadFile
    from app.models.user import User
    from app.models.review import RuleRevision
    from app.routers import vba_import as api
    monkeypatch.setattr(api.settings, "UPLOAD_DIR", str(tmp_path))
    db.add(User(id=1, employee_id="pj", name="強茂", password_hash="x", role="user", domain="PANJIT"))
    db.commit()
    p = tmp_path / "v.xlsm"
    _single(p)
    up = UploadFile(filename="SB36良率統計.xlsm", file=io.BytesIO(p.read_bytes()))
    (row,) = api.preview(files=[up], site="", db=db, user=db.get(User, 1))
    assert row["ready"] and row["product_code"] == "5SM011030ATA" and not row["product_exists"]
    assert [r["status"] for r in row["rules"]] == ["new", "new", "new"]
    assert db.query(ReviewRule).count() == 0                 # preview writes nothing

    out = api.confirm(api.ConfirmRequest(files=[api.ConfirmFile(token=row["token"],
                                                                 file_name=row["file_name"])]),
                      db=db, user=db.get(User, 1))
    assert out["results"][0]["created"] == 3
    assert db.query(ReviewRule).count() == 3
    rev = db.query(RuleRevision).one()
    assert rev.action == "import" and rev.version == out["version"]
    assert not os.path.exists(tmp_path / row["token"])       # token cleaned up


def test_vendor_found_by_name_even_if_linked_to_another_site(db):
    from app.models.vendor import VendorDomain
    db.add(Vendor(id=3, code="GH", name="广闳"))
    db.add(VendorDomain(vendor_id=3, domain="WXPJ"))
    db.commit()
    assert vendor_by_name(db, "PANJIT", "廣閎").code == "GH"


def test_template_with_the_vbas_own_names_wins(tmp_path, monkeypatch):
    """莫迅's "-Data.xls" files are read by 新順微's template (same tester); the
    VBA's item names are those files' titles. Mapping through 莫迅's own csv
    template named the rules "Igs_20", which no uploaded lot carries."""
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e)()
    s.add_all([Vendor(id=1, code="MX", name="莫迅"), Vendor(id=2, code="XSW", name="新顺微")])
    s.add(VendorFormat(id=1, vendor_id=1, format_name="MX csv", domain="PANJIT", header_row=1,
                       data_start_row=2, electrical_start_col=4, bin_col=3, wafer_id_source="single"))
    s.add(VendorFormat(id=2, vendor_id=2, format_name="XSW xls", domain="PANJIT", header_row=1,
                       data_start_row=2, electrical_start_col=4, bin_col=3, wafer_id_source="single"))
    s.add(ErpBomItem(domain="PANJIT", wafer_part_no="WAF004698", wafer_type="MMN4569M-K",
                     wafer_vendor="莫迅", product_part_no="PJA3440_R1_00001"))
    s.commit()
    cols = {1: {8: "Igs_20", 9: "Igs_Inv20"}, 2: {8: "3 Igss_20", 9: "4 Igss_-20"}}
    monkeypatch.setattr(vba_import, "template_columns", lambda f: cols[f.id])
    p = tmp_path / "mx.xlsm"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "TotalList"
    ws["A2"], ws["B2"] = "Wafer Type : ", "WAF004698"
    ws["A22"], ws["B22"], ws["C22"], ws["D22"] = "成品型號 : ", "電性項目 : ", "3 Igss_20", "4 Igss_-20"
    ws["B23"], ws["C23"], ws["D23"] = "欄位 : ", 8, 9
    ws["B24"], ws["C24"], ws["D24"] = "需乘上數值 : ", 1, 1
    for r, (label, v) in enumerate([("內規上限", 10), ("內規下限", 0)], start=27):
        ws.cell(r, 1, "PJA3440"); ws.cell(r, 2, label); ws.cell(r, 3, v); ws.cell(r, 4, v)
    wb.save(p)
    res = resolve(s, "PANJIT", read_totallist(str(p)))
    assert res.vendor.code == "MX" and not res.vendor_guessed      # the product's vendor stays
    assert res.fmt.format_name == "XSW xls"
    assert [m.param for m in res.matches] == ["3 Igss_20", "4 Igss_-20"]


def test_items_named_as_cp_titles_need_no_template(tmp_path, monkeypatch):
    """莫迅 MMN7230: no template sample runs its tests ("3 Igss_12" against the
    sample's "Igs_20"); its items are the -Data.xls column titles, so they name
    the rules directly."""
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e)()
    s.add(Vendor(id=1, code="MX", name="莫迅"))
    s.add(VendorFormat(id=1, vendor_id=1, format_name="MX csv", domain="PANJIT", header_row=1,
                       data_start_row=2, electrical_start_col=4, bin_col=3, wafer_id_source="single"))
    s.add(ErpBomItem(domain="PANJIT", wafer_part_no="WAF003900", wafer_type="MMN7230-K",
                     wafer_vendor="莫迅", product_part_no="PJA3412_R1_00001"))
    s.commit()
    monkeypatch.setattr(vba_import, "template_columns", lambda f: {8: "Igs_20", 9: "Igs_Inv20"})
    p = tmp_path / "mx.xlsm"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "TotalList"
    ws["A2"], ws["B2"] = "Wafer Type : ", "WAF003900"
    ws["A22"], ws["B22"], ws["C22"] = "成品型號 : ", "電性項目 : ", "3 Igss_12"
    ws["B23"], ws["C23"] = "欄位 : ", 8
    ws["B24"], ws["C24"] = "需乘上數值 : ", 1000000000
    for r, (label, v) in enumerate([("內規上限", 90), ("內規下限", -90)], start=27):
        ws.cell(r, 1, "PJA3412"); ws.cell(r, 2, label); ws.cell(r, 3, v)
    wb.save(p)
    res = resolve(s, "PANJIT", read_totallist(str(p)))
    assert res.problems == [] and res.vendor.code == "MX"
    assert [m.param for m in res.matches] == ["3 Igss_12"]


def _single_for(path, pj, vf_hi, total, edge, accept):
    _single(path)
    wb = openpyxl.load_workbook(path)
    ws = wb["TotalList"]
    ws["B5"] = pj + "_R1_00001"
    ws["B19"] = vf_hi
    ws["D1"], ws["E1"] = "允收良率", accept
    ws["A10"], ws["B10"] = "CP 總Die數 : ", total
    ws["G1"], ws["H1"] = "Edge Die Bin_1 : ", edge
    wb.save(path)


def test_two_finished_products_on_one_chip_keep_their_own_limits(db, tmp_path):
    """岡山 writes one VBA per finished product; BAS40CW and RB751V-40 are made
    from the same chip. Importing the second must not overwrite the first."""
    a, b = tmp_path / "BAS40CW_R1_00001_NEW程式.xlsm", tmp_path / "RB751V-40_R1_00001_NEW程式.xlsm"
    _single_for(a, "BAS40CW", 310, 1520, 47, 0.95)
    _single_for(b, "RB751V-40", 290, 1513, 36, 0.85)
    for p in (a, b):
        res = resolve(db, "PANJIT", read_totallist(str(p), p.name))
        apply_rules(db, "PANJIT", res, plan_rules(db, res), user_id=1)
    db.commit()
    groups = {g.name: g for g in db.query(ProductGroup)}
    assert set(groups) == {"BAS40CW", "RB751V-40"}
    assert (float(groups["BAS40CW"].accept_yield), float(groups["RB751V-40"].accept_yield)) == (0.95, 0.85)
    vf = {groups[n].id: n for n in groups}
    got = {vf[r.group_id]: r.q2_upper for r in db.query(ReviewRule).filter_by(param_name="RXDATA1")}
    assert got == {"BAS40CW": 310, "RB751V-40": 290}
    prod = db.query(Product).one()
    assert prod.total_die == 1520                     # kept once set
    assert prod.edge_bins == "47,36"                  # both edge bins count
    assert prod.accept_yield is None                  # per finished product instead


def test_the_file_name_names_the_finished_product():
    from app.services.vba_rules import pj_types_from_name as f
    assert f("內規-SB24AFC_R1_00001_NEW程式.xlsm") == ["SB24AFC"]
    assert f("SS1060XFL_R1_00001_ SS2060FL_R1_000A1_NEW程式.xlsm") == ["SS1060XFL", "SS2060FL"]
    # The 成品型號 cell copied from another product does not win over the name.
    assert f("SB34AFC_R1_00001_ 良率統計NEW_.xlsm", "SS3040HE_R1_00001") == ["SB34AFC"]


def test_an_erp_chip_with_a_cp_suffix_is_the_same_chip(db, tmp_path):
    """The ERP 用料表 writes half its chips "WAF002568_CP"; the VBA "WAF002568"."""
    from app.services.wafer_part import chip_base
    assert chip_base("WAF902568_CP") == "WAF002568" and chip_base("WAF002568") == "WAF002568"
    db.query(ErpBomItem).delete()
    db.add(ErpBomItem(domain="PANJIT", wafer_part_no="WAF002552_CP", wafer_type="5SM011030ATA-K",
                      wafer_vendor="璟茂", product_part_no="WAF002552_CP", pj_type="N/A"))
    db.commit()
    p = tmp_path / "SB36_R1_00001_NEW程式.xlsm"
    _single(p)
    res = resolve(db, "PANJIT", read_totallist(str(p), p.name))
    assert res.problems == [] and res.product_code == "5SM011030ATA"
