"""Template wizard: upload a sample CP file, get a layout back, try it, save it.

This replaces typing fourteen row/column numbers into a form by hand. The flow
the UI drives is:

    POST /detect    sample file      -> detected layout + evidence + preview grid
    POST /dry-run   draft template   -> what that template actually parses
    (save via the existing POST /api/vendors/{id}/formats)

Dry-run matters as much as detection: until now a template could only be tested
by saving it and doing a real upload, so a wrong number was discovered as a
failed import rather than as a red field in a form.
"""
import os
import re
import time
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask
from sqlalchemy.orm import Session, object_session

from app.config import settings
from app.dependencies import (
    can_see_all_domains, formats_for_site, get_current_user, get_db, scope_formats_by_domain,
)
from app.models.user import User
from app.models.vendor import (
    Vendor, VendorFormat, VendorFormatRevision, VendorFormatSample,
)
from app.schemas.format_wizard import (
    CandidateOut,
    DetectResponse,
    DetectStats,
    DryRunRequest,
    DryRunResponse,
    FilenameInferRequest,
    GridPreview,
    InferRequest,
    InferResponse,
    RevisionOut,
    SampleOut,
    SaveTemplateRequest,
    SpecPreview,
    TemplateDraft,
)
from app.services.parser import ai_layout
from app.services.parser.ai_layout import detect_layout_full
from app.services.parser.infer import (
    infer_from_filename, infer_metadata, infer_wafer_from_filename, infer_wafer_id,
)
from app.services.parser.layout_detect import Candidate
from app.services.parser.dynamic_parser import DynamicParser
from app.services.parser.grid import SUPPORTED_EXTENSIONS, is_supported, matching_sheets, open_grid

router = APIRouter(prefix="/api/format-wizard", tags=["format-wizard"])

PREVIEW_ROWS = 40
PREVIEW_COLS = 26
SAMPLE_ROWS = 5


def _safe_token(name: str) -> str:
    """Uploaded names are attacker-controlled; keep only a bare file name."""
    import re
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    base = re.sub(r'[<>:"|?*\x00-\x1f]', "_", base).lstrip(".")
    return (base or "sample")[:180]


def _draft_parser(vendor_code: str, draft: dict) -> DynamicParser:
    """A parser for a template still being edited in the wizard."""
    kwargs = dict(draft)
    kwargs.pop("format_name", None)
    # A template without limit rows still parses: it yields no limits, or reads
    # them from a vertical limit table (創圓) - which a stand-in row 1 would hide.
    kwargs["lower_limit_row"] = draft.get("lower_limit_row") or None
    kwargs["upper_limit_row"] = draft.get("upper_limit_row") or None
    kwargs["bin_col"] = draft.get("bin_col") or 1
    for k in ("pass_rule", "pass_col", "pass_value"):
        kwargs[k] = draft.get(k)
    return DynamicParser(vendor_code=vendor_code, **kwargs)


def _resolve(token: str) -> str:
    """Map a file token to a path inside the upload directory, never outside."""
    path = os.path.join(settings.UPLOAD_DIR, _safe_token(token))
    if not os.path.exists(path):
        raise HTTPException(400, "找不到樣本檔，請重新上傳")
    return path


def _preview(grid) -> GridPreview:
    rows: list[list[str | None]] = []
    for r in range(1, min(PREVIEW_ROWS, grid.n_rows) + 1):
        row: list[str | None] = []
        for c in range(1, PREVIEW_COLS + 1):
            v = grid.cell(r, c)
            row.append(None if v is None else str(v))
        rows.append(row)
    return GridPreview(
        rows=rows, nRows=grid.n_rows, nCols=grid.n_cols,
        sheets=grid.sheets, sheetUsed=grid.sheet_used,
        encoding=grid.encoding, delimiter=grid.delimiter,
    )


def _wafer_from_filename(detection, file_name: str) -> None:
    """When the file says nothing of its wafer, propose the file name.

    Detection leaves the source blank rather than guess inside the sheet. But a
    one-wafer-per-file vendor usually ends the name in the wafer number (XSW:
    S1XK101-AM267444M_02.xls), and leaving that to the user is how XSW ended up
    with 「数据列」 and no column — a template that read no wafers at all. This
    only reads the name; it never overrides a source found in the file.
    """
    if detection.value("wafer_id_source"):
        return
    options = infer_wafer_from_filename(file_name)
    best = next((o for o in options if o.recommended), None)
    if not best:
        _one_wafer_per_file(detection)
        return
    why = "檔案內找不到片號；%s，讀到「%s」" % (best.note, best.preview)
    detection.fields["wafer_id_source"] = Candidate("filename", 0.8, why)
    detection.fields["wafer_id_pattern"] = Candidate(
        best.fields["wafer_id_pattern"], 0.8, why)
    detection.missing = [m for m in detection.missing if m != "wafer_id_source"]
    detection.warnings = [w for w in detection.warnings if "找不到片號" not in w]
    detection.warnings.append(
        "檔案內沒有片號，已改從檔名取「%s」。若不正確請在「片號來源」修改。" % best.preview)


def _one_wafer_per_file(detection) -> None:
    """Last resort: no wafer id in the file or its name - treat the file as one wafer.

    A template left with no wafer source parses to nothing, and users do not
    come back to fill the field in (杰利, 岡山 2026-12). Most vendors whose
    files name no wafer send one file per wafer, so that is assumed, with a
    warning; the preview's die count shows when it is wrong.
    """
    detection.fields["wafer_id_source"] = Candidate(
        "single", 0.4, "檔案和檔名都沒有片號，預設整份檔案為一片")
    detection.missing = [m for m in detection.missing if m != "wafer_id_source"]
    detection.warnings = [w for w in detection.warnings if "找不到片號" not in w]
    detection.warnings.append(
        "檔案和檔名都找不到片號，已先當作整份檔案是一片。若一個檔案含多片，請在「片號來源」修改。")


def _lot_from_filename(detection, file_name: str) -> None:
    """When the file names no lot, take it from the name if the name says it.

    广闳's CGNFP7-01_1992_9960_1341.xls: lot CGNFP7 ahead of wafer 01, and
    nothing inside the sheet. Only a rule that reads any lot is applied (a
    labelled 批号, or "before -NN"); a literal match of this one lot never is.
    """
    if any(detection.value(k) for k in ("lot_id_cell", "lot_id_col", "lot_id_label")):
        return
    best = next((o for o in infer_from_filename(file_name, "lot")
                 if o.recommended and o.key in ("labelled", "before_wafer")), None)
    if not best:
        return
    why = "檔案內找不到批號；%s，讀到「%s」" % (best.note, best.preview)
    detection.fields["lot_id_filename_pattern"] = Candidate(
        best.fields["lot_id_filename_pattern"], 0.8, why)
    detection.warnings.append(
        "檔案內沒有批號，已改從檔名取「%s」。若不正確請在「產品型號與批號」修改。" % best.preview)


def _wafer_per_sheet(detection, sheets: list[str]) -> bool:
    """Same header on every sheet, and each sheet named for a different wafer.

    杰利 puts one wafer per worksheet: 64709223-01-11# … 64709223-01-15#.
    Merged as one block, five wafers became one; read singly, four were lost.
    """
    from app.services.parser.layout_detect import (
        WAFER_TAIL_PATTERN, WAFER_TAIL_PATTERN_LOOSE, _tail_match)
    tails = [_tail_match(n) for n in sheets]
    if not all(m for m, _ in tails):
        return False
    wafers = [m.group(2) for m, _ in tails]
    if len(set(wafers)) != len(wafers):
        return False
    loose = any(lo for _, lo in tails)
    why = "%d 個工作表標題相同，名稱尾段是不同片號（%s），每個工作表當作一片" % (
        len(sheets), "、".join(wafers))
    detection.fields["wafer_id_source"] = Candidate("sheet", 0.85, why)
    detection.fields["wafer_id_pattern"] = Candidate(
        WAFER_TAIL_PATTERN_LOOSE if loose else WAFER_TAIL_PATTERN, 0.85, why)
    detection.fields["wafer_id_label"] = None
    detection.missing = [m for m in detection.missing if m != "wafer_id_source"]
    detection.warnings = [w for w in detection.warnings if "找不到片號" not in w]
    detection.warnings.append("這個檔案每個工作表是一片（%s），已設為依工作表名稱取片號。" % "、".join(wafers))
    return True


