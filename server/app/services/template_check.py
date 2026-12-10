"""Is a template complete enough to be trusted with production files?

Users do not read template fields. They upload a sample, the wizard detects a
layout, they press save - and an incomplete template only showed itself later,
as an upload that read no lot or no 型號, which looks like a problem with the
CP file rather than with the template. So completeness is decided here, in one
place, and used three times: the wizard refuses to save, the vendor list flags
the template, and the upload says which template is incomplete.

A gap is reported as {key, label, hint}: `key` is the wizard field to point at,
`label` the name a person knows it by, `hint` what to do about it.
"""
from __future__ import annotations

import os
from typing import Any, Optional

_REQUIRED = [
    ("header_row", "標題列", "點表格中測項名稱那一列，或讓 AI 補齊"),
    ("data_start_row", "資料起始列", "點第一顆晶粒那一列"),
    ("electrical_start_col", "電性起始欄", "點第一個測項欄"),
    ("bin_col", "BIN 欄", "點 BIN 那一欄"),
]


def _has(layout: dict, *keys: str) -> bool:
    return any(layout.get(k) not in (None, "", []) for k in keys)


def site_has_erp(db, site: Optional[str]) -> bool:
    """Whether this site's upload starts from its ERP 用料表.

    強茂's flow (岡山, 2026-12): pick the Wafer Type from the ERP list, key in
    the lot, then upload. The 型號 never has to come from the file, so a
    template there that names no 型號 source is not missing anything - and
    flagging it red made 15 good 強茂 templates look broken.
    """
    if db is None or not site:
        return False
    try:
        from app.models.erp_bom import ErpBomItem
        return db.query(ErpBomItem.id).filter(ErpBomItem.domain == site).first() is not None
    except Exception:  # noqa: BLE001 - no ERP table is no ERP
        return False


def layout_gaps(layout: dict, product_from_erp: bool = False) -> list[dict]:
    """What the settings themselves leave unanswered - no file needed.
    `product_from_erp`: the site picks the 型號 from ERP at upload."""
    gaps = [{"key": k, "label": label, "hint": hint}
            for k, label, hint in _REQUIRED if not layout.get(k)]

    src = layout.get("wafer_id_source")
    wafer_ok = {
        "column": _has(layout, "wafer_id_col"),
        "cell": _has(layout, "wafer_id_cell"),
        "label": _has(layout, "wafer_id_label"),
        "filename": True, "single": True, "sheet": True,
    }.get(src or "", False)
    if not wafer_ok:
        gaps.append({"key": "wafer_id_source", "label": "片號來源",
                     "hint": "選片號從哪裡來（欄位、儲存格、標籤旁、檔名，或整份檔案一片）"})

    if not _has(layout, "lot_id_cell", "lot_id_col", "lot_id_label", "lot_id_filename_pattern"):
        gaps.append({"key": "lot_id", "label": "批號",
                     "hint": "點批號所在的格子，或從檔名取"})

    elif _is_fixed_string(layout.get("lot_id_filename_pattern")) and not _has(
            layout, "lot_id_cell", "lot_id_col", "lot_id_label"):
        # "(HANW18)": reads the sample's lot and no later one.
        gaps.append({"key": "lot_id", "label": "批號",
                     "hint": "批號是寫死的固定字串，換一批就讀不到；改成點批號所在的格子，或從檔名選「片號前面那段」"})

    if not product_from_erp and not layout.get("product_at_upload") and not _has(
            layout, "product_id_cell", "product_id_col", "product_id_label",
            "product_id_filename_pattern"):
        gaps.append({"key": "product_id", "label": "型號",
                     "hint": "點型號所在的格子、從檔名取，或檔案裡沒有時選「上傳時選擇」"})
    return gaps


def _is_fixed_string(pattern) -> bool:
    """A pattern that matches one literal text only, e.g. "(HANW18)"."""
    if not pattern:
        return False
    body = str(pattern).replace("(", "").replace(")", "")
    return bool(body) and not any(c in body for c in r"\^$.*+?{}[]|")


def reading_gaps(preview: dict, layout: dict) -> list[dict]:
    """What a real reading of the sample shows is missing."""
    gaps = []
    params = [n for n in preview.get("paramNames") or [] if n not in (None, "", "None")]
    if not (preview.get("dataRows") or 0):
        gaps.append({"key": "data_start_row", "label": "資料",
                     "hint": "樣本讀不到任何晶粒資料，請確認資料起始列"})
    if not params:
        gaps.append({"key": "electrical_start_col", "label": "測項",
                     "hint": "樣本讀不到任何測項，請確認標題列與電性起始欄"})
    if not (preview.get("wafersDetected") or 0):
        gaps.append({"key": "wafer_id_source", "label": "片號",
                     "hint": "樣本讀不到片號，請確認片號來源"})
    if _has(layout, "lot_id_cell", "lot_id_col", "lot_id_label", "lot_id_filename_pattern") \
            and not preview.get("lotId"):
        gaps.append({"key": "lot_id", "label": "批號",
                     "hint": "設定了批號來源，但樣本讀出來是空的"})
    if not layout.get("product_at_upload") and _has(
            layout, "product_id_cell", "product_id_col", "product_id_label",
            "product_id_filename_pattern") and not preview.get("productId"):
        gaps.append({"key": "product_id", "label": "型號",
                     "hint": "設定了型號來源，但樣本讀出來是空的"})
    return gaps


def template_gaps(layout: dict, vendor_code: str = "X",
                  sample_path: Optional[str] = None, parser: Any = None,
                  product_from_erp: bool = False) -> list[dict]:
    """Every gap: the settings first, then - when they are whole and a sample
    exists - what reading the sample shows. One entry per field."""
    gaps = layout_gaps(layout, product_from_erp)
    if not gaps and sample_path and os.path.exists(sample_path):
        try:
            if parser is None:
                from app.routers.format_wizard import _draft_parser
                parser = _draft_parser(vendor_code, layout)
            gaps = reading_gaps(parser.preview(sample_path), layout)
            if product_from_erp:
                gaps = [g for g in gaps if g["key"] != "product_id"]
        except Exception as exc:  # noqa: BLE001 - a template that cannot read its sample is a gap
            gaps = [{"key": "header_row", "label": "讀取", "hint": "樣本讀取失敗：%s" % str(exc)[:120]}]
    seen, out = set(), []
    for g in gaps:
        if g["key"] not in seen:
            seen.add(g["key"]); out.append(g)
    return out


def format_gaps(fmt, vendor_code: str, sample_path: Optional[str] = None,
                product_from_erp: bool = False) -> list[dict]:
    """The same check for a saved template."""
    from sqlalchemy import inspect as sa_inspect
    from app.services.parser.dynamic_parser import DynamicParser
    layout = {c.key: getattr(fmt, c.key) for c in sa_inspect(type(fmt)).mapper.column_attrs}
    return template_gaps(layout, vendor_code, sample_path,
                         parser=DynamicParser.from_vendor_format(vendor_code, fmt),
                         product_from_erp=product_from_erp)
