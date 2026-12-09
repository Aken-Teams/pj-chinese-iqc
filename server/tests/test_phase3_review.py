# -*- coding: utf-8 -*-
"""三廠整合 phase 3: percentiles, edge dies, per-product yields, re-upload
versions, the abnormal-judgement reason and the chip picker.

Figures follow 強茂's VBA (CP Data Analysis _莫迅_MMP3136E.xlsm):
  CP Yield = good dies / (CP 總Die數 - dies in an Edge Die Bin)
  5%_Tile / 95%_Tile = Excel PERCENTILE
"""
import numpy as np
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models.die_data import DieData, ElectricalValue
from app.models.erp_bom import ErpBomItem
from app.models.lot import Lot
from app.models.product import Product, ProductGroup
from app.models.review import ReviewGroupResult, ReviewResult, ReviewRule
from app.models.vendor import Vendor
from app.models.wafer import Wafer
from app.services.review_engine import (calculate_wafer_param_review, execute_review,
                                        parse_bins, yield_base)

SITE = "PANJIT"


# ---------------------------------------------------------------------------
# Pure calculations
# ---------------------------------------------------------------------------

def test_percentiles_match_excel_percentile():
    vals = [1.574, 1.596, 1.612, 1.636, 1.74365, 1.5, 1.8, 1.65, 1.62, 1.61]
    calc = calculate_wafer_param_review(vals, 10, None, None, None, None, None, None)
    # Excel PERCENTILE(range, 0.05) is linear interpolation over n-1 steps.
    s = sorted(vals)
    k = 0.05 * (len(s) - 1)
    excel_p05 = s[int(k)] + (k - int(k)) * (s[int(k) + 1] - s[int(k)])
    assert calc["p05"] == pytest.approx(excel_p05)
    assert calc["p95"] == pytest.approx(float(np.percentile(vals, 95)))


def test_no_readings_no_percentiles():
    calc = calculate_wafer_param_review([], 10, None, None, None, None, None, None)
    assert calc["p05"] is None and calc["p95"] is None


def test_edge_bins_text():
    assert parse_bins("47") == {47}
    assert parse_bins("2, 3，5、1") == {2, 3, 5}       # bin 1 is good, never edge
    assert parse_bins(None) == set() and parse_bins("abc") == set()


def test_yield_base():
    assert yield_base(1360, None, 0) == 1360           # nothing set: the file's dies
    assert yield_base(1360, 1368, 0) == 1368           # CP 總Die數 wins
    assert yield_base(1360, 1368, 8) == 1360           # minus edge dies
    assert yield_base(10, None, 20) == 0


# ---------------------------------------------------------------------------
# The review on a lot
# ---------------------------------------------------------------------------

@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Vendor(id=1, code="MX", name="莫迅"))
    s.commit()
    yield s
    s.close()


def _lot(db, bins_and_values, *, total_die=None, edge_bins=None, accept=None):
    """One wafer; dies as (bin, VTH reading)."""
    p = Product(product_code="MMP3136E", domain=SITE, vendor_id=1,
                total_die=total_die, edge_bins=edge_bins, accept_yield=accept)
    db.add(p)
    db.flush()
    lot = Lot(lot_id="N96942", product_id=p.id, domain=SITE, status="pending")
    db.add(lot)
    db.flush()
    w = Wafer(lot_id=lot.id, wafer_id="01", gross_die=len(bins_and_values),
              bin1_count=sum(1 for b, _ in bins_and_values if b == 1))
    db.add(w)
    db.flush()
    for i, (b, v) in enumerate(bins_and_values, start=1):
        db.add(DieData(id=i, wafer_id=w.id, bin=b))
        db.flush()
        if v is not None:
            db.add(ElectricalValue(id=i, die_id=i, param_name="VTH", value=v))
    db.commit()
    return p, lot, w


def test_edge_dies_are_taken_off_the_base(db):
    # 8 good, 2 in edge bin 47: 8 / (10 - 2) = 100%, not 80%.
    dies = [(1, 1.0)] * 8 + [(47, None)] * 2
    p, lot, w = _lot(db, dies, edge_bins="47")
    db.add(ReviewRule(product_id=p.id, param_name="VTH", q2_lower=0.5, q2_upper=1.5))
    db.commit()
    execute_review(db, lot.id)
    db.refresh(w)
    assert w.edge_die == 2
    assert float(w.bin1_yield) == pytest.approx(1.0)
    rr = db.query(ReviewResult).one()
    assert float(rr.q2_yield) == pytest.approx(1.0)
    assert rr.p05 == pytest.approx(1.0) and rr.p95 == pytest.approx(1.0)


