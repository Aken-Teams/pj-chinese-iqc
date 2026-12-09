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
    # RXDATA1..28; X / Y after them are coordinates, not parameters.
    assert len(r.param_names) == 28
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
    # 1,767 dies: the AVE: / MAX: / MIN: / STDEV: rows under them are statistics,
    # once counted as four more dies.
    assert _dies(r) == 1767 and _good(r) == 1672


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


def test_dazhong_last_test_column_filled_means_good():
    # 大中's VBA: the tester stops at the first failure, so a die with a
    # reading in the last test passed. 2366 / 2383 = 99.29%, the yield the file
    # itself states; dies with no readings at all still count.
    tpl, r = _read("12.大中/HAUC71.1_01_CP2_20260603.csv")
    assert (tpl.get("pass_rule"), tpl.get("pass_col")) == ("filled", 9)
    assert _dies(r) == 2383 and _good(r) == 2366


@pytest.mark.parametrize("rel,dies", [
    ("36.晶新微/Z2V4DB-2652178-02.xls", 884),     # VBA: CP 總Die數 884
    ("34.新順微/S1XK101E-65124G_01.xls", 1059),   # 徐州's template: 1059
])
def test_scientific_copy_sheet_is_not_merged(rel, dies):
    tpl, r = _read(rel)
    assert not tpl.get("merge_sheets")
    assert _dies(r) == dies


def test_maoxi_many_wafers_by_die_id_and_table_metadata():
    # Die ids "01_1": wafer before the underscore; a lone "01" line opens each
    # wafer and is not a die; X / Y follow the measurements; lot and 型號 sit in
    # a small table (labels over values).
    tpl, r = _read("05.茂矽/NP92384.raw.xls")
    assert len(r.wafers) == 25 and _dies(r) == 1250
    assert len(r.param_names) == 9
    assert (r.lot_id, r.product_id) == ("NP92384", "P40PJ009N60053")


def test_weixi_dies_on_third_sheet_ids_on_the_first():
    # Opens on "Summary information"; the dies are on DUT_DATA; "Lot Id:
    # RWQW3-01" on the summary gives lot RWQW3, wafer 01. 1682 / 1736 good is
    # the 96.89% the summary itself prints.
    import os as _os
    from app.routers.format_wizard import _data_sheet, _ids_from_first_sheet
    path = _os.path.join(ROOT, "39.微矽", "RWQW31_2026-08-19_16_58_58.xls")
    if not _os.path.exists(path):
        pytest.skip("sample missing")
    sheet = _data_sheet(path)
    assert sheet == "DUT_DATA"
    grid = open_grid(path, sheet_selector=sheet)
    det = detect_layout(grid)
    _ids_from_first_sheet(det, path)
    tpl = _template_from(det, grid, _os.path.basename(path))
    r = _draft_parser("X", tpl).parse(path)
    assert (r.lot_id, [w.wafer_id for w in r.wafers]) == ("RWQW3", ["01"])
    assert _dies(r) == 1736 and _good(r) == 1682


def test_hanlei_dies_on_25_sheets_behind_the_report():
    # Opens on a per-wafer summary (REP); the dies are on DAT_01..DAT_25, one
    # wafer each, 4000 dies, "Wafer no." on every row. Read from the report
    # alone it looked like a file with no die data at all.
    import os as _os
    from app.routers.format_wizard import _data_sheet
    path = _os.path.join(ROOT, "13.漢磊", "B61200311-S_CP_DATA.xlsx")
    if not _os.path.exists(path):
        pytest.skip("sample missing")
    sheet = _data_sheet(path)
    assert sheet == "DAT_01"
    grid = open_grid(path, sheet_selector=sheet)
    det = detect_layout(grid)
    _propose_merge(det, grid, path)
    tpl = _template_from(det, grid, _os.path.basename(path))
    r = _draft_parser("X", tpl).parse(path)
    assert len(r.wafers) == 25 and _dies(r) == 100000
    assert _good(r) == 99964


def test_chuangyuan_vertical_limit_table():
    # Limits listed one test per row (ITEM | … | L-LIM | H-LIM | UNIT) above
    # the dies, matched to the die columns by test name, with the table's units.
    tpl, r = _read("35.創圓/EK58962-01.xls")
    assert tpl.get("upper_limit_row") is None and tpl.get("lower_limit_row") is None
    specs = {s.param_name: (s.lower_limit, s.upper_limit, s.unit) for s in r.cp_specs}
    assert specs["IR1"] == (0.0, 180.0, "uA")
    assert specs["VB1"] == (51.0, 64.0, "V")
    assert specs["VF1"] == (250.0, 340.0, "mV")
    assert specs["DV"] == (0.0, 2.0, "V")


MOSPEC = os.path.join(os.path.dirname(__file__), "..", "..", "data", "CP Data", "資料彙整",
                      "1.供應商格式", "05.茂矽", "NP92384.raw.xls")


@pytest.mark.skipif(not os.path.exists(MOSPEC), reason="sample missing")
def test_mospec_judged_on_control_limits():
    """茂矽 (岡山's answer, 2026-12): no bin; a die is good inside Control_High /
    Control_Low. The 3 dies the tester stopped on (no reading) fail."""
    from app.services.parser.grid import open_grid
    from app.services.parser.layout_detect import detect_layout
    from app.services.parser.dynamic_parser import DynamicParser
    det = detect_layout(open_grid(MOSPEC))
    f = {k: getattr(v, "value", v) for k, v in det.fields.items()}
    assert (f["pass_rule"], f["upper_limit_row"], f["lower_limit_row"]) == ("limits", 6, 7)
    assert det.missing == []
    keep = DynamicParser.__init__.__code__.co_varnames
    p = DynamicParser("MOSPEC", **{k: v for k, v in f.items() if k in keep and v is not None})
    r = p.parse(MOSPEC)
    assert len(r.wafers) == 25
    assert sum(w.gross_die for w in r.wafers) == 1250
    assert sum(w.bin1_count for w in r.wafers) == 1247
