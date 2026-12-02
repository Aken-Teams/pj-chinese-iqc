# -*- coding: utf-8 -*-
"""Reading several worksheets as one block.

广闳 (無錫, 2026-12) writes passing dies to DUT_DATA_PASS and failing dies to
DUT_DATA_FAIL, same header on both. A template reads one sheet, so every
failing die was lost and the yield over-stated. `merge_sheets` appends every
sheet whose header row matches; a summary sheet beside them is left alone.
"""
import importlib.util
import os

import openpyxl
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

import app.models  # noqa: F401
from app.database import Base
from app.routers.format_wizard import _draft_parser, _propose_merge, _template_from
from app.services.parser.dynamic_parser import DynamicParser
from app.services.parser.grid import matching_sheets, merge_matching_sheets, open_grid
from app.services.parser.layout_detect import LayoutDetection, Candidate

HEADER = ["SITE_NO", "DUT_NO", "DUT_PASS", "SW_BIN", "T_TIME", "X", "Y", "DATA_NUM", "VGS(TH)", "IGSSF"]
LAYOUT = dict(header_row=1, data_start_row=3, electrical_start_col=9, bin_col=4,
              x_coord_col=6, y_coord_col=7, wafer_id_source="single")


def _die(i, ok):
    return [1, i, ok, 1 if ok else 9, 600, i, 1, 10, 1.85, 1.2]


def _book(tmp_path, *, fail_rows=3, extra=None, blank_tail=0, fail_header=HEADER):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "DUT_DATA_PASS"
    ws.append(HEADER)
    ws.append([None] * len(HEADER))
    for i in range(1, 21):
        ws.append(_die(i, True))
    for _ in range(blank_tail):
        ws.append([None] * len(HEADER))
    fail = wb.create_sheet("DUT_DATA_FAIL")
    fail.append(fail_header)
    fail.append([None] * len(HEADER))
    for i in range(100, 100 + fail_rows):
        fail.append(_die(i, False))
    if extra:
        s = wb.create_sheet(extra)
        s.append(["Bin", "Count"])
        s.append([1, 20])
    path = tmp_path / "供应商：广闳 型号：iW8564MA.xlsx"
    wb.save(path)
    return str(path)


def _dies(path, merge):
    res = _draft_parser("GH", dict(LAYOUT, merge_sheets=merge)).parse(path)
    return [d for w in res.wafers for d in w.dies]


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def test_one_sheet_loses_the_failing_dies(tmp_path):
    """The reason for the feature: without it, yield reads 100%."""
    dies = _dies(_book(tmp_path), merge=False)
    assert (len(dies), sum(d.bin != 1 for d in dies)) == (20, 0)


def test_merged_reads_both_sheets(tmp_path):
    dies = _dies(_book(tmp_path), merge=True)
    assert len(dies) == 23
    assert sum(d.bin == 1 for d in dies) == 20
    assert sum(d.bin == 9 for d in dies) == 3


def test_a_summary_sheet_is_not_merged(tmp_path):
    path = _book(tmp_path, extra="Counter")
    assert matching_sheets(open_grid(path), path, 1) == ["DUT_DATA_FAIL"]
    assert len(_dies(path, merge=True)) == 23


def test_a_sheet_with_another_header_is_not_merged(tmp_path):
    path = _book(tmp_path, fail_header=HEADER[:-1] + ["IDSS"])
    assert len(_dies(path, merge=True)) == 20


def test_blank_rows_after_the_first_sheet_do_not_end_the_data(tmp_path):
    """The parser stops at a long run of blanks; the merged dies sit after it."""
    path = _book(tmp_path, blank_tail=40)
    assert len(_dies(path, merge=True)) == 23


def test_the_cached_sheet_is_left_untouched(tmp_path):
    path = _book(tmp_path)
    grid = open_grid(path)
    before = grid.n_rows
    merged = merge_matching_sheets(grid, path, 1, 3)
    assert merged is not grid
    assert open_grid(path).n_rows == before == grid.n_rows
    assert merged.n_rows == before + 3


def test_a_csv_has_nothing_to_merge(tmp_path):
    p = tmp_path / "a.csv"
    p.write_text(",".join(HEADER) + "\n" + "\n".join(",".join(map(str, _die(i, True))) for i in range(5)),
                 encoding="utf-8")
    grid = open_grid(str(p))
    assert merge_matching_sheets(grid, str(p), 1, 2) is grid


def test_a_saved_template_carries_the_setting():
    class Fmt:
        header_row, data_start_row, lower_limit_row, upper_limit_row = 1, 3, None, None
        electrical_start_col, wafer_id_col, bin_col = 9, None, 4
        x_coord_col, y_coord_col, product_id_col, lot_id_col, fixed_die_count = 6, 7, None, None, None
        merge_sheets = True
    assert DynamicParser.from_vendor_format("GH", Fmt()).MERGE_SHEETS is True
    Fmt.merge_sheets = None          # a row from before migration 032
    assert DynamicParser.from_vendor_format("GH", Fmt()).MERGE_SHEETS is False


# ---------------------------------------------------------------------------
# Detection proposes it
# ---------------------------------------------------------------------------

def _det(header_row=1):
    det = LayoutDetection()
    det.fields["header_row"] = Candidate(header_row, 0.9, "")
    return det


def test_detection_proposes_merging(tmp_path):
    path = _book(tmp_path, extra="Counter")
    grid = open_grid(path)
    det = _det()
    _propose_merge(det, grid, path)
    assert _template_from(det, grid, "x.xlsx")["merge_sheets"] is True
    assert any("DUT_DATA_FAIL" in w for w in det.warnings)


def test_detection_leaves_a_single_data_sheet_alone(tmp_path):
    path = _book(tmp_path, fail_header=["Summary"])
    grid = open_grid(path)
    det = _det()
    _propose_merge(det, grid, path)
    assert "merge_sheets" not in _template_from(det, grid, "x.xlsx")
    assert det.warnings == []


# ---------------------------------------------------------------------------
# Migration 032
# ---------------------------------------------------------------------------

def _upgrade(engine):
    path = os.path.join(os.path.dirname(__file__), "..", "alembic", "versions",
                        "032_vendor_format_merge_sheets.py")
    spec = importlib.util.spec_from_file_location("m032", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            mod.upgrade()


def test_migration_adds_the_column_off_for_existing_templates():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    with e.begin() as c:
        c.execute(text("ALTER TABLE vendor_formats DROP COLUMN merge_sheets"))
        c.execute(text("INSERT INTO vendors (id, code, name) VALUES (1, 'GH', '广闳')"))
        c.execute(text("INSERT INTO vendor_formats (id, vendor_id, format_name, header_row, "
                       "data_start_row, lower_limit_row, upper_limit_row, electrical_start_col, bin_col) "
                       "VALUES (1, 1, 'old', 1, 3, 1, 1, 9, 4)"))
    _upgrade(e)
    assert "merge_sheets" in {c["name"] for c in inspect(e).get_columns("vendor_formats")}
    with e.connect() as c:
        assert c.execute(text("SELECT merge_sheets FROM vendor_formats")).scalar() in (0, False)


def test_migration_is_a_no_op_when_create_all_got_there_first():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    _upgrade(e)
    assert "merge_sheets" in {c["name"] for c in inspect(e).get_columns("vendor_formats")}
