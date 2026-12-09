"""Fill what detection left empty, so nobody has to write a regex.

Users upload a sample and expect a finished template. Detection settles the
table; the lot and the 型號 are where it most often stops - they live in a
header cell, inside a test-program path, or only in the file name, and turning
that into a pattern is the step nobody does. This fills them, each candidate
proven by actually reading the sample before it is offered:

  型號  1. a name in the file that the site's ERP knows (強茂: 新順微's
           file name starts with S1XK101E, ERP lists S1XK101E-K)
        2. the on-premise model, given the header block and the file name
        3. nothing found: 「上傳時選擇」, said in so many words
  批號  1. the on-premise model
        2. the file name less its wafer suffix

Whatever is filled carries source "ai" and a sentence saying where it came
from; what still cannot be filled stays a gap the wizard shows in red.
"""
from __future__ import annotations

import os
import re
from typing import Any, Optional

from app.services.parser.layout_detect import Candidate, LayoutDetection

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-_]{2,39}$")
_PRODUCT_KEYS = ("product_id_cell", "product_id_col", "product_id_label", "product_id_filename_pattern")
_LOT_KEYS = ("lot_id_cell", "lot_id_col", "lot_id_label", "lot_id_filename_pattern")


def _has(det: LayoutDetection, keys) -> bool:
    return any(det.value(k) not in (None, "") for k in keys)


def _erp_bases(db, site: Optional[str]) -> set[str]:
    """The site's ERP wafer types without their packaging suffix: S1XK101E-K
    and BZX84C2V4(Sn)-K are S1XK101E and BZX84C2V4."""
    if db is None or not site:
        return set()
    try:
        from app.models.erp_bom import ErpBomItem
        rows = db.query(ErpBomItem.wafer_type).filter(ErpBomItem.domain == site).distinct().all()
    except Exception:  # noqa: BLE001 - no ERP is simply no ERP evidence
        return set()
    out = set()
    for (wt,) in rows:
        if not wt:
            continue
        base = re.sub(r"(\(.*?\))?(-K)?$", "", str(wt).strip(), flags=re.I).upper()
        if len(base) >= 4:
            out.add(base)
    return out


def _known(token: str, bases: set[str]) -> bool:
    t = token.upper()
    return t in bases or (len(t) >= 6 and any(b.startswith(t) for b in bases))


def _reads(draft: dict, path: str, vendor_code: str) -> dict:
    from app.routers.format_wizard import _draft_parser
    try:
        return _draft_parser(vendor_code, draft).preview(path)
    except Exception:  # noqa: BLE001
        return {}


def _product_candidates(grid, file_name: str, header_rows: int):
    """(patch, token) pairs: whole cells, bracketed parts of cells, and the
    leading token / bracketed part of the file name."""
    stem = os.path.splitext(os.path.basename(file_name))[0]
    m = re.match(r"^([A-Za-z0-9]+)[-_]", stem)
    if m:
        yield {"product_id_filename_pattern": r"^([A-Za-z0-9]+)[-_]"}, m.group(1)
    for b in re.findall(r"\(([A-Za-z0-9\-]+)\)", stem):
        yield {"product_id_filename_pattern": r"\(([A-Za-z0-9\-]+)\)"}, b
    for r in range(1, header_rows + 1):
        for c in range(1, min(grid.n_cols or 0, 30) + 1):
            v = grid.cell(r, c)
            if not isinstance(v, str) or not v.strip():
                continue
            text = v.strip()
            if _ID.match(text):
                yield {"product_id_cell": "%d,%d" % (r, c)}, text
            for b in re.findall(r"\(([A-Za-z0-9\-]+)\)", text):
                yield {"product_id_cell": "%d,%d" % (r, c),
                       "product_id_pattern": r"\(([A-Za-z0-9\-]+)\)"}, b


def _ask_model(grid, file_name: str, user_id: Optional[int]) -> Optional[dict]:
    from app.config import settings
    from app.services.parser import ai_layout
    if not ai_layout.is_configured():
        return None
    system = (
        "You read the header block of a semiconductor CP test file. Find where the LOT number and "
        "the PRODUCT / device model are. Answer JSON only: "
        '{"lot": {"source": "cell"|"filename"|"none", "cell": "row,col", "pattern": "regex or null"}, '
        '"product": {"source": "cell"|"filename"|"none", "cell": "row,col", "pattern": "regex or null"}}. '
        "cell is 1-based 'row,col' of the cell holding the value (not its label). pattern is a Python "
        "regex whose first group extracts the value from that cell text or from the file name without "
        "extension; null when the whole cell is the value. A test-program name, operator or tester is "
        "not a product. Use none when the file does not contain it.")
    user = "File name: %s\n\n%s" % (os.path.basename(file_name), ai_layout.grid_excerpt(grid))
    return ai_layout._ask(settings.LLM_DETECT_MODEL, system, user,
                          feature="layout_autofill", user_id=user_id)