def _data_sheet(path: str) -> str | None:
    """The worksheet that holds the dies, when it is not the one opened by default.

    微矽 opens on "Summary information" (227 rows) and keeps its 1,736 dies on
    the third sheet, DUT_DATA. Only a new sample is steered this way - the
    template then records the sheet - so saved templates read as before.
    Returns None to keep the default.
    """
    try:
        first = open_grid(path)
    except Exception:  # noqa: BLE001
        return None
    if len(first.sheets) < 2:
        return None
    best, rows = None, first.n_rows
    for name in first.sheets:
        if name == first.sheet_used:
            continue
        try:
            n = open_grid(path, sheet_selector=name).n_rows
        except Exception:  # noqa: BLE001
            continue
        if n > rows:
            best, rows = name, n
    # Clearly bigger only: two sheets of similar size are a choice for the user.
    return best if best and rows >= max(first.n_rows * 3, 100) else None


def _ids_from_first_sheet(detection, path: str) -> None:
    """Lot, 型號 and wafer stated on the summary sheet when dies are elsewhere.

    Detection reads the die sheet; 微矽 writes "Lot Id: RWQW3-01" on the first
    one. Cells are recorded with the sheet name, so the parser reads them there.
    """
    from app.services.parser.layout_detect import (
        WAFER_TAIL_PATTERN, WAFER_TAIL_PATTERN_LOOSE, _detect_metadata, _tail_match)
    try:
        first = open_grid(path)
    except Exception:  # noqa: BLE001
        return
    sheet = first.sheet_used
    meta = _detect_metadata(first, first.n_rows + 1, set())
    for key in ("lot_id_cell", "product_id_cell"):
        if not detection.value(key) and meta.get(key):
            c = meta[key]
            detection.fields[key] = Candidate(f"{sheet}!{c.value}", c.confidence,
                                              f"「{sheet}」工作表：{c.evidence}")
            pat = key.replace("_cell", "_pattern")
            if meta.get(pat) and not detection.value(pat):
                detection.fields[pat] = meta[pat]
    if detection.value("wafer_id_source") in (None, "single"):
        for label in ("Wafer ID", "Wafer_ID", "WaferID", "Lot Id", "LOT ID", "Lot No."):
            pos = first.find_label(label, search_rows=60)
            if not pos:
                continue
            r, c = pos
            for cc in range(c + 1, c + 6):
                val = first.cell(r, cc)
                if val is None:
                    continue
                m, loose = _tail_match(val)
                if m:
                    why = f"「{sheet}」工作表「{label}」的值「{val}」，取尾段「{m.group(2)}」為片號"
                    detection.fields["wafer_id_source"] = Candidate("cell", 0.8, why)
                    detection.fields["wafer_id_cell"] = Candidate(f"{sheet}!{r},{cc}", 0.8, why)
                    detection.fields["wafer_id_pattern"] = Candidate(
                        WAFER_TAIL_PATTERN_LOOSE if loose else WAFER_TAIL_PATTERN, 0.8, why)
                    detection.missing = [x for x in detection.missing if x != "wafer_id_source"]
                    detection.warnings = [w for w in detection.warnings if "找不到片號" not in w]
                    return
                break


def _same_dies(grid, path: str, sheet: str, data_start, elec_start=None) -> bool:
    """True when another sheet holds the same measurements as this one.

    晶新微 and 新順微 keep a "Scientific" sheet beside "Data": the same dies
    again, in scientific notation. Same header, so it looked like 广闳's
    PASS / FAIL split; merged, every die was counted twice (1768 for 884).
    Serial numbers cannot tell a copy apart - 杰利's five wafer sheets all
    count 1, 2, 3 - so the readings are compared, as numbers.
    """
    if not data_start or not elec_start:
        return False
    try:
        other = open_grid(path, sheet_selector=sheet, delimiter=grid.delimiter)
    except Exception:  # noqa: BLE001
        return False
    from app.services.parser.measure import parse_measure
    pairs = []
    for r in range(data_start, data_start + 30):
        for c in range(elec_start, elec_start + 3):
            a = parse_measure(grid.cell(r, c)).value
            b = parse_measure(other.cell(r, c)).value
            if a is not None and b is not None:
                pairs.append((a, b))
    if len(pairs) < 10:
        return False
    same = sum(1 for a, b in pairs if abs(a - b) <= 1e-6 + 1e-3 * max(abs(a), abs(b)))
    # Not all: the copy writes flagged readings ("f 2.362") as 0. Different
    # wafers agree on almost nothing; a copy on most of it.
    return same >= len(pairs) * 0.6


def _propose_merge(detection, grid, path: str) -> None:
    """Offer to read matching worksheets together (广闳: PASS + FAIL sheets).

    Only when another sheet's header row is identical to the detected one, so
    a summary or counter sheet beside the dies never triggers it.
    """
    header = detection.value("header_row")
    others = matching_sheets(grid, path, header, delimiter=grid.delimiter)
    copies = [n for n in others
              if _same_dies(grid, path, n, detection.value("data_start_row"),
                            detection.value("electrical_start_col"))]
    others = [n for n in others if n not in copies]
    if not others:
        return
    names = "、".join([grid.sheet_used] + others)
    if _wafer_per_sheet(detection, [grid.sheet_used] + others):
        return
    why = "工作表 %s 的標題列相同，合併讀取" % names
    detection.fields["merge_sheets"] = Candidate(True, 0.9, why)
    detection.warnings.append(
        "這個檔案有 %d 個工作表標題相同（%s），已設為合併讀取，"
        "否則只會讀到其中一個（例如不良品放在另一個工作表）。" % (len(others) + 1, names))


def _template_from(detection, grid, file_name: str) -> dict:
    """Turn detected candidates into a payload the format endpoints accept."""
    v = detection.value
    template = {
        "format_name": os.path.splitext(file_name)[0][:100],
        "header_row": v("header_row"),
        "id_header_row": v("id_header_row"),
        "data_start_row": v("data_start_row"),
        "lower_limit_row": v("lower_limit_row"),
        "upper_limit_row": v("upper_limit_row"),
        "unit_row": v("unit_row"),
        "electrical_start_col": v("electrical_start_col"),
        "param_cols": v("param_cols"),
        # Left unset when nothing could be resolved, rather than defaulted to
        # "column": proposing a source the file cannot supply hides the fact
        # that this is the one decision the user has to make.
        "wafer_id_source": v("wafer_id_source"),
        "wafer_id_col": v("wafer_id_col"),
        "wafer_id_cell": v("wafer_id_cell"),
        "wafer_id_label": v("wafer_id_label"),
        "wafer_id_pattern": v("wafer_id_pattern"),
        "bin_col": v("bin_col"),
        # Only set when the file carries no bin 1 at all; otherwise absent, and
        # the parser keeps counting bin 1 as it always has.
        "pass_rule": v("pass_rule"),
        "pass_col": v("pass_col"),
        "pass_value": v("pass_value"),
        "x_coord_col": v("x_coord_col"),
        "y_coord_col": v("y_coord_col"),
        "product_id_cell": v("product_id_cell"),
        "product_id_pattern": v("product_id_pattern"),
        "product_id_col": v("product_id_col"),
        "lot_id_cell": v("lot_id_cell"),
        "lot_id_col": v("lot_id_col"),
        "lot_id_pattern": v("lot_id_pattern"),
        "lot_id_filename_pattern": v("lot_id_filename_pattern"),
        "sheet_selector": grid.sheet_used if grid.sheet_used != "-" else None,
        "text_delimiter": grid.delimiter,
        "merge_sheets": v("merge_sheets"),
        "product_at_upload": v("product_at_upload"),
    }
    return {k: val for k, val in template.items() if val is not None}


