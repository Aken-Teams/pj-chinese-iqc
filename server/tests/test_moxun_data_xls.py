# -*- coding: utf-8 -*-
"""莫迅's -Data.xls read by 新順微's template (same tester, two more bias rows).

The template's fixed rows read Bias2/Bias3 as limits and the "Max" statistics
row as a die; and a negative-bias test's "UpLimit -80nA" over readings of
-5nA failed every good die. See _follow_row_labels and _magnitude_limits.
"""
import os

import pytest

from app.services.parser.base import ParsedCpSpec, ParsedDie, ParsedWafer
from app.services.parser.dynamic_parser import DynamicParser, _magnitude_limits

FILE = os.path.join(os.path.dirname(__file__), "..", "..", "data", "CP Data", "資料彙整",
                    "1.供應商格式", "08.莫迅", "L00698-001-Data.xls")


def _xsw_template():
    # 新順微's template as configured from its own sample (one bias row fewer).
    return DynamicParser("XSW", header_row=13, data_start_row=23, lower_limit_row=15,
                         upper_limit_row=16, electrical_start_col=6, bin_col=2,
                         x_coord_col=3, y_coord_col=4, product_id_cell="3,2",
                         lot_id_cell="3,7", wafer_id_source="label", wafer_id_label="Wafer ID",
                         unit_row=17, sheet_selector="Data")


@pytest.mark.skipif(not os.path.exists(FILE), reason="sample missing")
def test_rows_follow_their_labels():
    r = _xsw_template().parse(FILE)
    w = r.wafers[0]
    assert (w.gross_die, w.bin1_count) == (2280, 2279)        # "Max" row is not a die
    spec = {s.param_name: s for s in r.cp_specs}
    assert (spec["8 Vth_250"].lower_limit, spec["8 Vth_250"].upper_limit) == (1.03, 2.43)
    assert spec["16 Rds_4.5"].lower_limit is None             # not the "4.5" bias
    assert spec["8 Vth_250"].unit == "V"
    assert spec["4 Igss_-20"].lower_limit == pytest.approx(-8e-08)   # a size, not "<= -80nA"
    assert spec["4 Igss_-20"].upper_limit is None


def _wafer(vals, name="X"):
    return [ParsedWafer("1", len(vals), len(vals), dies=
                        [ParsedDie(None, 1, None, None, {name: v}) for v in vals])]


def test_negative_upper_read_as_a_size_only_when_the_dies_say_so():
    s = ParsedCpSpec("X", None, -8e-08, "A")
    _magnitude_limits([s], _wafer([-5e-9, -1e-9, 0.0, -2e-9, -3e-9, -4e-9]))
    assert (s.lower_limit, s.upper_limit) == (-8e-08, None)


def test_a_literal_negative_upper_stays():
    # P-channel Vth "<= -0.5 V": the good dies pass it as written.
    s = ParsedCpSpec("VTH", None, -0.5, "V")
    _magnitude_limits([s], _wafer([-1.0, -0.9, -1.1, -0.95, -1.05, -0.8], "VTH"))
    assert (s.lower_limit, s.upper_limit) == (None, -0.5)


def test_wafer_number_after_the_lot_in_the_file_name():
    from app.services.parser.dynamic_parser import _wafer_after_lot
    assert _wafer_after_lot("Z2V4DB-25A1578-23.260610", "Z2V4DB-25A1578") == "23"
    assert _wafer_after_lot("Z2V4DB-2652178-02", "Z2V4DB-2652178") == "02"
    assert _wafer_after_lot("A26078202", "A26078202") is None          # name is the lot
    assert _wafer_after_lot("A26078202-05", "A26078202") == "05"
    assert _wafer_after_lot("XYZ-1234", "Z2V4DB") is None
    assert _wafer_after_lot("LOT1-2026120801", "LOT1") is None           # a stamp, not a wafer


JXW_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data", "CP Data", "CP格式問題回覆",
                       "CP格式問題回覆", "晶新微")


@pytest.mark.parametrize("name,good,total", [
    ("Z2V4DB-25A1578-23.260610.xls", 810, 824),     # 岡山 confirmed 810 / 824 = 98.30%
    ("Z6V2DB-2681998-25 的複本.xls", 815, 822),      # 9 F Over, 8 tiny VF, 70 VF ≈ 4 V
])
def test_jxw_invalid_dies_left_out(name, good, total):
    """晶新微 (岡山, 2026-12-08): a failed position with no die on it - VF
    "F Over", |VF| < 0.01, or VF flagged F above twice its limit - is not
    counted; yield = good / (good + real fails). Only for 晶新微."""
    path = os.path.join(JXW_DIR, name)
    if not os.path.exists(path):
        pytest.skip("sample missing")
    kw = dict(header_row=27, data_start_row=28, lower_limit_row=21, upper_limit_row=22,
              electrical_start_col=3, bin_col=2, pass_rule="prefix", pass_col=1, pass_value="P",
              lot_id_cell="8,3", wafer_id_source="single")
    p = DynamicParser("JXW", **kw)
    p.site = "PANJIT"
    w = p.parse(path).wafers[0]
    xz = DynamicParser("JXW", **kw)
    xz.site = "PJXZ"
    assert xz.parse(path).wafers[0].gross_die > total     # 徐州 unchanged
    assert (w.bin1_count, w.gross_die) == (good, total)
    other = DynamicParser("XSW", **kw).parse(path).wafers[0]
    assert other.gross_die > total                  # the rule is 晶新微's alone


def test_jxw_first_band_column_dropped_as_a_copy():
    """The VZ grading ladder's first band agreed with VZ on every die but one
    failed die ("F 0.100 V" vs "f 0.000p"); kept, its band edges were judged as
    CP limits and the lot read 0%."""
    path = os.path.join(JXW_DIR, "Z6V2DB-2681998-25 的複本.xls")
    if not os.path.exists(path):
        pytest.skip("sample missing")
    kw = dict(header_row=27, data_start_row=28, lower_limit_row=21, upper_limit_row=22,
              electrical_start_col=3, bin_col=2, pass_rule="prefix", pass_col=1, pass_value="P",
              lot_id_cell="8,3", wafer_id_source="single")
    names = DynamicParser("JXW", **kw).parse(path).param_names
    assert "3 VZ" in names and not any(n.startswith(("4 ", "5 ", "6 ", "7 ")) for n in names)