def test_total_die_setting(db):
    dies = [(1, 1.0)] * 9 + [(5, None)]
    p, lot, w = _lot(db, dies, total_die=12)
    execute_review(db, lot.id)
    db.refresh(w)
    assert float(w.bin1_yield) == pytest.approx(9 / 12)
    assert w.edge_die is None


def test_nothing_set_keeps_todays_yield(db):
    dies = [(1, 1.0)] * 9 + [(5, None)]
    p, lot, w = _lot(db, dies)
    w.bin1_yield = 0.9
    db.commit()
    execute_review(db, lot.id)
    db.refresh(w)
    assert float(w.bin1_yield) == pytest.approx(0.9)
    assert float(db.query(ReviewResult).one().bin1_yield) == pytest.approx(0.9)


def test_each_group_is_judged_on_its_own_limits(db):
    vals = [0.6, 0.8, 1.0, 1.2, 1.4]
    p, lot, w = _lot(db, [(1, v) for v in vals], accept=0.95)
    wide = ProductGroup(product_id=p.id, name="PJA3432", sort_order=0)
    tight = ProductGroup(product_id=p.id, name="PJC7400B", sort_order=1)
    db.add_all([wide, tight])
    db.flush()
    db.add_all([
        ReviewRule(product_id=p.id, group_id=wide.id, param_name="VTH",
                   q2_lower=0.5, q2_upper=1.5, q3_lower=0.5, q3_upper=1.5),
        ReviewRule(product_id=p.id, group_id=tight.id, param_name="VTH",
                   q2_lower=0.7, q2_upper=1.3, q3_lower=0.9, q3_upper=1.1),
        # A parameter this file does not measure is skipped, not failed.
        ReviewRule(product_id=p.id, group_id=tight.id, param_name="BVDSS", q3_lower=30),
    ])
    db.commit()
    execute_review(db, lot.id)
    rows = {(r.group_id, r.param_name): r for r in db.query(ReviewGroupResult)}
    assert float(rows[(wide.id, None)].q3_yield) == pytest.approx(1.0)
    assert float(rows[(tight.id, "VTH")].q2_yield) == pytest.approx(0.6)
    assert float(rows[(tight.id, None)].q3_yield) == pytest.approx(0.2)
    assert (tight.id, "BVDSS") not in rows
    # The product's own rules (none here) are untouched by the groups.
    assert all(r.q2_yield is None for r in db.query(ReviewResult))

    from app.routers.review import get_group_results

    class _Admin:
        role = "admin"
        domain = None
    out = get_group_results(lot.id, db, _Admin())
    by = {g["name"]: g for g in out["groups"]}
    assert out["acceptYield"] == 95.0
    assert by["PJA3432"]["verdict"] == "PASS" and by["PJA3432"]["q3Yield"] == 100.0
    assert by["PJC7400B"]["verdict"] == "FAIL" and by["PJC7400B"]["q3Yield"] == 20.0


def test_rerun_replaces_group_rows(db):
    p, lot, w = _lot(db, [(1, 1.0)] * 3)
    g = ProductGroup(product_id=p.id, name="A", sort_order=0)
    db.add(g)
    db.flush()
    db.add(ReviewRule(product_id=p.id, group_id=g.id, param_name="VTH", q3_lower=0, q3_upper=2))
    db.commit()
    execute_review(db, lot.id)
    execute_review(db, lot.id)
    assert db.query(ReviewGroupResult).count() == 2     # one param row + combined


# ---------------------------------------------------------------------------
# Abnormal judgement needs a reason
# ---------------------------------------------------------------------------

def _confirm(db, lot, judgement, note=None):
    from app.routers.review import confirm_judgement
    from app.schemas.review import ConfirmJudgementRequest

    class _U:
        id = 1
        name = "pj"
        role = "admin"
        domain = None
    return confirm_judgement(ConfirmJudgementRequest(lot_id=lot.id, judgement=judgement, note=note),
                             db, _U())


