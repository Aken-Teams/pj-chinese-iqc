"""Read 強茂's ERP 用料表 (report PJBMR011) and link chips to products.

The report has a title block in row 1 and its header in row 2; ~64,000 lines
covering every material. Only chip lines are kept - those whose 元件 part
number is a WAF number - once per (chip, finished part).

The link to the system's products: a product is keyed by the supplier's chip
model as the CP file states it (MMP9435M). The report's "Wafer Type" column
carries that model with a packing suffix (MMP9435M-K), and the 元件料號 column
the WAF number. So Wafer Type, less its suffix, finds the product, and the WAF
number is written onto it.
"""
from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass, field

from app.services.wafer_part import canonical

# Header text -> field. Matched after removing spaces and brackets.
_COLUMNS = {
    "成品料號": "product_part_no",
    "pjtype": "pj_type",
    "pjpackage": "pj_package",
    "pjfunction": "pj_function",
    "文件編號": "doc_no",
    "元件罐頭晶片料號": "wafer_part_no",
    "元件晶片供應商": "wafer_vendor",
    "wafertype": "wafer_type",
}


def _key(v) -> str:
    return re.sub(r"[\s()（）/／_]+", "", str(v or "")).lower()


@dataclass
class BomRead:
    rows: list[dict] = field(default_factory=list)
    lines_read: int = 0
    header_row: int | None = None
    missing: list[str] = field(default_factory=list)


def read_bom(path: str) -> BomRead:
    """Chip lines of the report, de-duplicated."""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    out = BomRead()
    cols: dict[str, int] = {}
    seen: "OrderedDict[tuple, dict]" = OrderedDict()
    for r, row in enumerate(ws.iter_rows(values_only=True), 1):
        if out.header_row is None:
            keys = [_key(v) for v in row]
            found = {_COLUMNS[k]: i for i, k in enumerate(keys) if k in _COLUMNS}
            if "product_part_no" in found and "wafer_part_no" in found:
                # The first matching header wins (the report repeats 元件料號
                # further right for the lower BOM levels).
                for i, k in enumerate(keys):
                    f = _COLUMNS.get(k)
                    if f and f not in cols:
                        cols[f] = i
                out.header_row = r
                out.missing = [f for f in _COLUMNS.values() if f not in cols]
            if r > 20 and out.header_row is None:
                break
            continue
        out.lines_read += 1
        def get(f):
            i = cols.get(f)
            v = row[i] if i is not None and i < len(row) else None
            return str(v).strip() if v not in (None, "") else None
        wafer = get("wafer_part_no")
        part = get("product_part_no")
        if not wafer or not part or not wafer.upper().startswith("WAF"):
            continue
        rec = {f: get(f) for f in cols}
        rec["wafer_part_no"] = canonical(wafer)
        seen.setdefault((rec["wafer_part_no"], part), rec)
    wb.close()
    out.rows = list(seen.values())
    return out


_PACK_SUFFIX = re.compile(r"-K$", re.I)


def chip_model(wafer_type: str | None) -> str | None:
    """MMP9435M-K -> MMP9435M: the report's Wafer Type less its packing suffix."""
    if not wafer_type:
        return None
    return _PACK_SUFFIX.sub("", str(wafer_type).strip()) or None
