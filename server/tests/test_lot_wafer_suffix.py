# -*- coding: utf-8 -*-
"""A lot number never carries its own wafer's suffix (2026-12-07).

無錫's 世界先进 template read lot "H2XR47.1-01" from the LOT ID cell with no
trimming rule, so the 25 files of one lot became 25 one-wafer lots. Users do
not read the template's 批號正則式 field, so the parser drops the suffix by
itself when a one-wafer file's lot ends in that wafer's own number.
"""

import os

import pytest

from app.services.parser.dynamic_parser import DynamicParser

HERE = os.path.dirname(__file__)
VIS_01 = os.path.join(HERE, "..", "..", "test_uploads", "H2XR46.1-01.csv")
VIS_02 = os.path.join(HERE, "..", "..", "test_uploads", "H2XR46.1-02.csv")

# 無錫's VIS Standard as it was: lot from cell 4,2, one file = one wafer.
VIS = dict(header_row=19, lower_limit_row=23, upper_limit_row=22,
           data_start_row=30, electrical_start_col=6, bin_col=3,
           x_coord_col=4, y_coord_col=5, product_id_cell="2,2",
           lot_id_cell="4,2", wafer_id_source="single", text_delimiter="comma")


def _parser(**over):
    return DynamicParser("VIS", **{**VIS, **over})


needs_samples = pytest.mark.skipif(not os.path.exists(VIS_01), reason="sample missing")


@needs_samples
def test_one_wafer_files_of_one_lot_read_the_same_lot():
    a = _parser().parse(VIS_01)
    b = _parser().parse(VIS_02)
    assert a.lot_id == b.lot_id == "H2XR46.1"
    # The wafers keep their full ids, so they do not overwrite each other.
    assert [w.wafer_id for w in a.wafers] == ["H2XR46.1-01"]
    assert [w.wafer_id for w in b.wafers] == ["H2XR46.1-02"]


@needs_samples
def test_preview_agrees_with_parse():
    assert _parser().preview(VIS_01)["lotId"] == "H2XR46.1"


@needs_samples
def test_a_configured_lot_pattern_is_left_alone():
    # Someone chose a pattern about the digits on purpose (keep the suffix).
    p = _parser(lot_id_pattern=r"^(.*-\d+)$")
    assert p.parse(VIS_01).lot_id == "H2XR46.1-01"


@needs_samples
def test_a_pattern_that_only_extracts_still_gets_the_suffix_dropped():
    # 大中's "Lot_ID:FA67-3634-01" is lifted out with a colon pattern; that
    # says nothing about the wafer suffix.
    p = _parser(lot_id_pattern=r"^(.*)$")
    assert p.parse(VIS_01).lot_id == "H2XR46.1"


def _bare():
    return DynamicParser("X", header_row=1, data_start_row=2,
                         electrical_start_col=3, bin_col=2)


def test_numeric_wafer_matching_the_suffix_is_trimmed():
    # 绿星: wafer pattern -(\d+)$ gives "01", lot cell "CGMAB1-01".
    assert _bare()._lot_without_own_wafer("CGMAB1-01", ["01"]) == "CGMAB1"
    assert _bare()._lot_without_own_wafer("CGMAB1-1", ["01"]) == "CGMAB1"


def test_suffix_that_is_not_this_wafer_stays():
    # A lot genuinely named "ABC-02" holding wafer 07.
    assert _bare()._lot_without_own_wafer("ABC-02", ["07"]) == "ABC-02"


def test_several_wafers_in_the_file_leave_the_lot_alone():
    assert _bare()._lot_without_own_wafer("ABC-01", ["ABC-01", "ABC-02"]) == "ABC-01"


def test_lot_without_a_suffix_is_unchanged():
    assert _bare()._lot_without_own_wafer("H2XR46.1", ["H2XR46.1"]) == "H2XR46.1"
    assert _bare()._lot_without_own_wafer(None, ["01"]) is None