@pytest.mark.parametrize("system,chosen,needs", [
    ("PASS", "PASS", False),
    ("PASS", "HOLD", True),
    ("HOLD", "PASS", True),
    ("HOLD", "HOLD", True),
    ("WARN", "WARN", True),
])
def test_reason_required_when_abnormal(db, system, chosen, needs):
    p, lot, w = _lot(db, [(1, 1.0)])
    lot.judgement = system
    db.commit()
    if needs:
        with pytest.raises(HTTPException) as e:
            _confirm(db, lot, chosen, "  ")
        assert e.value.detail["code"] == "reason_required"
        assert _confirm(db, lot, chosen, "客戶同意特採")["success"]
    else:
        assert _confirm(db, lot, chosen)["success"]


def test_withdrawing_needs_no_reason(db):
    p, lot, w = _lot(db, [(1, 1.0)])
    lot.judgement = "HOLD"
    db.commit()
    assert _confirm(db, lot, None)["success"]


# ---------------------------------------------------------------------------
# Re-uploading a lot: overwrite or keep the old version
# ---------------------------------------------------------------------------

def _parsed(wafers):
    from app.services.parser.base import ParsedWafer, ParseResult
    return ParseResult(product_id="MMP3136E", lot_id="N96942", mark_lot_id=None,
                       test_program=None, vendor_code="MX",
                       wafers=[ParsedWafer(wafer_id=w, gross_die=0, bin1_count=0, dies=[])
                               for w in wafers],
                       cp_specs=[], param_names=["VTH"], total_rows=0)


def _upload(db, wafers, mode="overwrite"):
    from app.routers.upload import _ERR, _persist_result
    return _persist_result(_parsed(wafers), db, _ERR["zh-TW"], domain=SITE,
                           file_name="N96942.xls", on_duplicate=mode)


def test_overwrite_replaces_in_the_same_lot(db, monkeypatch):
    # _purge_wafer's DELETE … JOIN is MySQL syntax; the wafers here have no dies.
    from sqlalchemy import text
    import app.routers.upload as up
    monkeypatch.setattr(up, "_purge_wafer",
                        lambda s, wid: s.execute(text("DELETE FROM wafers WHERE id = :w"), {"w": wid}))
    first = _upload(db, ["01", "02"])
    again = _upload(db, ["02"])
    assert again["lotId"] == first["lotId"] and again["version"] is None
    assert db.query(Lot).count() == 1


def test_keep_files_a_new_version(db):
    first = _upload(db, ["01", "02"])
    again = _upload(db, ["02", "03"], mode="keep")
    assert again["lotId"] != first["lotId"] and again["version"] == 2
    old = db.get(Lot, first["lotId"])
    assert old.replaced_by == again["lotId"]
    assert {w.wafer_id for w in old.wafers} == {"01", "02"}      # old data untouched
    # The next file joins the newest version.
    third = _upload(db, ["04"])
    assert third["lotId"] == again["lotId"]


def test_keep_with_new_wafers_only_still_merges(db):
    first = _upload(db, ["01"])
    again = _upload(db, ["02"], mode="keep")
    assert again["lotId"] == first["lotId"] and again["mergedIntoExisting"]


def test_preview_reports_the_existing_lot(db):
    from app.routers.upload import _existing_lot
    assert _existing_lot(db, "MMP3136E", "N96942", SITE, ["01"]) is None
    _upload(db, ["01", "02"])
    out = _existing_lot(db, "MMP3136E", "N96942", SITE, ["02", "03"])
    assert out["wafers"] == 2 and out["overlap"] == ["02"] and out["version"] == 1


# ---------------------------------------------------------------------------
# Chip number at upload
# ---------------------------------------------------------------------------

def test_chip_number_from_product_and_from_file_name(db):
    from app.routers.upload import _wafer_part_for
    db.add(ErpBomItem(domain=SITE, wafer_part_no="WAF004595", wafer_type="MMP3136E-K",
                      product_part_no="PJA3432_R1_00001"))
    db.commit()
    # A 型號 without its own chip number: the ERP line for that chip model.
    assert _wafer_part_for(db, SITE, "MMP3136E", "x.xls") == ("WAF004595", None)
    # No 型號: the WAF in the file name (k number folds to pcs) names it.
    assert _wafer_part_for(db, SITE, None, "WAF904595_N96942.xls") == ("WAF004595", "MMP3136E")
    # A product already carrying the chip number wins.
    db.add(Product(product_code="MMP3136E-NEW", domain=SITE, wafer_part_no="WAF004595"))
    db.commit()
    assert _wafer_part_for(db, SITE, None, "WAF004595.xls")[1] == "MMP3136E-NEW"
    assert _wafer_part_for(db, SITE, None, "N96942.xls") == (None, None)