@router.post("/detect", response_model=DetectResponse)
async def detect(
    file: Optional[UploadFile] = File(None),
    file_token: str = Form(""),
    use_ai: bool = Form(True),
    verify: bool = Form(False),
    sheet: str = Form(""),
    site: str = Form(""),
    vendor_code: str = Form(""),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Analyse a sample file and propose a template.

    `use_ai` adds the on-premise model pass for the semantic fields; `verify`
    additionally asks a second model family and reports mismatches. Verify is
    off by default — measured on our sample set it produced only false alarms.

    `file_token` re-reads a sample already uploaded, which is what switching
    worksheets needs: a different sheet is a different layout, and the numbers
    detected for the last one describe nothing. Before this, changing the sheet
    redrew the grid and left every field as it was — on 金氏芯, whose dies live
    on a third sheet, that meant an empty panel and no way to fill it but by
    hand.
    """
    if not file and not file_token:
        raise HTTPException(400, "請提供樣本檔或既有的檔案代號")

    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    if file:
        if not is_supported(file.filename or ""):
            raise HTTPException(
                400, "不支援此檔案格式，請上傳 %s" % "、".join(SUPPORTED_EXTENSIONS))
        token = _safe_token(file.filename)
        path = os.path.join(settings.UPLOAD_DIR, token)
        with open(path, "wb") as out:
            import shutil
            shutil.copyfileobj(file.file, out)
    else:
        token = file_token
        path = _resolve(token)

    try:
        data_sheet = None if sheet else _data_sheet(path)
        grid = open_grid(path, sheet_selector=sheet or data_sheet)
    except Exception as exc:  # noqa: BLE001 — report, don't 500
        raise HTTPException(400, "檔案讀取失敗：%s" % exc)

    if grid.n_rows == 0:
        raise HTTPException(400, "檔案沒有可讀取的內容")

    started = time.perf_counter()
    detection, conflicts = detect_layout_full(
        grid, use_ai=use_ai, verify=verify, user_id=user.id)
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    if data_sheet:
        _ids_from_first_sheet(detection, path)
    _wafer_from_filename(detection, (file.filename if file else token) or token)
    _lot_from_filename(detection, (file.filename if file else token) or token)
    _propose_merge(detection, grid, path)
    # Lot and 型號 the rules could not settle: filled here (ERP, then the
    # on-premise model, then the file name), each proven on the sample - so a
    # user who never opens a field still gets a complete template.
    from app.services.template_autofill import autofill
    filled = autofill(detection, grid, path, (file.filename if file else token) or token,
                      vendor_code=vendor_code or "X",
                      site=(site or None) if can_see_all_domains(user) else user.domain,
                      db=db, use_ai=use_ai, user_id=user.id)

    populated = [c for c in detection.fields.values() if c]
    stats = DetectStats(
        ruleFields=sum(1 for c in populated if c.source == "rule"),
        aiFields=sum(1 for c in populated if c.source == "ai"),
        aiCalls=ai_layout.CALL_COUNTER["n"],
        verifyRan=bool(verify),
        elapsedMs=elapsed_ms,
        # Only whether AI took part - never which model (2026-12-10).
        detectModel=("ai" if use_ai and ai_layout.is_configured() else None),
    )

    return DetectResponse(
        stats=stats,
        fileToken=token,
        fileName=(file.filename if file else token) or token,
        preview=_preview(grid),
        fields={k: (CandidateOut(**c.as_dict()) if c else None)
                for k, c in detection.fields.items()},
        warnings=detection.warnings,
        missing=detection.missing,
        conflicts=conflicts,
        template=_template_from(detection, grid,
                                (file.filename if file else token) or token),
        filled=filled,
    )


@router.get("/preview", response_model=GridPreview)
def preview(file_token: str, sheet: str = "",
            user: User = Depends(get_current_user)):
    """Re-read a stored sample, optionally on a different worksheet."""
    grid = open_grid(_resolve(file_token), sheet_selector=sheet or None)
    return _preview(grid)


# Workbooks embedded in a PowerPoint are stored with their window hidden.
# Excel honours that and opens such a file as a blank frame — no grid, no sheet
# tabs — which reads as a failed download even though every byte arrived.
# The attribute only ever appears on <workbookView>, so a literal swap is
# both sufficient and safer than a pattern carrying a backreference.
_HIDDEN_ATTR = b'visibility="hidden"'
_VISIBLE_ATTR = b'visibility="visible"'


def _unhide_workbook(path: str) -> str | None:
    """Return a temp copy with the workbook window made visible, or None.

    The stored sample is left untouched; only the served copy is adjusted, and
    only when it would otherwise open as an empty window.
    """
    if os.path.splitext(path)[1].lower() not in (".xlsx", ".xlsm"):
        return None
    import tempfile
    import zipfile
    try:
        with zipfile.ZipFile(path) as src:
            if "xl/workbook.xml" not in src.namelist():
                return None
            book = src.read("xl/workbook.xml")
            if _HIDDEN_ATTR not in book:
                return None
            fixed = book.replace(_HIDDEN_ATTR, _VISIBLE_ATTR)
            fd, out = tempfile.mkstemp(suffix=os.path.splitext(path)[1])
            os.close(fd)
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
                for item in src.infolist():
                    data = fixed if item.filename == "xl/workbook.xml" else src.read(item.filename)
                    dst.writestr(item, data)
            return out
    except Exception:  # noqa: BLE001 — fall back to serving the file as-is
        return None


def _download_name(db: Session, stored: str, fallback: str) -> str:
    """Name the download after the vendor and template it belongs to.

    The stored names are whatever the file happened to be called —
    "Microsoft_Excel_Worksheet.xlsx" tells nobody which vendor it is. Naming it
    for the template also stops a fresh download colliding with an older copy
    in the browser's downloads folder, which is otherwise indistinguishable
    from the download having failed.
    """
    row = (db.query(VendorFormatSample, VendorFormat, Vendor)
           .join(VendorFormat, VendorFormatSample.vendor_format_id == VendorFormat.id)
           .join(Vendor, VendorFormat.vendor_id == Vendor.id)
           .filter(VendorFormatSample.stored_name == stored)
           .order_by(VendorFormatSample.id.desc())
           .first())
    if not row:
        return fallback
    _sample, fmt, vendor = row
    ext = os.path.splitext(fallback)[1]
    stem = "%s_%s" % (vendor.code, (fmt.format_name or "sample"))
    return _safe_token(stem)[:120] + ext


@router.get("/sample-file")
def download_sample(file_token: str, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    """Hand back a kept sample so it can be opened outside the browser."""
    path = _resolve(file_token)
    name = _download_name(db, _safe_token(file_token), os.path.basename(path))
    # Never let a stale copy answer this: the whole point is to see the file as
    # it is now.
    headers = {"Cache-Control": "no-store, must-revalidate"}
    visible = _unhide_workbook(path)
    if visible:
        return FileResponse(visible, filename=name, headers=headers,
                            media_type="application/octet-stream",
                            background=BackgroundTask(os.unlink, visible))
    return FileResponse(path, filename=name, headers=headers,
                        media_type="application/octet-stream")


@router.post("/dry-run", response_model=DryRunResponse)
def dry_run(req: DryRunRequest, user: User = Depends(get_current_user)):
    """Parse the sample with a draft template and report what came out.

    Never raises for a bad template — a wrong number is a normal state in this
    screen, so the failure is returned as data for the form to display.
    """
    path = _resolve(req.file_token)
    draft = req.template.model_dump()

    required = ("header_row", "data_start_row", "electrical_start_col")
    absent = [f for f in required if not draft.get(f)]
    if absent:
        return DryRunResponse(ok=False, error="尚未設定：%s" % "、".join(absent))
    source = draft.get("wafer_id_source")
    if not source:
        # Detection leaves this unset when the file carries no wafer id at all,
        # which is a decision only the user can make.
        return DryRunResponse(
            ok=False,
            error="請先選擇片號來源（欄位 / 儲存格 / 標籤 / 檔名 / 整檔單一片）")
    if source == "column" and not draft.get("wafer_id_col"):
        return DryRunResponse(ok=False, error="片號來源為「欄位」時必須指定 WAFER ID 欄")

    try:
        parser = _draft_parser(req.vendor_code, draft)
        result = parser.parse(path)
    except Exception as exc:  # noqa: BLE001 — surfaced in the form
        return DryRunResponse(ok=False, error="解析失敗：%s" % exc)

    sample: list[dict] = []
    for wafer in result.wafers:
        for die in wafer.dies[:SAMPLE_ROWS - len(sample)]:
            sample.append({
                "waferId": wafer.wafer_id, "bin": die.bin,
                "x": die.x_coord, "y": die.y_coord,
                **{k: v for k, v in list(die.electrical.items())[:8]},
            })
        if len(sample) >= SAMPLE_ROWS:
            break

    issues: list[str] = []
    wafer_col = draft.get("wafer_id_col")
    elec_col = draft.get("electrical_start_col")
    if (draft.get("wafer_id_source", "column") == "column"
            and wafer_col and elec_col and wafer_col >= elec_col):
        # Structurally impossible: the id columns sit before the measurements.
        # Pointing the wafer id into the electrical block is what produced
        # wafer ids like "1.4728" — an electrical reading shown as an id.
        issues.append(
            "片號欄（第 %d 欄）位於電性資料區（第 %d 欄起）之內，讀到的會是量測值而非片號"
            % (wafer_col, elec_col))
    if not result.wafers:
        issues.append("解析後沒有任何晶圓資料，請確認資料起始行與片號來源")
    if not result.param_names:
        issues.append("沒有讀到任何電性參數名稱，請確認標題行與電性起始欄")
    if result.param_names and all(
            s.lower_limit is None and s.upper_limit is None for s in result.cp_specs):
        issues.append("所有參數都沒有規格上下限，請確認上下限行號")
    if len(result.wafers) > 60:
        issues.append("偵測到 %d 片晶圓，數量異常，片號欄可能指錯" % len(result.wafers))
    if not result.product_id:
        issues.append("沒有讀到產品型號")
    if not result.lot_id:
        issues.append("沒有讀到批號")

    return DryRunResponse(
        ok=True,
        waferCount=len(result.wafers),
        dataRows=result.total_rows,
        paramNames=result.param_names,
        waferIds=[w.wafer_id for w in result.wafers][:50],
        productId=result.product_id or None,
        lotId=result.lot_id or None,
        specs=[SpecPreview(param=s.param_name, lower=s.lower_limit,
                           upper=s.upper_limit, unit=s.unit)
               for s in result.cp_specs[:40]],
        sampleRows=sample,
        issues=issues,
    )


# --- click-to-configure -------------------------------------------------
@router.post("/infer", response_model=InferResponse)
def infer(req: InferRequest, user: User = Depends(get_current_user)):
    """Interpret a click in the preview grid.

    Returns concrete readings of the clicked cell, each with the value it would
    produce, so nobody has to pick a "wafer id source" or write a regex — they
    recognise the right value and click it.
    """
    grid = open_grid(_resolve(req.file_token), sheet_selector=req.sheet or None)
    if req.role == "wafer":
        result = infer_wafer_id(grid, req.row, req.col, req.data_start_row)
    elif req.role in ("product", "lot"):
        result = infer_metadata(grid, req.row, req.col, req.role, req.data_start_row)
    else:
        raise HTTPException(400, "未知的欄位角色：%s" % req.role)
    return InferResponse(**result.as_dict())


@router.post("/infer-filename", response_model=list)
def infer_filename(req: FilenameInferRequest,
                   user: User = Depends(get_current_user)):
    """Options for reading the product / lot out of the file name.

    Offered only when the file's own contents gave nothing, which is what keeps
    a naming convention off the vendors whose files already state their model.
    """
    options = (infer_wafer_from_filename(req.file_name) if req.role == "wafer"
               else infer_from_filename(req.file_name, req.role))
    return [
        {"key": o.key, "label": o.label, "preview": o.preview,
         "fields": o.fields, "recommended": o.recommended, "note": o.note}
        for o in options
    ]


# --- save, samples, history --------------------------------------------
# Everything on VendorFormat that describes the layout. Identity and timestamps
# are excluded so a revision diff shows only meaningful edits.
_SNAPSHOT_SKIP = {"id", "vendor_id", "created_at", "updated_at"}


def _snapshot(fmt: VendorFormat) -> dict:
    return {c.name: _jsonable(getattr(fmt, c.name))
            for c in VendorFormat.__table__.columns
            if c.name not in _SNAPSHOT_SKIP}


def _jsonable(value):
    if value is None or isinstance(value, (str, int, float, bool, list, dict)):
        return value
    return str(value)


def _diff(before: dict | None, after: dict) -> list[dict]:
    before = before or {}
    out = []
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        if old != new:
            out.append({"field": key, "from": old, "to": new})
    return out


@router.post("/save")
def save_template(req: SaveTemplateRequest,
                  db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Persist a wizard result, keeping the sample file and a revision entry.

    Saving through the wizard (rather than the plain form) is what links a
    template to the file it was built from, so the preview can be reopened
    later without hunting for that file again.
    """
    layout = {k: v for k, v in req.template.model_dump().items() if k != "format_name"}
    name = req.template.format_name or "未命名模板"

    # These four decide whether the template can parse anything at all. Checked
    # here so an incomplete draft comes back as a message naming the gap rather
    # than as a database constraint violation surfacing as a 500.
    required = {
        "header_row": "標題行", "data_start_row": "資料起始行",
        "electrical_start_col": "電性起始欄", "bin_col": "BIN 欄",
    }
    absent = [label for key, label in required.items() if not layout.get(key)]
    if absent:
        raise HTTPException(400, "尚未設定：%s" % "、".join(absent))

    # The pass rule is not required — bin 1 is what almost every file means, and
    # demanding these three would block every vendor but 捷苯微 from saving at
    # all. They are only required together: a rule naming no column, or a column
    # with no value to compare, would be stored as a rule that cannot be applied
    # and would silently take the yield to zero.
    if layout.get("pass_rule"):
        pair = {"pass_col": "通過判定欄", "pass_value": "通過判定值"}
        if layout["pass_rule"] in ("filled", "limits"):
            # 大中: "the last test has a reading" compares against nothing;
            # 茂矽: the file's own limits are the comparison.
            pair.pop("pass_value")
        gap = [label for key, label in pair.items() if not layout.get(key)]
        if gap:
            raise HTTPException(
                400, "選了通過判定方式就必須填：%s" % "、".join(gap))
    if layout.get("wafer_id_source") == "column" and not layout.get("wafer_id_col"):
        raise HTTPException(400, "片號來源為「欄位」時必須指定片號欄")

    # A template must answer lot, 型號 and wafer, and read its own sample. Users
    # do not look at the fields; a template saved with a gap showed it only
    # later, as an upload with no lot - taken for a fault in the CP file.
    from app.services.template_check import site_has_erp, template_gaps
    vendor = db.query(Vendor).filter(Vendor.id == req.vendor_id).first()
    sample = os.path.join(settings.UPLOAD_DIR, _safe_token(req.file_token)) if req.file_token else None
    gaps = template_gaps(layout, vendor.code if vendor else "X", sample,
                         product_from_erp=site_has_erp(db, _site_of(user, req.site)))
    if gaps:
        raise HTTPException(400, "模板還不完整：%s" % "；".join(
            "%s（%s）" % (g["label"], g["hint"]) for g in gaps))

    if req.format_id:
        # Scoped like every other template endpoint. Unscoped, a site user who
        # knew an id could rewrite another site's layout — and with it how
        # every file that site uploads afterwards is read. 404 rather than 403:
        # a site has no business learning which ids exist elsewhere.
        fmt = scope_formats_by_domain(
            db.query(VendorFormat).filter(VendorFormat.id == req.format_id), user
        ).first()
        if not fmt:
            raise HTTPException(404, "找不到模板")
        action = "update"
    else:
        # A site user's template is their own site's, whatever the request
        # names; the screen never offers them a choice.
        if can_see_all_domains(user):
            domain = (req.site or None) or user.domain
        elif req.site in (None, "", user.domain):
            domain = user.domain
        else:
            raise HTTPException(403, "無法在其他廠區建立模板")
        fmt = VendorFormat(vendor_id=req.vendor_id, domain=domain)
        db.add(fmt)
        action = "create"

    previous = _snapshot(fmt) if action == "update" else None
    fmt.format_name = name
    for key, value in layout.items():
        if hasattr(fmt, key):
            setattr(fmt, key, value)
    db.flush()

    # The sample is recorded first so the revision can point at it. Whether it
    # is a different file from the one the template last held decides whether
    # the screen offers to import its specs: re-saving after fixing a column
    # is not a new file and should not ask.
    previous_sample = (db.query(VendorFormatSample)
                       .filter(VendorFormatSample.vendor_format_id == fmt.id)
                       .order_by(VendorFormatSample.id.desc()).first()
                       if action == "update" else None)
    sample = None
    if req.file_token:
        sample = VendorFormatSample(
            vendor_format_id=fmt.id,
            file_name=req.file_name or req.file_token,
            stored_name=_safe_token(req.file_token),
            sheet_selector=req.template.sheet_selector,
            uploaded_by=user.id)
        db.add(sample)
        db.flush()

    after = _snapshot(fmt)
    db.add(VendorFormatRevision(
        vendor_format_id=fmt.id, snapshot=after, action=action,
        changed_by=user.id, note=(req.note or None),
        sample_id=sample.id if sample else None))

    try:
        db.commit()
    except Exception as exc:  # noqa: BLE001 — surfaced as a message, not a 500
        db.rollback()
        raise HTTPException(400, "儲存失敗：%s" % str(exc)[:200])
    db.refresh(fmt)
    new_sample = sample is not None and (
        previous_sample is None or previous_sample.stored_name != sample.stored_name)
    return {"id": fmt.id, "action": action, "changes": _diff(previous, after),
            "sample_id": sample.id if sample else None, "new_sample": new_sample}


class CheckRequest(BaseModel):
    vendor_id: int | None = None
    template: TemplateDraft
    file_token: str | None = None
    site: str = ""


@router.post("/check")
def check_template(req: CheckRequest, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    """What the draft still lacks - the list the save button waits on."""
    from app.services.template_check import site_has_erp, template_gaps
    layout = {k: v for k, v in req.template.model_dump().items() if k != "format_name"}
    vendor = db.query(Vendor).filter(Vendor.id == req.vendor_id).first() if req.vendor_id else None
    sample = os.path.join(settings.UPLOAD_DIR, _safe_token(req.file_token)) if req.file_token else None
    erp = site_has_erp(db, _site_of(user, req.site))
    # productFromErp tells the screen the same thing the gaps already assume:
    # at a site with an ERP 用料表 the 型號 is picked from it at upload, so an
    # unset product is not shown red (2026-12-10: 創圓 at 強茂 read 「未設定」
    # beside a template the check called complete).
    return {"gaps": template_gaps(layout, vendor.code if vendor else "X", sample,
                                  product_from_erp=erp),
            "productFromErp": erp}


class SameFormatRequest(BaseModel):
    vendor_id: int
    file_token: str
    template: TemplateDraft
    site: str = ""


class AttachSampleRequest(BaseModel):
    format_id: int
    file_token: str
    file_name: str | None = None


def _reads_the_same(pv: dict, expected: list[str]) -> bool:
    """Whether a template's reading of a file is the reading the new template
    would give: wafers found, no stray non-die rows, and exactly the same
    electrical items. A template that "reads" a near-miss format gets the
    items wrong or picks up junk rows, so this is not satisfied by it."""
    names = pv.get("paramNames") or []
    return (bool(names) and (pv.get("wafersDetected") or 0) > 0
            and not (pv.get("junkRows") or 0)
            and sorted(names) == sorted(expected))


@router.post("/same-format")
def same_format(req: SameFormatRequest, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    """Existing templates of this vendor, at this site, that already read this
    file exactly as the one being created would.

    徐州 built one template per Product ID — WAF500062 for 4746's file,
    WAF500122 for 4845's — though both read either file identically. Asked
    before a new template is saved, so the person can choose to keep one.

    A real reading, not a resemblance score: each template parses the file,
    and the answer is the same every time and can be stated ("讀到 24 片、
    19 個電性").
    """
    path = _resolve(req.file_token)
    vendor = db.query(Vendor).filter(Vendor.id == req.vendor_id).first()
    if vendor is None:
        raise HTTPException(404, "找不到廠商")

    try:
        expected = _draft_parser(vendor.code, req.template.model_dump()).preview(path)
    except Exception:  # noqa: BLE001
        return {"file_product": None, "matches": []}
    names = expected.get("paramNames") or []
    if not names:
        return {"file_product": None, "matches": []}

    target = (req.site or None) or user.domain if can_see_all_domains(user) else user.domain
    q = scope_formats_by_domain(
        db.query(VendorFormat).filter(VendorFormat.vendor_id == vendor.id), user)
    q = formats_for_site(q, target) if target else q.filter(VendorFormat.domain.is_(None))

    matches = []
    for fmt in q.order_by(VendorFormat.id).all():
        try:
            pv = DynamicParser.from_vendor_format(vendor.code, fmt).preview(path)
        except Exception:  # noqa: BLE001
            continue
        if not _reads_the_same(pv, names):
            continue
        # The 型號 its newest sample is for, so the question can say what the
        # template is reading today ("目前讀的是 4746").
        current = None
        newest = (db.query(VendorFormatSample)
                  .filter(VendorFormatSample.vendor_format_id == fmt.id)
                  .order_by(VendorFormatSample.id.desc()).first())
        if newest is not None:
            npath = os.path.join(settings.UPLOAD_DIR, newest.stored_name)
            if os.path.exists(npath):
                try:
                    current = _id_or_none(DynamicParser.from_vendor_format(
                        vendor.code, fmt).preview(npath).get("productId"))
                except Exception:  # noqa: BLE001
                    current = None
        matches.append({
            "format_id": fmt.id,
            "format_name": fmt.format_name,
            "wafers": pv.get("wafersDetected"),
            "params": len(pv.get("paramNames") or []),
            "current_product": current,
        })
    # Best first, so the screen can offer one: the template already reading
    # this very 型號, then one whose file can be read at all, then the oldest.
    file_product = _id_or_none(expected.get("productId"))
    matches.sort(key=lambda m: (
        not (file_product and m["current_product"] == file_product),
        m["current_product"] is None,
        m["format_id"]))
    return {"file_product": file_product, "matches": matches}


def _id_or_none(value):
    from app.routers.upload import _clean_id
    return _clean_id(value)


@router.post("/attach-sample")
def attach_sample(req: AttachSampleRequest, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Keep an existing template and file this file under it, leaving its
    layout exactly as it is.

    The choice offered when a new file turns out to be a format the vendor
    already has a template for. Recorded as a revision so the template's
    history shows when each file joined it.
    """
    fmt = _visible_format(db, req.format_id, user)
    _resolve(req.file_token)
    sample = VendorFormatSample(
        vendor_format_id=fmt.id,
        file_name=req.file_name or req.file_token,
        stored_name=_safe_token(req.file_token),
        sheet_selector=fmt.sheet_selector,
        uploaded_by=user.id)
    db.add(sample)
    db.flush()
    db.add(VendorFormatRevision(
        vendor_format_id=fmt.id, snapshot=_snapshot(fmt), action="update",
        changed_by=user.id, note="加入樣本：%s" % sample.file_name,
        sample_id=sample.id))
    db.commit()
    return {"format_id": fmt.id, "format_name": fmt.format_name, "sample_id": sample.id}


def _visible_format(db: Session, format_id: int, user: User) -> VendorFormat:
    """The template, or 404 if the caller's site may not see it.

    The sample list carries download tokens and the history carries every
    edit, so both are another site's business when the template is."""
    fmt = scope_formats_by_domain(
        db.query(VendorFormat).filter(VendorFormat.id == format_id), user
    ).first()
    if not fmt:
        raise HTTPException(404, "找不到模板")
    return fmt


@router.get("/samples/{format_id}", response_model=list[SampleOut])
def list_samples(format_id: int, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    """Sample files kept for a template — the way back into the preview."""
    _visible_format(db, format_id, user)
    rows = (db.query(VendorFormatSample, User.name)
            .outerjoin(User, VendorFormatSample.uploaded_by == User.id)
            .filter(VendorFormatSample.vendor_format_id == format_id)
            .order_by(VendorFormatSample.uploaded_at.desc())
            .limit(20).all())
    out = []
    for sample, uploader in rows:
        # A sample whose file has been cleaned off disk is not offered back.
        if not os.path.exists(os.path.join(settings.UPLOAD_DIR, sample.stored_name)):
            continue
        out.append(SampleOut(
            id=sample.id, fileName=sample.file_name,
            fileToken=sample.stored_name, sheetSelector=sample.sheet_selector,
            uploadedBy=uploader,
            uploadedAt=(sample.uploaded_at.strftime("%Y-%m-%d %H:%M")
                        if sample.uploaded_at else "")))
    return out


@router.get("/revisions/{format_id}", response_model=list[RevisionOut])
def list_revisions(format_id: int, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    """Version history, each entry carrying its diff against the one before."""
    _visible_format(db, format_id, user)
    rows = (db.query(VendorFormatRevision, User.name, VendorFormatSample)
            .outerjoin(User, VendorFormatRevision.changed_by == User.id)
            .outerjoin(VendorFormatSample,
                       VendorFormatRevision.sample_id == VendorFormatSample.id)
            .filter(VendorFormatRevision.vendor_format_id == format_id)
            .order_by(VendorFormatRevision.changed_at.asc(),
                      VendorFormatRevision.id.asc())
            .all())
    out: list[RevisionOut] = []
    previous: dict | None = None
    for index, (revision, author, sample) in enumerate(rows, start=1):
        snapshot = revision.snapshot or {}
        out.append(RevisionOut(
            id=revision.id, version=index, action=revision.action, changedBy=author,
            changedAt=(revision.changed_at.strftime("%Y-%m-%d %H:%M")
                       if revision.changed_at else ""),
            note=revision.note,
            sampleName=sample.file_name if sample else None,
            sampleToken=sample.stored_name if sample else None,
            changes=_diff(previous, snapshot)))
        previous = snapshot
    out.reverse()   # newest first for display
    return out


# ---------------------------------------------------------------------------
# Try the templates that already exist before building a new one
# ---------------------------------------------------------------------------

class TryExistingRequest(BaseModel):
    vendor_id: int
    file_token: str
    site: str = ""
    # The wizard's detected draft. Another vendor's template is judged against
    # what it reads; sent so the file is not detected twice (漢磊's workbook
    # takes over a minute). Detected here when absent.
    template: Optional[dict] = None


def _site_of(user: User, site: str) -> str | None:
    return (site or None) if can_see_all_domains(user) else user.domain


def _own_junk_rate(vendor_code: str, fmt: VendorFormat) -> float | None:
    """Share of stray rows the template reads on its own newest sample, or
    None when that sample cannot be read."""
    from app.models.vendor import VendorFormatSample
    db = object_session(fmt)
    newest = (db.query(VendorFormatSample).filter(VendorFormatSample.vendor_format_id == fmt.id)
              .order_by(VendorFormatSample.id.desc()).first()) if db else None
    path = os.path.join(settings.UPLOAD_DIR, newest.stored_name) if newest else None
    if not path or not os.path.exists(path):
        return None
    try:
        pv = DynamicParser.from_vendor_format(vendor_code, fmt).preview(path)
    except Exception:  # noqa: BLE001
        return None
    return (pv.get("junkRows") or 0) / max(1, pv.get("dataRows") or 0)


@router.post("/try-existing")
def try_existing(req: TryExistingRequest, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    """Templates that already read this sample well - before anyone builds a
    new one.

    Tried: every template of this vendor at any site (無錫's 博盛 template for
    強茂's 博盛 file). Only this vendor's: another vendor's template on the same
    tester (力源 for a 广闳 file) read as the system having mistaken the vendor
    (2026-12-10), so those are not offered here. Each one parses the file for real; a
    candidate has to find wafers of a sensible size, no stray rows, a lot that
    looks like a lot, and close to as many tests as the detection sees.
    """
    from app.dependencies import formats_for_site
    from app.models.vendor import VendorFormatSample
    from app.routers.upload import _affinity, _looks_like_id, _preview_quality
    from app.services.parser.layout_detect import detect_layout

    path = _resolve(req.file_token)
    vendor = db.query(Vendor).filter(Vendor.id == req.vendor_id).first()
    if vendor is None:
        raise HTTPException(404, "找不到廠商")
    site = _site_of(user, req.site)
    ext = os.path.splitext(path)[1].lower()

    draft = req.template
    if draft is None:
        try:
            grid = open_grid(path, sheet_selector=_data_sheet(path))
            det = detect_layout(grid)
            _lot_from_filename(det, os.path.basename(path))
            draft = _template_from(det, grid, os.path.basename(path))
        except Exception:  # noqa: BLE001 - no draft only removes the bar
            draft = None
    expected, det_lot = 0, None
    if draft:
        try:
            dpv = _draft_parser(vendor.code, draft).preview(path)
            expected = len([n for n in dpv.get("paramNames") or [] if n not in (None, "", "None")])
            det_lot = dpv.get("lotId") if _looks_like_id(dpv.get("lotId")) else None
        except Exception:  # noqa: BLE001
            pass

    same_vendor = db.query(VendorFormat).filter(VendorFormat.vendor_id == vendor.id).all()
    others: list = []

    vendors = {v.id: v for v in db.query(Vendor).filter(
        Vendor.id.in_({f.vendor_id for f in same_vendor + others} or {0}))}
    found = []
    for f in same_vendor + others:
        code = vendors[f.vendor_id].code if f.vendor_id in vendors else vendor.code
        try:
            pv = DynamicParser.from_vendor_format(code, f).preview(path)
        except Exception:  # noqa: BLE001 - a template that cannot read it is not a candidate
            continue
        q = _preview_quality(pv, _affinity(f, pv))
        n_params = len([n for n in pv.get("paramNames") or [] if n not in (None, "", "None")])
        rows = pv.get("dataRows") or 0
        if q[0] != 1 or not n_params:
            continue
        junk = pv.get("junkRows") or 0
        # This vendor's own templates were vetted on this vendor's files. Some
        # read a few stray rows by design - Phenitec's repeated header blocks,
        # 大中's summary lines - so the bar is the template's own normal: no
        # more stray rows here than on the sample it was built from. One aimed
        # a row too early reads stray rows it never did, and is not offered.
        # A lot taken from the file name (璟茂, 廣閎) is also how they read.
        if f.vendor_id == vendor.id and junk:
            own = _own_junk_rate(code, f)
            # Its sample gone from disk (無錫's came from another server): a
            # few stray rows are tolerated rather than the template dropped.
            if junk > (2 * own * rows if own is not None else 0.01 * rows):
                continue
        # Another vendor's template has to earn it: the lot the detection
        # reads, next to no stray rows, and about as many tests - or it is not
        # the same layout. (微矽's template reads 廣閎's file, but its lot as "2".)
        if f.vendor_id != vendor.id and not (
                _looks_like_id(pv.get("lotId"))
                and (det_lot is None or str(pv.get("lotId")) == str(det_lot))
                and expected
                and (pv.get("junkRows") or 0) <= 0.01 * rows
                and (not expected or abs(n_params - expected) <= max(1, 0.2 * expected))):
            continue
        own_site = f.domain == site or (f.domain is None and site is None)
        found.append({
            "format_id": f.id, "format_name": f.format_name,
            "vendor_code": code, "vendor_name": vendors[f.vendor_id].name if f.vendor_id in vendors else "",
            "same_vendor": f.vendor_id == vendor.id, "domain": f.domain, "own_site": own_site,
            "wafers": pv.get("wafersDetected"), "rows": pv.get("dataRows"), "params": n_params,
            "lot": pv.get("lotId"), "product": pv.get("productId"),
            "_rank": (f.vendor_id == vendor.id, own_site, q),
        })
    found.sort(key=lambda x: x["_rank"], reverse=True)
    for x in found:
        x.pop("_rank")
    return {"expected_params": expected, "candidates": found[:3]}


class AdoptRequest(BaseModel):
    format_id: int
    vendor_id: int
    file_token: str
    file_name: str | None = None
    site: str = ""


@router.post("/adopt")
def adopt(req: AdoptRequest, db: Session = Depends(get_db),
          user: User = Depends(get_current_user)):
    """Use an existing template for this vendor's file.

    This site's own template of this vendor: the file joins it as a sample.
    Anything else - another site's, or another vendor's that reads the same
    layout - is copied into this site under this vendor; the original is
    untouched and stays its owner's to edit.
    """
    from sqlalchemy import inspect as sa_inspect
    path = _resolve(req.file_token)
    src = db.query(VendorFormat).filter(VendorFormat.id == req.format_id).first()
    vendor = db.query(Vendor).filter(Vendor.id == req.vendor_id).first()
    if src is None or vendor is None:
        raise HTTPException(404, "找不到模板或廠商")
    site = _site_of(user, req.site)
    if src.vendor_id == vendor.id and src.domain == site:
        fmt, copied = src, False
    else:
        skip = {"id", "vendor_id", "domain", "created_at", "updated_at"}
        cols = [c.key for c in sa_inspect(VendorFormat).mapper.column_attrs]
        fmt = VendorFormat(vendor_id=vendor.id, domain=site,
                           **{k: getattr(src, k) for k in cols if k not in skip})
        db.add(fmt)
        db.flush()
        copied = True
    sample = VendorFormatSample(
        vendor_format_id=fmt.id, file_name=req.file_name or os.path.basename(path),
        stored_name=_safe_token(req.file_token), sheet_selector=fmt.sheet_selector,
        uploaded_by=user.id)
    db.add(sample)
    db.flush()
    src_vendor = db.query(Vendor).filter(Vendor.id == src.vendor_id).first()
    note = ("複製自 %s／%s（%s）" % (src_vendor.code if src_vendor else "?", src.format_name,
                                  src.domain or "未分廠")) if copied else "加入樣本：%s" % sample.file_name
    db.add(VendorFormatRevision(vendor_format_id=fmt.id, snapshot=_snapshot(fmt),
                                action="create" if copied else "update",
                                changed_by=user.id, note=note, sample_id=sample.id))
    from app.services import audit
    audit.record(db, user, "adopt_template", "vendor", vendor.id, domain=site,
                 summary="%s 採用現有模板「%s」%s" % (vendor.code, src.format_name, "（複製一份）" if copied else ""),
                 detail={"source": src.id, "format": fmt.id, "copied": copied})
    db.commit()
    return {"format_id": fmt.id, "format_name": fmt.format_name, "sample_id": sample.id,
            "copied": copied, "new_sample": True}


# ---------------------------------------------------------------------------
# Ask the on-premise model about this template
# ---------------------------------------------------------------------------

class AskRequest(BaseModel):
    file_token: str
    template: TemplateDraft
    question: str
    focus: str | None = None          # the field the user is on, when any
    vendor_code: str = ""
    # lot | product | wafer | other - set by the preset buttons; a typed
    # question is classified from its words.
    topic: str | None = None
    lang: str = "zh-TW"


# What a suggestion may change: the template's own fields, nothing else.
_ASK_FIELDS = set(TemplateDraft.model_fields) - {"format_name"}


def _reading(preview: dict) -> dict:
    return {"wafers": preview.get("wafersDetected"), "waferIds": (preview.get("waferIds") or [])[:6],
            "rows": preview.get("dataRows"), "junk": preview.get("junkRows"),
            "lot": preview.get("lotId"), "product": preview.get("productId"),
            "params": len([n for n in preview.get("paramNames") or [] if n not in (None, "", "None")])}


_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._#\-]*")
_TOPIC_WORDS = (("wafer", ("片號", "片号", "wafer")),
                ("lot", ("批號", "批号", "lot")),
                ("product", ("型號", "型号", "product", "device")))


def _ask_topic(question: str, focus: str | None, given: str | None) -> str:
    """Which value the question is about: what the answer must get right."""
    if given in ("lot", "product", "wafer", "other"):
        return given
    q = (question or "").lower()
    for topic, words in _TOPIC_WORDS:
        if any(w in q for w in words):
            return topic
    f = focus or ""
    for topic in ("wafer", "lot", "product"):
        if f.startswith(topic):
            return topic
    return "other"


def _clean_id(value) -> bool:
    return bool(value) and bool(_ID_RE.fullmatch(str(value).strip()))


def _solved(topic: str, reads: dict | None, template: dict) -> bool:
    """Whether this reading answers the question in full - a lot, a product,
    clean wafer numbers. Half an answer is not offered: ",001" as the wafer
    or a lot read from one file only leaves the user more lost than before."""
    if not reads or not (reads.get("rows") or 0):
        return False
    if topic == "lot":
        from app.services.template_check import _is_fixed_string
        return _clean_id(reads.get("lot")) and not _is_fixed_string(template.get("lot_id_filename_pattern"))
    if topic == "product":
        if _clean_id(reads.get("product")):
            return True
        # Chosen at upload, and nothing else set that would read it (and read
        # "-"): 2026-12-10 the model added a file-name rule to a template set
        # to 上傳時選擇, and the old check passed it on the flag alone.
        return bool(template.get("product_at_upload")) and not any(
            template.get(k) for k in ("product_id_cell", "product_id_col", "product_id_label",
                                      "product_id_filename_pattern"))
    if topic == "wafer":
        ids = reads.get("waferIds") or []
        return bool(reads.get("wafers")) and bool(ids) and all(_clean_id(w) for w in ids)
    return True


# What a question about one value may change. Asked about the lot, the
# model's answer may not move the header row: the rest is the detection's,
# and the answer has to agree with it.
_TOPIC_KEYS = {"lot": ("lot_id_",), "product": ("product_",), "wafer": ("wafer_id_",)}


# Tried when wafer numbers come out with a stray mark (",001", "#03 "): the
# number at the end, then the code at the end.
_WAFER_TRIM = (r"(\d+)\s*$", r"([A-Za-z0-9]+)\s*$")


def _repair_wafer(code: str, template: dict, path: str) -> tuple[dict, dict] | None:
    """A wafer pattern that makes the numbers clean, read against the sample."""
    if template.get("wafer_id_source") not in ("column", "cell", "label", "filename"):
        return None
    for pat in _WAFER_TRIM:
        try:
            reads = _reading(_draft_parser(code, {**template, "wafer_id_pattern": pat}).preview(path))
        except Exception:  # noqa: BLE001
            continue
        if _solved("wafer", reads, template):
            return {"wafer_id_pattern": pat}, reads
    return None


# The model is told the screen's names, so its reason reads as an instruction
# a person can follow, not as the template's field names.
_ASK_SYSTEM = (
    "你是半導體 CP 測試資料模板的助手。使用者不懂程式，只看得懂畫面上的名稱。"
    "回答用使用者的語言（%s），一到兩句，說明「為什麼」這樣設，用畫面名稱："
    "片號來源（數據列／固定單元格／標籤旁的值／從文件名取／整份文件＝一片）、標籤文字、只取其中一段、"
    "批號、型號、從檔名取、上傳時選擇、標題列、資料起始列、上下限列、電性起始欄、BIN 欄、"
    "儲存格用 Excel 寫法（例如 B4）。answer 裡絕對不要出現英文欄位名、正規表達式或 JSON。"
    "設定放在 patch，欄位（列、欄從 1 起算）：header_row、data_start_row、upper_limit_row、lower_limit_row、"
    "electrical_start_col、bin_col、wafer_id_source（column|cell|label|filename|single|sheet）、"
    "wafer_id_col、wafer_id_cell、wafer_id_label、wafer_id_pattern、lot_id_cell、lot_id_col、lot_id_label、"
    "lot_id_pattern、lot_id_filename_pattern、product_id_cell、product_id_col、product_id_label、"
    "product_id_pattern、product_id_filename_pattern、product_at_upload（檔案沒有型號時設 true）。"
    "儲存格值寫成 \"列,欄\"；pattern 是 Python 正規表達式，第一個群組取出值；"
    "*_filename_pattern 套用在不含副檔名的檔名。"
    "批號每批不同：pattern 不可寫死這個檔的批號文字，要寫成規則（例如 ^(.+?)-\\d{1,3}$）。"
    "只回答跟這份 CP 檔案或模板設定有關的問題；其他問題（閒聊、一般知識、寫程式、別的系統功能等）"
    "一律 related 給 false、answer 給空字串、patch 給 null。"
    "只回 JSON：{\"related\": true 或 false, \"answer\": \"給使用者的說明\", \"patch\": {欄位: 值} 或 null}。"
    "沒有把握就 patch 給 null。")


# Said instead of answering a question that is not about the template
# (2026-12-10: the helper answers template questions and nothing else).
_OFF_TOPIC = {
    "zh-TW": "我只能回答這份模板的設定問題（例如批號、型號、片號要從哪裡取）。",
    "zh-CN": "我只能回答这份模板的设置问题（例如批号、型号、片号要从哪里取）。",
    "en": "I can only answer questions about this template's settings (where the lot, product or wafer number comes from).",
}


@router.post("/ask")
def ask_ai(req: AskRequest, user: User = Depends(get_current_user)):
    """A question about this template, answered by the on-premise model.

    Nobody writes a regex, and a field's help text is not read. The user asks
    in their own words - "批號要從哪裡取？" - and gets either a complete answer
    or a plain "no": a suggestion is read against the sample and offered only
    when the value asked about comes out right (`complete`). Anything less -
    a partial hint, a lot read from this file only - left people more lost
    than no answer (2026-12-10), so the screen then shows the manual steps
    for that value instead. The steps themselves are written by the screen
    from the verified settings, not by the model.
    """
    import json as _json
    from app.services.parser import ai_layout
    from app.services.template_check import _is_fixed_string
    path = _resolve(req.file_token)
    draft = {k: v for k, v in req.template.model_dump().items() if v is not None}
    code = req.vendor_code or "X"
    topic = _ask_topic(req.question, req.focus, req.topic)
    try:
        now = _reading(_draft_parser(code, draft).preview(path))
    except Exception:  # noqa: BLE001
        now = {}
    out = {"topic": topic, "now": now, "nowOk": _solved(topic, now, draft),
           "answer": "", "patch": None, "reads": None, "complete": False, "offTopic": False}
    # Asked about something the detection already settled: the answer is the
    # detection's - what is set and what it reads - and the model is not asked
    # for another opinion. Only an empty or red value goes to the model
    # (2026-12-10: it proposed the file name for a 型號 set to 上傳時選擇).
    if topic in _TOPIC_KEYS and out["nowOk"]:
        out["complete"] = True
        return out
    if not ai_layout.is_configured():
        out["answer"] = "本地 AI 目前沒有啟用，請聯絡系統管理員。"
        return out
    grid = open_grid(path, sheet_selector=draft.get("sheet_selector") or None)
    lang = {"zh-CN": "簡體中文", "en": "English"}.get(req.lang, "繁體中文")
    user_msg = (
        "檔名：%s\n目前模板：%s\n目前讀出：%s\n使用者正在看的欄位：%s\n\n檔案前幾列：\n%s\n\n使用者的問題：%s"
        % (os.path.basename(path), _json.dumps(draft, ensure_ascii=False, default=str),
           _json.dumps(now, ensure_ascii=False), req.focus or "-", ai_layout.grid_excerpt(grid),
           req.question.strip()[:500]))
    reply = ai_layout._ask(settings.LLM_DETECT_MODEL, _ASK_SYSTEM % lang, user_msg,
                           feature="layout_ask", user_id=user.id) or {}
    if reply.get("related") is False:
        out.update(answer=_OFF_TOPIC.get(req.lang, _OFF_TOPIC["zh-TW"]), offTopic=True)
        return out
    # The model now and then emits a broken character mid-word; drop it.
    answer = str(reply.get("answer") or "").replace("�", "")[:600]
    patch = reply.get("patch") if isinstance(reply.get("patch"), dict) else {}
    patch = {k: v for k, v in patch.items() if k in _ASK_FIELDS}
    if topic in _TOPIC_KEYS:
        patch = {k: v for k, v in patch.items() if k.startswith(_TOPIC_KEYS[topic])}
    else:
        # A free question may fill what is empty, never overwrite a value the
        # detection set.
        patch = {k: v for k, v in patch.items() if draft.get(k) in (None, "", False)}
    for k in [k for k in patch if k.endswith("_pattern") and patch[k]]:
        try:
            re.compile(str(patch[k]))
        except re.error:
            patch.pop(k)
    # The model copies this file's lot into the rule ("SPC0176N-FT02014"),
    # which reads this file and no later lot. Swap in the rule-based
    # "before the wafer number" when the name has one, else drop it.
    if _is_fixed_string(patch.get("lot_id_filename_pattern")):
        rule = next((o.fields["lot_id_filename_pattern"]
                     for o in infer_from_filename(os.path.basename(path), "lot")), None)
        if rule:
            patch["lot_id_filename_pattern"] = rule
        else:
            patch.pop("lot_id_filename_pattern")
    reads = None
    if patch:
        try:
            reads = _reading(_draft_parser(code, {**draft, **patch}).preview(path))
        except Exception:  # noqa: BLE001 - a suggestion that cannot read is not offered
            patch, reads = {}, None
    # The system fixes what it can check by itself: wafer numbers with a stray
    # mark get the trimming pattern, whether or not the model thought of it.
    if topic == "wafer" and not _solved("wafer", reads or now, {**draft, **patch}):
        fixed = _repair_wafer(code, {**draft, **patch}, path)
        if fixed:
            patch = {**patch, **fixed[0]}
            reads = fixed[1]
    # Nothing the detection read right may read worse after it.
    kept = all(_solved(tp, reads, {**draft, **patch}) for tp in _TOPIC_KEYS
               if _solved(tp, now, draft)) if patch else False
    if patch and kept and _solved(topic, reads, {**draft, **patch}):
        out.update(patch=patch, reads=reads, complete=True, answer=answer)
    elif out["nowOk"]:
        # Already reads right. A suggestion that did not was dropped above, and
        # so is the model's text about it: "沒有找到" over a template that
        # already read HAUM88 (2026-12-10) was the wrong answer.
        out.update(complete=True, answer=answer if not reply.get("patch") else "")
    # Otherwise: not complete - the screen shows the manual steps, and the
    # model's partial reasoning is not shown at all.
    return out
