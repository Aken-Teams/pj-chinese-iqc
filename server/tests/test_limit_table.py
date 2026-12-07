# -*- coding: utf-8 -*-
"""Vertical limit tables: one test per row, matched to die columns by name."""

from app.services.parser.grid import Grid
from app.services.parser.dynamic_parser import DynamicParser
from app.services.parser.limit_table import find_table, read_limits


def _grid(rows):
    return Grid([list(r) for r in rows], ["-"], "-", None, None)


ROWS = [
    ["ITEM", "SET1", "L-LIM", "H-LIM", "UNIT"],
    ["*IR1", 50, 0, 180, "uA"],
    ["*VB1", 0.5, 51, 64, "V"],
    [None, None, None, None, None],
    ["BIN", "IR1", "VB1", None, None],
    [1, 12.5, 55.0, None, None],
    [3, 200.0, 49.0, None, None],
]


def test_table_found_and_read():
    g = _grid(ROWS)
    t = find_table(g, 5)
    assert (t["row"], t["item"], t["low"], t["high"], t["unit"]) == (1, 1, 3, 4, 5)
    assert read_limits(g, 5) == {"ir1": (0, 180, "uA"), "vb1": (51, 64, "V")}


def test_parser_uses_table_only_without_limit_rows(tmp_path):
    p = tmp_path / "t.csv"
    p.write_text("\n".join(",".join("" if v is None else str(v) for v in r) for r in ROWS),
                 encoding="utf-8")
    base = dict(header_row=5, data_start_row=6, electrical_start_col=2, bin_col=1,
                wafer_id_source="single", text_delimiter="comma")
    r = DynamicParser("X", lower_limit_row=None, upper_limit_row=None, **base).parse(str(p))
    assert [(s.param_name, s.lower_limit, s.upper_limit, s.unit) for s in r.cp_specs] == [
        ("IR1", 0.0, 180.0, "uA"), ("VB1", 51.0, 64.0, "V")]
    # A template that names limit rows keeps reading those rows.
    r2 = DynamicParser("X", lower_limit_row=7, upper_limit_row=6, **base).parse(str(p))
    assert r2.cp_specs[0].upper_limit == 12.5


def test_no_table_no_limits():
    g = _grid([["BIN", "IR1"], [1, 2.5], [1, 2.6]])
    assert find_table(g, 2) is None
    assert read_limits(g, 2) == {}
