"""Read the review limits out of 岡山's VBA workbooks (the TotalList sheet).

Every 良率統計 / CP Data Analysis workbook carries its configuration on a sheet
called TotalList. Two layouts are in use, and one reader handles both by
anchoring on the "電性項目" cell rather than on fixed rows:

  單一成品 (良率統計_MBU1, ~1,400 files)
      A2  晶片料號 : | WAF910556
      A5  成品型號 : | PDZ5.1B-AU_R1_000A1
      A14 電性項目 : | RXDATA4--ZZT | RXDATA5--ZZK | …      <- items
      A15 欄位 :     | 7           | 8           | …      <- CP-file column
      A16 需乘上數值 : | 1         | 1           | …      <- multiplier
      A17 PJ 點測站PAT規格上限 : | …
      A19 PJ 內規上限 : | …        A21 PJ QC上限 : | …

  一晶片多成品 (CP Data Analysis, 莫迅)
      A2  Wafer Type : | WAF004595
      A22 成品型號 : | B22 電性項目 : | C22 3 Igss_8 | …
      B23 欄位 : | …          B24 需乘上數值 : | …
      A27 PJA3432-AU…/PJA3432… | B27 內規上限 | …        <- one group per name

Limits are classified by their label: 內規 / PROBING -> 內規 (q2), QC -> QC
(q3). 點測站 PAT, 客規, FD and placeholder rows are not review limits here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.services.wafer_part import canonical, find_all

_LOW = ("下限",)
_HIGH = ("上限",)


@dataclass
class VbaItem:
    name: str
    column: int | None
    scale: float | None


@dataclass
class VbaGroup:
    name: str
    # item index -> (lower, upper)
    q2: dict[int, tuple] = field(default_factory=dict)
    q3: dict[int, tuple] = field(default_factory=dict)

    @property
    def pj_types(self) -> list[str]:
        return [p.strip() for p in re.split(r"[/、,，]", self.name) if p.strip()]


@dataclass
class VbaSpec:
    file_name: str
    wafer_part_no: str | None = None
    product_label: str | None = None
    acceptance_yield: float | None = None
    # CP 總Die數 and Edge Die Bin_1..6: CP Yield = good / (total - edge dies).
    total_die: int | None = None
    edge_bins: list[int] = field(default_factory=list)
    items: list[VbaItem] = field(default_factory=list)
    groups: list[VbaGroup] = field(default_factory=list)
    multi_group: bool = False
    problems: list[str] = field(default_factory=list)


def _text(v) -> str:
    return "" if v is None else str(v).strip()


def _num(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip())
    except ValueError:
        return None


def _level(label: str) -> tuple[str | None, str | None]:
    """(q2 | q3 | None, lower | upper | None) for a limit row's label."""
    t = label.upper()
    side = "lower" if any(k in label for k in _LOW) else "upper" if any(k in label for k in _HIGH) else None
    if side is None:
        return None, None
    if "QC" in t:
        return "q3", side
    if "內規" in label or "内规" in label or "PROBING" in t:
        return "q2", side
    return None, side


