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
from typing import Optional
import re
import time

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask
from sqlalchemy.orm import Session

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
    }
    return {k: val for k, val in template.items() if val is not None}


@router.post("/detect", response_model=DetectResponse)
async def detect(
    file: Optional[UploadFile] = File(None),
    file_token: str = Form(""),
    use_ai: bool = Form(True),
    verify: bool = Form(False),
    sheet: str = Form(""),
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

    populated = [c for c in detection.fields.values() if c]
    stats = DetectStats(
        ruleFields=sum(1 for c in populated if c.source == "rule"),
        aiFields=sum(1 for c in populated if c.source == "ai"),
        aiCalls=ai_layout.CALL_COUNTER["n"],
        verifyRan=bool(verify),
        elapsedMs=elapsed_ms,
        detectModel=(settings.LLM_DETECT_MODEL.split("/")[-1]
                     if use_ai and ai_layout.is_configured() else None),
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
