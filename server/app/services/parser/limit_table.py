"""Spec limits written as a vertical table, one test per row.

Most testers put limits in two rows across the parameter columns (Max / Min,
UpLimit / LowLimit). 創圓 lists them as a table above the dies instead:

    ITEM  | FORCE1 | FORCE2 | SET1 | SET2 | L-LIM | H-LIM | UNIT
    *IR1  | VR(V)  |        | 50   | 0    | 0     | 180   | uA
    *VB1  | IB(mA) | CLAMP  | 0.5  | 0    | 51    | 64    | V
    ...
    BIN   | open   | shot   | IR1  | IR2  | VB1   | VF1   | ...   <- die header

Each table row is matched to a die column by its test name. Read only when a
template names no limit rows, so no existing vendor changes.
"""
from __future__ import annotations

import re
from typing import Optional

from .grid import Grid
from .measure import parse_measure

_LOW = {"llim", "lolim", "lowlim", "lowlimit", "lowerlimit", "lsl", "minlimit", "limitl",
        "lolimit", "低限", "下限"}
_HIGH = {"hlim", "hilim", "highlim", "highlimit", "upperlimit", "usl", "maxlimit", "limith",
         "hilimit", "高限", "上限"}
_ITEM = {"item", "itemname", "parameter", "parametername", "test", "testname", "name", "測項", "测项"}
_UNIT = {"unit", "units", "單位", "单位"}


def _norm(v) -> str:
    return re.sub(r"[\s:：#\-_.,()（）*]+", "", str(v)).lower() if v is not None else ""


def find_table(grid: Grid, before_row: int, max_col: int = 40) -> Optional[dict]:
    """Locate the table's header row and its columns, above `before_row`."""
    for r in range(1, max(1, before_row)):
        cols = {"row": r, "item": None, "low": None, "high": None, "unit": None}
        for c in range(1, max_col + 1):
            n = _norm(grid.cell(r, c))
            if not n:
                continue
            if n in _LOW and cols["low"] is None:
                cols["low"] = c
            elif n in _HIGH and cols["high"] is None:
                cols["high"] = c
            elif n in _ITEM and cols["item"] is None:
                cols["item"] = c
            elif n in _UNIT and cols["unit"] is None:
                cols["unit"] = c
        if cols["low"] and cols["high"]:
            cols["item"] = cols["item"] or 1
            return cols
    return None


def read_limits(grid: Grid, before_row: int) -> dict[str, tuple]:
    """{normalised test name: (lower, upper, unit)} from the vertical table.

    Empty when there is no such table, or fewer than two rows carry a limit.
    """
    t = find_table(grid, before_row)
    if not t:
        return {}
    out: dict[str, tuple] = {}
    for r in range(t["row"] + 1, before_row):
        name = grid.cell(r, t["item"])
        if name is None or not str(name).strip():
            if out:
                break
            continue
        lo = parse_measure(grid.cell(r, t["low"])).value
        hi = parse_measure(grid.cell(r, t["high"])).value
        if lo is None and hi is None:
            continue
        unit = grid.cell(r, t["unit"]) if t["unit"] else None
        out[_norm(name)] = (lo, hi, str(unit).strip() if unit not in (None, "") else None)
    return out if len(out) >= 2 else {}


def limits_for(table: dict[str, tuple], param_name: str) -> Optional[tuple]:
    return table.get(_norm(param_name))
