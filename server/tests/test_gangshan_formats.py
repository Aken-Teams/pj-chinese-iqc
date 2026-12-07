# -*- coding: utf-8 -*-
"""Auto-detection on 岡山's vendor samples (2026-12).

岡山 handed over one sample per vendor. Users do not tune templates, so each
file is run through the wizard's own detection and parsed with the proposed
template - what a person gets by dropping the file in and pressing save.
Each case pins what that vendor's file must read as, and names the rule that
made it work.
"""

import os

import pytest

from app.routers.format_wizard import (_draft_parser, _lot_from_filename, _propose_merge,
                                       _template_from, _wafer_from_filename)
from app.services.parser.grid import open_grid
from app.services.parser.layout_detect import detect_layout

ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "data", "CP Data",
                    "資料彙整", "1.供應商格式")


def _read(rel):
    path = os.path.join(ROOT, *rel.split("/"))
    if not os.path.exists(path):
        pytest.skip("sample missing")
    name = os.path.basename(path)
    grid = open_grid(path)
    det = detect_layout(grid)
    _wafer_from_filename(det, name)
    _lot_from_filename(det, name)
    _propose_merge(det, grid, path)
    tpl = _template_from(det, grid, name)
    return tpl, _draft_parser("X", tpl).parse(path)


def _dies(result):
    return sum(len(w.dies) for w in result.wafers)


def _good(result):
    return sum(w.bin1_count for w in result.wafers)


def test_jingmao_dbf_id_columns_at_both_ends():
    # BINNO in column 3, X/Y in columns 32-33: the electrical block is between.
    tpl, r = _read("01.璟茂/SK268218-01-01.dbf")
    assert tpl["electrical_start_col"] == 4
    assert len(r.param_names) == 30
    assert _dies(r) == 1712 and _good(r) == 1449


def test_jieli_one_wafer_per_sheet():
    # Five sheets 64709223-01-11# .. -15#, a stats table and a summary block
    # above the dies, GO:/NG: count rows that are not limits.
    tpl, r = _read("07.杰利/E265090005.xls")
    assert tpl["wafer_id_source"] == "sheet"
    assert sorted(w.wafer_id for w in r.wafers) == ["11", "12", "13", "14", "15"]
    assert tpl["electrical_start_col"] == 4 and tpl["bin_col"] == 2
    assert tpl.get("upper_limit_row") is None  # GO:/NG: rows rejected
    assert r.lot_id == "64709223-01"


def test_dazhong_inline_lot_and_median_stats():
    # "Lot_ID:FA67-3634-01" in one cell; Median/Max/Min rows are statistics.
    tpl, r = _read("12.大中/HAUC71.1_01_CP2_20260603.csv")
    assert tpl.get("upper_limit_row") is None and tpl.get("lower_limit_row") is None
    assert r.product_id == "WMP0078A"
    assert r.lot_id == "HAUC71.1"
    assert len(r.param_names) == 8


def test_dazhong_formula_rows_are_not_limits():
    tpl, r = _read("12.大中/FA67-3634-01.csv")
    assert tpl["electrical_start_col"] == 2
    assert r.lot_id == "FA67-3634"
    assert all(s.lower_limit is None and s.upper_limit is None for s in r.cp_specs)


def test_phenitec_blank_spacer_columns():
    tpl, r = _read("02.Phenitec/20260904PJT_Tr----_O00001_5_ChipData.csv")
    assert tpl.get("param_cols") and len(tpl["param_cols"]) == 16
    assert len(r.param_names) == 16


def test_yuanlong_empty_device_cell_is_not_the_next_label():
    # "DEVICE  : | (blank) | LOT NAME  :" - no 型號 rather than "LOT NAME :".
    tpl, r = _read("04.元隆/FH125000-02.CSV")
    assert not r.product_id
    assert r.lot_id == "FH125000"
    assert len(r.param_names) >= 8


def test_chuangyuan_lenient_xls_and_dominant_good_bin():
    # xlrd calls the workbook corrupt; Excel opens it. Good dies are bin 81.
    tpl, r = _read("35.創圓/EK58962-01.xls")
    assert (tpl.get("pass_rule"), tpl.get("pass_value")) == ("equals", "81")
    assert _dies(r) == 1771 and _good(r) == 1672


@pytest.mark.parametrize("rel,lot,dies", [
    ("06.博盛/PM002A-NDVS-C7-CGNGL0-01.csv", "CGNGL0", 440),
    ("08.莫迅/L00698-001-Data.xls", "L00698", 2280),
    ("15.力源/HATV43.1-19.csv", "HATV43.1", 1000),
    ("16.昇陽/H3G786.1-01.csv", "H3G786.1", 1656),
    ("18.翰特/N1KQ01450_01.csv", "KQ01450", 6096),
    ("30.綠星/RGMGD1-01.csv", "RGMGD1", 3000),
    ("34.新順微/S1XK101E-AM267249P_01.xlsx", "AM267249P", 1060),
])
def test_vendors_that_read_cleanly(rel, lot, dies):
    _tpl, r = _read(rel)
    assert r.lot_id == lot
    assert len(r.wafers) == 1 and _dies(r) == dies
    assert _good(r) > dies * 0.7
