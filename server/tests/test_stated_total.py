# -*- coding: utf-8 -*-
"""杰利 lists only its good dies; the header's TOTAL counts the fails too.

岡山 (2026-12-09): yield is GO / TOTAL - 4296 / 4310 = 99.68%, as the file
states - not 100% from the dies written out. The stated total is taken only
when every listed die is good and the total is a little above them.
"""
import os

import pytest

from app.services.parser.dynamic_parser import DynamicParser

JL = os.path.join(os.path.dirname(__file__), "..", "..", "data", "CP Data", "資料彙整",
                  "1.供應商格式", "07.杰利", "E265090005.xls")


def _csv(tmp_path, total, bins):
    """One sheet per wafer, as 杰利 ships it."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "E1-01#"
    rows = [["Mode:", 8, None, "TOTAL"], [None, None, None, total], ["NO.", "BIN", "VR1", "IR1"]]
    rows += [[i, b, 340, 0.02] for i, b in enumerate(bins, 1)]
    for r in rows:
        ws.append(r)
    # A second wafer, all good and as many as its TOTAL: two sheets, as shipped.
    ws2 = wb.create_sheet("E1-02#")
    for r in [["Mode:", 8, None, "TOTAL"], [None, None, None, 50], ["NO.", "BIN", "VR1", "IR1"]] +             [[i, 1, 340, 0.02] for i in range(1, 51)]:
        ws2.append(r)
    p = tmp_path / "E1.xlsx"
    wb.save(p)
    return DynamicParser("JL", header_row=3, data_start_row=4, electrical_start_col=3, bin_col=2,
                         wafer_id_source="sheet"), str(p)


def test_only_good_dies_listed_takes_the_stated_total(tmp_path):
    parser, path = _csv(tmp_path, 105, [1] * 100)
    w = next(x for x in parser.parse(path).wafers if x.wafer_id == "E1-01#")
    assert (w.bin1_count, w.gross_die) == (100, 105)


def test_a_file_with_its_own_fails_keeps_its_count(tmp_path):
    parser, path = _csv(tmp_path, 105, [1] * 95 + [2] * 5)
    w = next(x for x in parser.parse(path).wafers if x.wafer_id == "E1-01#")
    assert w.gross_die == 100


def test_the_real_jieli_file_matches_its_header():
    if not os.path.exists(JL):
        pytest.skip("sample missing")
    parser = DynamicParser("JL", header_row=26, data_start_row=27, electrical_start_col=4, bin_col=2,
                           wafer_id_source="sheet")
    got = {w.wafer_id: round(100 * w.bin1_count / w.gross_die, 2) for w in parser.parse(JL).wafers}
    assert got["64709223-01-11#"] == 99.68 and got["64709223-01-15#"] == 99.26
