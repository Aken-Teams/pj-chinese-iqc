"""The two vocabularies a 審核規則 sheet can use for its Q levels.

This system's exporter writes Q1 / Q2 / Q3 over L LIMIT / U LIMIT. 徐州's
電性管控表 (CP coding test-MBU3.pptx p4) heads the identical columns
CP / TMTT / 特規 over Min / Max, and asks for that naming to become the
standard.

Reading only the first spelling did not reject the file. The level scan found
nothing it recognised, fell back to "assume two levels", and read each
parameter's first four columns — so Q1 and Q2 came in correctly and the 特規
column was dropped on the floor without a word. Importing 徐州's own limits
table would have left every 特規 limit empty, and the 特規 compliance tile
reading N/A forever with nothing to explain why.
"""

import openpyxl
import pytest

from app.services.rules_import_parser import (
    _is_structural_label, _parse_sheet, _q_level, parse_review_rules_excel,
)

PARAMS = ["VTH", "BVDSS", "RDSON"]


def _sheet_rows(level_labels, limit_labels, n_levels):
    """Build the header block + one data row the way both templates lay it out:
    row1 titles, row2 parameter names, row3 levels, row4 limit labels,
    row5 data. Columns A-C are identifiers."""
    width = 3 + len(PARAMS) * n_levels * 2

    def blank():
        return [None] * width

    # The three identifier headers the exporter writes, so the sheet resolves
    # its columns the same way a real one does.
    r1 = blank()
    r1[0] = "產品型號"
    r1[1] = "JJW Product ID"
    r1[2] = "JJW 對外型號"
    r2, r3, r4 = blank(), blank(), blank()
    for i, p in enumerate(PARAMS):
        base = 3 + i * n_levels * 2
        r2[base] = p
        for j in range(n_levels):
            r3[base + j * 2] = level_labels[j]
            r4[base + j * 2] = limit_labels[0]
            r4[base + j * 2 + 1] = limit_labels[1]

    r5 = blank()
    r5[0] = "PJA3400_R1_005A1"
    r5[1] = "JMT3400LJ"
    # Distinct numbers so a misalignment cannot coincidentally pass.
    for i in range(len(PARAMS)):
        base = 3 + i * n_levels * 2
        for j in range(n_levels):
            r5[base + j * 2] = i * 10 + j            # lower
            r5[base + j * 2 + 1] = i * 10 + j + 0.5  # upper

    return [tuple(r) for r in (r1, r2, r3, r4, r5)]


# ---------------------------------------------------------------------------

def test_q_level_reads_both_vocabularies():
    assert _q_level("Q1") == _q_level("CP") == 1
    assert _q_level("Q2") == _q_level("TMTT") == 2
    assert _q_level("Q3") == _q_level("特规") == _q_level("特規") == 3
    assert _q_level("cp") == 1          # case-insensitive
    assert _q_level("  TMTT  ") == 2    # and whitespace-tolerant
    assert _q_level("VTH") is None
    assert _q_level(None) is None


def test_structural_labels_are_not_mistaken_for_parameters():
    for label in ("Q1", "CP", "TMTT", "特規", "L LIMIT", "U LIMIT", "Min", "Max", "下限"):
        assert _is_structural_label(label), label
    for name in ("VTH", "BVDSS", "RDSON", "IGSSF1", "OS"):
        assert not _is_structural_label(name), name


@pytest.mark.parametrize("levels,limits", [
    (["Q1", "Q2", "Q3"], ["L LIMIT", "U LIMIT"]),   # this system's exporter
    (["CP", "TMTT", "特规"], ["Min", "Max"]),        # 徐州's 電性管控表
    (["CP", "TMTT", "特規"], ["Min", "Max"]),        # the same, traditional
])
def test_both_vocabularies_parse_identically(levels, limits):
    rules = _parse_sheet(_sheet_rows(levels, limits, 3), "JJW")

    assert len(rules) == len(PARAMS)
    assert [r["param_name_excel"] for r in rules] == PARAMS
    for i, r in enumerate(rules):
        assert r["q1_lower"] == i * 10
        assert r["q2_lower"] == i * 10 + 1
        assert r["q3_lower"] == i * 10 + 2
        assert r["q3_upper"] == i * 10 + 2.5


def test_special_grade_limits_are_no_longer_silently_dropped():
    """The specific damage, and the reason this had to ship alongside the 特規
    compliance tile. Unrecognised level labels meant "assume two levels", which
    read Q1 and Q2 correctly off 徐州's sheet and discarded 特規 entirely — no
    error, no warning, just a column that never arrived.
    """
    rules = _parse_sheet(_sheet_rows(["CP", "TMTT", "特规"], ["Min", "Max"], 3), "JJW")
    by_name = {r["param_name_excel"]: r for r in rules}

    assert set(by_name) == set(PARAMS), "a parameter was lost or invented"
    for i, name in enumerate(PARAMS):
        r = by_name[name]
        # Q1/Q2 always survived — they are not the regression.
        assert r["q1_lower"] == i * 10
        assert r["q2_lower"] == i * 10 + 1
        # 特規 is. None here means the limits table imported with the one
        # column 徐州 actually asked for missing.
        assert r["q3_lower"] is not None, "特規 lower limit was dropped"
        assert r["q3_upper"] is not None, "特規 upper limit was dropped"
        assert r["q3_lower"] == i * 10 + 2


def test_a_two_level_sheet_still_works():
    """Not every sheet carries 特規; two levels must stay valid."""
    rules = _parse_sheet(_sheet_rows(["CP", "TMTT"], ["Min", "Max"], 2), "JJW")

    assert len(rules) == len(PARAMS)
    assert all(r["q3_lower"] is None and r["q3_upper"] is None for r in rules)


def test_a_mixed_sheet_reads_each_parameter_on_its_own_terms(tmp_path):
    """End to end through the workbook reader, not just the row parser."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "JJW"
    for r, row in enumerate(_sheet_rows(["CP", "TMTT", "特规"], ["Min", "Max"], 3), start=1):
        for c, v in enumerate(row, start=1):
            ws.cell(r, c, v)
    path = tmp_path / "電性管控表.xlsx"
    wb.save(path)

    out = parse_review_rules_excel(str(path))

    assert out["sheets_parsed"] == ["JJW"]
    assert [r["param_name_excel"] for r in out["rules"]] == PARAMS
    assert out["rules"][0]["product_code"] == "JMT3400LJ"
