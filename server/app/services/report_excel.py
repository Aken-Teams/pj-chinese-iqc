"""強茂's single-lot yield report: the three sheets 生管投料系統 reads.

Laid out as 良率報告範例.xlsx (the VBA's output), row for row:

  CP Yield         one row per wafer: CP Yield, Good Die, Edge Die, PAT_SYL,
                   PAT_SBL, PAT yield, each category's PAT failing share, each
                   test's PAT failing dies.
  CP ELEC Summary  per test, 7 columns: Average, STDEV, 5%_Tile, Q1_Tile,
                   Q2_Tile, Q3_Tile, 95%_Tile - over the good dies, in the
                   測規's units (VBA 需乘上數值).
  Yield Result     per finished product, per test: 內規 (IN_S) and QC (QC_S)
                   yield of each wafer. 70–95% yellow, below 70% orange.
"""
from __future__ import annotations

import io
import json
from collections import defaultdict

import numpy as np
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy.orm import Session

from app.models.lot import Lot
from app.models.product import ProductGroup
from app.models.review import ReviewGroupResult, ReviewResult, ReviewRule
from app.models.wafer import Wafer
from app.services import pat as pat_service

YELLOW = PatternFill("solid", fgColor="FFFF00")
ORANGE = PatternFill("solid", fgColor="FFC000")
BOLD = Font(bold=True)


def natural(name: str):
    """"3 Igss_20" before "11 Bvds0_250": the VBA lists tests by item number."""
    import re
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", str(name))]


def file_name(lot: Lot) -> str:
    return f"{lot.lot_id}批良率結果.xlsx"


def _label(lot: Lot, wafer_id: str) -> str:
    return f"{lot.lot_id}-{wafer_id}"


def _tone(cell, value):
    if value is None:
        return
    if value < 0.70:
        cell.fill = ORANGE
    elif value < 0.95:
        cell.fill = YELLOW


def _rule_scales(db: Session, product_id: int) -> dict[str, float]:
    """{measured test: multiplier} from the 型號's rules (VBA 需乘上數值)."""
    from app.services.review_engine import _aliases
    scales = {}
    for r in db.query(ReviewRule).filter(ReviewRule.product_id == product_id):
        if r.scale not in (None, 0, 1):
            scales[r.param_name] = float(r.scale)
    for spelling, name in _aliases(db, product_id).items():
        if name in scales:
            scales[spelling] = scales[name]
    return scales


def build(db: Session, lot: Lot) -> bytes:
    product = lot.product
    wafers = db.query(Wafer).filter(Wafer.lot_id == lot.id).order_by(Wafer.wafer_id).all()
    dies, bins = pat_service._readings(db, [lot.id])
    measured = sorted({p for w in dies.values() for d in w.values() for p in d})
    tests = pat_service._tests(db, product, set(measured)) if product is not None else measured
    tests = sorted(tests or measured, key=natural)
    pat_result = json.loads(lot.pat_result) if lot.pat_result else {}
    version = pat_service.latest(db, product.id) if product is not None else None
    limits = json.loads(version.limits) if version else {}
    by_wafer = {w["waferId"]: w for w in pat_result.get("wafers", [])}

    wb = Workbook()
    _cp_yield(wb.active, lot, product, wafers, dies, limits, by_wafer)
    _elec_summary(wb.create_sheet("CP ELEC Summary"), db, lot, product, wafers, dies, bins, tests)
    _yield_result(wb.create_sheet("Yield Result"), db, lot, product, wafers)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _cp_yield(ws, lot, product, wafers, dies, limits, by_wafer):
    ws.title = "CP Yield"
    cats = [c for c in pat_service.CATEGORIES if any(l["category"] == c for l in limits.values())]
    items = sorted(limits, key=natural)
    rank = {c: i + 2 for i, c in enumerate(pat_service.CATEGORIES)}
    head = [lot.lot_id, lot.lot_id, "CP Yield", "Good Die", "Edge Die", lot.lot_id,
            "PAT_SYL", "PAT_SBL", "Yield", *cats, *items]
    ws.cell(1, 9, 1)
    for i, c in enumerate(cats):
        ws.cell(1, 10 + i, rank[c])
    for i, t in enumerate(items):
        ws.cell(1, 10 + len(cats) + i, rank.get(limits[t]["category"]))
    for c, v in enumerate(head, start=1):
        ws.cell(2, c, v).font = BOLD
    for r, w in enumerate(wafers, start=3):
        total = product.total_die if product is not None and product.total_die else (w.gross_die or 0)
        edge = w.edge_die or 0
        base = total - edge
        pw = by_wafer.get(w.wafer_id, {})
        per_test = defaultdict(int)
        for vals in dies.get(w.id, {}).values():
            for t, lim in limits.items():
                v = vals.get(t)
                if v is not None and (v < lim["lower"] or v > lim["upper"]):
                    per_test[t] += 1
        label = _label(lot, w.wafer_id)
        row = [lot.file_name or label, label,
               (w.bin1_count or 0) / base if base > 0 else None, w.bin1_count, edge, label,
               pw.get("syl"), pw.get("sbl"), pw.get("yield"),
               *[pw.get("categories", {}).get(c) for c in cats],
               *[per_test.get(t, 0) for t in items]]
        for c, v in enumerate(row, start=1):
            cell = ws.cell(r, c, v)
            if c in (3, 9) or 10 <= c < 10 + len(cats):
                cell.number_format = "0.00%"
        _tone(ws.cell(r, 3), row[2])
    ws.column_dimensions["A"].width = ws.column_dimensions["B"].width = 20


