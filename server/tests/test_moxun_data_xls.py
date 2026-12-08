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