# ---------------------------------------------------------------------------
# VBA import carries the die settings
# ---------------------------------------------------------------------------

def test_vba_die_settings_read_and_planned(tmp_path):
    import openpyxl
    from app.services.vba_import import settings_changes
    from app.services.vba_rules import read_totallist

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "TotalList"
    rows = {1: ["分析程式名稱 : ", "x.xlsm", None, None, "晶片允收良率 : ", 0.9, "Edge Die Bin_1 : ", 47],
            2: ["晶片料號 : ", "WAF002614", None, None, None, None, "Edge Die Bin_2 : ", 1],
            5: ["成品型號 : ", "TS2100S_R1_00001"],
            10: ["CP 總Die數 :", 1078],
            14: ["電性項目 : ", "RXDATA4--ZZT"], 15: ["欄位 : ", 7], 16: ["需乘上數值 : ", 1],
            19: ["PJ 內規上限 : ", 5], 20: ["PJ 內規下限 : ", 1]}
    for r, vals in rows.items():
        for c, v in enumerate(vals, start=1):
            ws.cell(r, c, v)
    path = tmp_path / "TS2100S_良率統計.xlsm"
    wb.save(path)

    spec = read_totallist(str(path))
    assert spec.total_die == 1078 and spec.edge_bins == [47] and spec.acceptance_yield == 0.9
    # One workbook per finished product: the chip keeps the die settings, the
    # 允收良率 belongs to the finished product (TS2100S) - see group_settings.
    assert settings_changes(None, spec) == {"total_die": (None, 1078), "edge_bins": (None, "47")}
    from app.services.vba_import import group_settings
    assert group_settings(None, spec) == {"group_accept_yield": (None, 0.9)}
    same = Product(product_code="TS2100S", total_die=1078, edge_bins="47")
    assert settings_changes(same, spec) == {}