def _elec_summary(ws, db, lot, product, wafers, dies, bins, tests):
    scales = _rule_scales(db, product.id) if product is not None else {}
    ws.cell(2, 1, lot.lot_id).font = BOLD
    stats = ("Average", "STDEV", "5%_Tile", "Q1_Tile", "Q2_Tile", "Q3_Tile", "95%_Tile")
    for i, t in enumerate(tests):
        col = 2 + 7 * i
        ws.cell(1, col, t).font = BOLD
        for j, s in enumerate(stats):
            ws.cell(2, col + j, s).font = BOLD
    for r, w in enumerate(wafers, start=3):
        ws.cell(r, 1, _label(lot, w.wafer_id))
        good = [vals for did, vals in dies.get(w.id, {}).items() if bins[w.id].get(did) == 1]
        for i, t in enumerate(tests):
            k = scales.get(t, 1.0)
            vals = np.asarray([v[t] * k for v in good if t in v], dtype=float)
            if not len(vals):
                continue
            p5, q1, q2, q3, p95 = np.percentile(vals, [5, 25, 50, 75, 95])
            sd = float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0
            for j, v in enumerate((float(vals.mean()), sd, p5, q1, q2, q3, p95)):
                ws.cell(r, 2 + 7 * i + j, float(v))
    ws.column_dimensions["A"].width = 20


def _yield_result(ws, db, lot, product, wafers):
    ws.cell(1, 1, "Save Path : ")
    ws.cell(3, 1, "Run Card Notes : ")
    ws.cell(6, 1, "Special Notes : ")
    if lot.confirm_note:
        ws.cell(6, 2, lot.confirm_note)
    ws.cell(9, 1, "Lot & file Name: ")
    ws.cell(9, 2, lot.lot_id)
    for r, label in ((10, "Product Name"), (11, "Electrical Items"), (12, "Specification")):
        ws.cell(r, 1, label).font = BOLD

    # Products: the finished-product groups, else the 型號 itself.
    columns = []      # (product name, test, level, {wafer db id: yield})
    groups = (db.query(ProductGroup).filter(ProductGroup.product_id == product.id)
              .order_by(ProductGroup.sort_order, ProductGroup.name).all()) if product else []
    wafer_ids = [w.id for w in wafers]
    if groups:
        rows = db.query(ReviewGroupResult).filter(ReviewGroupResult.wafer_id.in_(wafer_ids or [0]),
                                                  ReviewGroupResult.param_name.isnot(None)).all()
        for g in groups:
            mine = defaultdict(dict)
            for x in rows:
                if x.group_id == g.id:
                    mine[x.param_name][x.wafer_id] = x
            for t in sorted(mine, key=natural):
                for level, key in (("IN_S", "q2_yield"), ("QC_S", "q3_yield")):
                    columns.append((g.name, t, level,
                                    {wid: getattr(x, key) for wid, x in mine[t].items()}))
    else:
        rows = db.query(ReviewResult).filter(ReviewResult.wafer_id.in_(wafer_ids or [0])).all()
        mine = defaultdict(dict)
        for x in rows:
            if x.q2_yield is not None or x.q3_yield is not None:
                mine[x.param_name][x.wafer_id] = x
        name = product.product_code if product else lot.lot_id
        for t in sorted(mine, key=natural):
            for level, key in (("IN_S", "q2_yield"), ("QC_S", "q3_yield")):
                columns.append((name, t, level, {wid: getattr(x, key) for wid, x in mine[t].items()}))

    last = None
    for c, (name, t, level, ys) in enumerate(columns, start=2):
        if name != last:
            ws.cell(10, c, name).font = BOLD
            last = name
        ws.cell(11, c, t)
        ws.cell(12, c, level)
    for r, w in enumerate(wafers, start=13):
        ws.cell(r, 1, _label(lot, w.wafer_id))
        for c, (_n, _t, _l, ys) in enumerate(columns, start=2):
            v = ys.get(w.id)
            v = float(v) if v is not None else None
            cell = ws.cell(r, c, v)
            cell.number_format = "0.00%"
            _tone(cell, v)
    ws.column_dimensions["A"].width = 20