def read_totallist(path: str, file_name: str | None = None) -> VbaSpec:
    import os
    import openpyxl
    name = file_name or os.path.basename(path)
    spec = VbaSpec(file_name=name)
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if "TotalList" not in wb.sheetnames:
            spec.problems.append("沒有 TotalList 工作表（舊版「總表」格式不支援）")
            return spec
        rows = [list(r) for r in wb["TotalList"].iter_rows(max_row=90, max_col=60, values_only=True)]
    finally:
        wb.close()

    def cell(r, c):
        return rows[r - 1][c - 1] if 1 <= r <= len(rows) and 1 <= c <= len(rows[r - 1]) else None

    # Chip and finished part.
    for r in range(1, 8):
        label = _text(cell(r, 1))
        if "晶片料號" in label or "Wafer Type" in label or "WaferType" in label.replace(" ", ""):
            spec.wafer_part_no = canonical(_text(cell(r, 2))) or None
        elif "成品型號" in label and _text(cell(r, 2)):
            spec.product_label = _text(cell(r, 2))
    for r in range(1, 4):
        for c in range(4, 9):
            if "允收良率" in _text(cell(r, c)):
                spec.acceptance_yield = _num(cell(r, c + 1))
    # Die settings, found by label: the two layouts put them in different rows.
    for r in range(1, 16):
        for c in range(1, 10):
            label = _text(cell(r, c)).replace(" ", "")
            if "總Die數" in label or "总Die数" in label:
                n = _num(cell(r, c + 1))
                spec.total_die = int(n) if n and n > 0 else None
            elif label.startswith("EdgeDieBin"):
                n = _num(cell(r, c + 1))
                if n is not None and int(n) != 1 and int(n) not in spec.edge_bins:
                    spec.edge_bins.append(int(n))
    if not spec.wafer_part_no:
        found = find_all(name)
        spec.wafer_part_no = found[0] if found else None

    # The items row.
    anchor = None
    for r in range(1, 50):
        for c in range(1, 4):
            if "電性項目" in _text(cell(r, c)):
                anchor = (r, c)
                break
        if anchor:
            break
    if not anchor:
        spec.problems.append("找不到「電性項目」列")
        return spec
    ar, ac = anchor
    spec.multi_group = ac >= 2
    cols, scales, last = {}, {}, ar
    for r in range(ar + 1, ar + 4):
        label = _text(cell(r, ac))
        if "欄位" in label or "欄數" in label:
            cols = {j: _num(cell(r, ac + 1 + j)) for j in range(0, 60 - ac)}
            last = r
        elif "乘" in label:
            scales = {j: _num(cell(r, ac + 1 + j)) for j in range(0, 60 - ac)}
            last = r
    for j in range(0, 60 - ac):
        item = _text(cell(ar, ac + 1 + j))
        if not item:
            break
        col = cols.get(j)
        spec.items.append(VbaItem(name=item, column=int(col) if col else None,
                                  scale=scales.get(j)))
    if not spec.items:
        spec.problems.append("「電性項目」列沒有測項（空白範本）")
        return spec

    # Limit rows.
    groups: dict[str, VbaGroup] = {}
    for r in range(last + 1, last + 70):
        label = _text(cell(r, ac))
        if not label:
            continue
        level, side = _level(label)
        if level is None:
            continue
        values = {j: _num(cell(r, ac + 1 + j)) for j in range(len(spec.items))}
        if all(v is None for v in values.values()):
            continue
        gname = _text(cell(r, ac - 1)) if spec.multi_group else (spec.product_label or "")
        if spec.multi_group and not gname:
            continue
        g = groups.setdefault(gname, VbaGroup(name=gname))
        target = g.q2 if level == "q2" else g.q3
        for j, v in values.items():
            if v is None:
                continue
            lo, hi = target.get(j, (None, None))
            target[j] = (v, hi) if side == "lower" else (lo, v)
    spec.groups = list(groups.values())
    if not spec.groups:
        spec.problems.append("沒有填內規或 QC 規格")
    return spec


_PJ_IN_NAME = re.compile(r"([A-Za-z0-9][A-Za-z0-9.\-]*?)_R\d", re.I)


def pj_types_from_name(file_name: str, product_label: str | None = None) -> list[str]:
    """The finished products (PJ Types) a single-product workbook is for, read
    from its FILE NAME: "BAS40CW_R1_00001_NEW程式.xlsm" -> BAS40CW.

    The file name, not the 成品型號 cell: 岡山 copy a workbook for the next
    finished product and the cell is not always updated - SB34AFC's file says
    SS3040HE inside. A name can carry two ("SS1060XFL_R1_00001_ SS2060FL_R1_
    000A1_NEW程式") and a note in front ("內規-", "委外_"), which is dropped.
    """
    import os
    stem = os.path.splitext(os.path.basename(file_name or ""))[0]
    stem = re.sub(r"^\s*(內規|内规|委外)\s*[-_]?\s*", "", stem)
    found: list[str] = []
    for m in _PJ_IN_NAME.finditer(stem):
        pj = re.sub(r"^(內規|内规|委外)[-_]?", "", m.group(1)).strip("-_ ")
        if pj and pj.upper() not in {f.upper() for f in found}:
            found.append(pj)
    if found:
        return found
    label = re.split(r"_R\d", product_label or "")[0].strip()
    if label:
        return [label]
    head = re.split(r"[_\s]", stem)[0].strip()
    return [head] if head else []