def test_migration_036_adds_columns_twice_safely():
    import importlib.util
    import os
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import inspect, text

    path = os.path.join(os.path.dirname(__file__), "..", "alembic", "versions", "036_review_phase3.py")
    spec = importlib.util.spec_from_file_location("m036", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    e = create_engine("sqlite://")
    with e.begin() as c:
        for ddl in ("CREATE TABLE products (id INTEGER PRIMARY KEY, product_code VARCHAR(50))",
                    "CREATE TABLE product_groups (id INTEGER PRIMARY KEY, product_id INTEGER)",
                    "CREATE TABLE lots (id INTEGER PRIMARY KEY, lot_id VARCHAR(50))",
                    "CREATE TABLE wafers (id INTEGER PRIMARY KEY, lot_id INTEGER)",
                    "CREATE TABLE review_results (id INTEGER PRIMARY KEY, wafer_id INTEGER)"):
            c.execute(text(ddl))
        c.execute(text("INSERT INTO lots VALUES (1, 'A670996')"))
    for _ in range(2):
        with e.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                mod.upgrade()
    i = inspect(e)
    assert {"p05", "p95"} <= {c["name"] for c in i.get_columns("review_results")}
    assert {"total_die", "edge_bins", "accept_yield"} <= {c["name"] for c in i.get_columns("products")}
    assert {"version", "replaced_by"} <= {c["name"] for c in i.get_columns("lots")}
    assert "review_group_results" in i.get_table_names()
    with e.connect() as c:
        assert tuple(c.execute(text("SELECT lot_id, version FROM lots")).one()) == ("A670996", None)


def test_group_rule_answers_for_another_spelling(db):
    """莫迅 csv writes "VTH" where the -Data.xls writes "8 Vth_250"; the VBA
    import records the second as a spelling of the first."""
    from app.models.param_alias import ParamAlias
    p, lot, w = _lot(db, [(1, v) for v in (0.6, 1.0, 1.4)])
    db.query(ElectricalValue).update({ElectricalValue.param_name: "8 Vth_250"})
    g = ProductGroup(product_id=p.id, name="PJA3440", sort_order=0)
    db.add(g)
    db.flush()
    db.add(ReviewRule(product_id=p.id, group_id=g.id, param_name="VTH", q3_lower=0.5, q3_upper=1.1))
    db.add(ParamAlias(product_id=p.id, sheet_name="8 Vth_250", param_name="VTH"))
    db.commit()
    execute_review(db, lot.id)
    rows = {r.param_name: r for r in db.query(ReviewGroupResult)}
    assert float(rows["8 Vth_250"].q3_yield) == pytest.approx(2 / 3, abs=1e-4)
    assert float(rows[None].q3_yield) == pytest.approx(2 / 3, abs=1e-4)


def test_vba_import_records_the_spelling(db):
    from app.models.param_alias import ParamAlias
    from app.services.vba_import import ItemMatch, _record_aliases
    p, lot, w = _lot(db, [(1, 1.0)])
    _record_aliases(db, p.id, [ItemMatch("3 Igss_20", 8, "Igs_20", 1, False),
                               ItemMatch("Rds_10", 17, "Rds_10", 1, True),
                               ItemMatch("9 Idss_40", 14, None, 1, False)])
    db.commit()
    assert [(a.sheet_name, a.param_name) for a in db.query(ParamAlias)] == [("3 Igss_20", "Igs_20")]


def test_file_chip_number_names_the_model(db):
    """茂矽 writes its own product name and 強茂's WAF beside it."""
    from app.routers.upload import _chip_product
    db.add(ErpBomItem(domain=SITE, wafer_part_no="WAF009287", wafer_type="MSMFB012060CB0-K",
                      product_part_no="PJ1"))
    db.commit()
    assert _chip_product(db, SITE, "P40PJ009N60053", ["WAF009287"]) == "MSMFB012060CB0"
    assert _chip_product(db, SITE, "P40PJ009N60053", []) is None
    assert _chip_product(db, "PJXZ", "P40PJ009N60053", ["WAF009287"]) is None   # no ERP there
    db.add(Product(product_code="P40PJ009N60053", domain=SITE))
    db.commit()
    assert _chip_product(db, SITE, "P40PJ009N60053", ["WAF009287"]) is None     # known 型號 wins


def test_vendor_model_without_plating_mark_finds_the_erp_chip(db):
    """晶新微's program names BZX84C6V2; the ERP 用料表 BZX84C6V2(Sn)-K."""
    from app.routers.upload import _chip_product
    db.add(ErpBomItem(domain=SITE, wafer_part_no="WAF014059_CP", wafer_type="BZX84C6V2(Sn)-K",
                      wafer_vendor="晶新微", product_part_no="X"))
    db.add(ErpBomItem(domain=SITE, wafer_part_no="WAF014022_CP", wafer_type="BZX84B6V2(Sn)-K",
                      wafer_vendor="晶新微", product_part_no="Y"))
    db.commit()
    assert _chip_product(db, SITE, "BZX84C6V2", []) == "BZX84C6V2(Sn)"
    assert _chip_product(db, SITE, "T89", []) is None
    assert _chip_product(db, SITE, "BZX84", []) is None            # many fit: not guessed


def test_vendor_code_in_the_file_name_finds_the_erp_chip(db):
    """博盛 names its file after its own chip code, which the ERP 用料表 writes
    in brackets: PM002A-NDVS-C7-CGNGL0-01.csv -> MSG80N040(PM002A-NDVS)."""
    from app.routers.upload import _erp_model_from_name, _wafer_part_for
    for waf, wt in (("WAF008691", "MSG80N040(PM002A-NDVS)-K"), ("WAF007937", "MSG10N060(PM002A-NFVS)-K")):
        db.add(ErpBomItem(domain=SITE, wafer_part_no=waf, wafer_type=wt, wafer_vendor="博盛",
                          product_part_no="X"))
    db.commit()
    assert _erp_model_from_name(db, SITE, "PM002A-NDVS-C7-CGNGL0-01.csv") == ("WAF008691", "MSG80N040(PM002A-NDVS)")
    assert _wafer_part_for(db, SITE, None, "PM002A-NDVS-C7-CGNGL0-01.csv") == ("WAF008691", "MSG80N040(PM002A-NDVS)")
    assert _erp_model_from_name(db, SITE, "PM002A-C7-CGNGL0-01.csv") == (None, None)   # both fit: not guessed
    assert _erp_model_from_name(db, "PJXZ", "PM002A-NDVS-C7.csv") == (None, None)