def _model_patch(kind: str, spec: Any) -> Optional[dict]:
    if not isinstance(spec, dict):
        return None
    src, pattern = spec.get("source"), spec.get("pattern") or None
    if pattern:
        try:
            re.compile(pattern)
        except re.error:
            return None
    if src == "cell" and re.match(r"^\s*\d+\s*,\s*\d+\s*$", str(spec.get("cell") or "")):
        patch = {"%s_id_cell" % kind: str(spec["cell"]).replace(" ", "")}
        if pattern:
            patch["%s_id_pattern" % kind] = pattern
        return patch
    if src == "filename" and pattern:
        return {"%s_id_filename_pattern" % kind: pattern}
    return None


def autofill(det: LayoutDetection, grid, path: str, file_name: str, *,
             vendor_code: str = "X", site: Optional[str] = None, db=None,
             use_ai: bool = True, user_id: Optional[int] = None) -> list[str]:
    """Fill the lot / 型號 detection left empty. Returns one sentence per
    field filled, for the wizard to show; changes `det` in place."""
    from app.routers.format_wizard import _template_from
    notes: list[str] = []
    need_product = not _has(det, _PRODUCT_KEYS) and not det.value("product_at_upload")
    need_lot = not _has(det, _LOT_KEYS)
    if not (need_product or need_lot):
        return notes
    base = _template_from(det, grid, file_name)
    header_rows = max(1, min((det.value("data_start_row") or 30) - 1, 40))

    def accept(patch: dict, kind: str, expect: Optional[str] = None) -> Optional[str]:
        got = _reads({**base, **patch}, path, vendor_code).get("%sId" % kind)
        if not got or not _ID.match(str(got).strip()):
            return None
        if expect and str(got).strip().upper() != expect.upper():
            return None
        return str(got).strip()

    def put(patch: dict, why: str, conf: float):
        for k, v in patch.items():
            det.fields[k] = Candidate(v, conf, why, source="ai")
        base.update(patch)

    if need_product:
        bases = _erp_bases(db, site)
        for patch, token in (_product_candidates(grid, file_name, header_rows) if bases else []):
            if _known(token, bases):
                got = accept(patch, "product", token)
                if got:
                    where = "檔名" if "product_id_filename_pattern" in patch else "儲存格 %s" % patch["product_id_cell"]
                    put(patch, "AI 補齊：%s 的「%s」對得到 ERP 的晶片型號" % (where, got), 0.9)
                    notes.append("型號：從%s取「%s」（ERP 有這個型號）" % (where, got))
                    need_product = False
                    break

    answer = _ask_model(grid, file_name, user_id) if use_ai and (need_product or need_lot) else None
    if need_product and answer:
        patch = _model_patch("product", answer.get("product"))
        got = accept(patch, "product") if patch else None
        if got:
            put(patch, "AI 補齊：本地模型判斷型號是「%s」" % got, 0.7)
            notes.append("型號：AI 判斷是「%s」，請確認" % got)
            need_product = False
    if need_lot and answer:
        patch = _model_patch("lot", answer.get("lot"))
        got = accept(patch, "lot") if patch else None
        if got:
            put(patch, "AI 補齊：本地模型判斷批號是「%s」" % got, 0.7)
            notes.append("批號：AI 判斷是「%s」，請確認" % got)
            need_lot = False
    if need_lot:
        for pattern in (r"^(.+?)[-_]\d{1,3}$", r"^([A-Za-z0-9.]+)"):
            got = accept({"lot_id_filename_pattern": pattern}, "lot")
            if got:
                put({"lot_id_filename_pattern": pattern}, "AI 補齊：從檔名取批號「%s」" % got, 0.6)
                notes.append("批號：從檔名取「%s」" % got)
                need_lot = False
                break
    if need_product:
        det.fields["product_at_upload"] = Candidate(
            True, 0.6, "AI 補齊：檔案裡找不到型號（也對不到 ERP），改為上傳時選擇", source="ai")
        notes.append("型號：檔案裡找不到，已設為「上傳時選擇」")
    return notes
