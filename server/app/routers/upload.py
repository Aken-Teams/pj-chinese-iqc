import os
import re
import shutil
from typing import List

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.config import settings
from app.services.wafer_part import same_chip
from app.dependencies import (
    get_db, get_current_user, get_optional_user, can_see_all_domains,
    scope_formats_by_domain,
)
from app.models.user import User
from app.models.vendor import Vendor, VendorFormat, VendorFormatSample
from app.models.product import Product
from app.models.lot import Lot
from app.models.wafer import Wafer
from app.models.die_data import DieData, ElectricalValue
from app.models.spec import CpSpec
from app.schemas.upload import UploadPreview, UploadConfirmRequest
from app.services import audit
from app.services.parser.dynamic_parser import DynamicParser
from app.services.parser.grid import is_supported

router = APIRouter(prefix="/api/upload", tags=["upload"])

_ERR = {
    "zh-TW": {
        "cannot_detect": "無法識別檔案格式，請先選擇廠商再上傳",
        "no_site": "請先選擇要上傳到哪一個廠區。未指定廠區的批次，各廠區使用者都看不到。",
        "xls_not_supported": "此 .xls 檔案無法讀取，可能已損毀或受密碼保護；請用 Excel 另存後再上傳",
        "parse_failed": "檔案解析失敗：{detail}",
        "no_format_config": "廠商 {vendor} 尚未設定格式模板，請先至「廠商管理」設定後再上傳",
        "format_other_site": "廠商 {vendor} 的格式模板目前掛在{sites}，本廠區無法使用。請至「廠商管理」將模板加掛本廠區後再上傳。",
        "detect_other_site": "此檔案比對到的是{sites}的格式模板（{vendor}），本廠區無法使用。請至「廠商管理」將模板加掛本廠區，或改選本廠區已設定的廠商。",
        "unsupported_format": "不支援此檔案格式，請上傳 .xlsx、.xlsm、.xls、.csv、.txt 或 .dbf 格式",
        "product_vendor_mismatch": "產品 {code} 已屬於廠商 {existing}，無法以 {new} 匯入。請確認廠商選擇，或先在「審核規則」刪除衝突的產品規則。",
        "product_choice_mismatch": "檔案裡的型號是 {file}，與選擇的型號 {chosen} 不一致。請確認型號，或清空型號欄位改用檔案裡的型號。",
        "product_choice_invalid": "型號「{chosen}」格式不正確，請重新選擇。",
        "product_required": "這份模板的型號要在上傳時選擇（檔案裡沒有型號），請先選擇型號再上傳。",
        "vendor_disabled": "廠商「{vendor}」在本廠區已停用，無法上傳新的 CP。請到「廠商管理」重新啟用。",
        "no_lot_id": "檔案 {file} 以格式模板「{template}」讀不到批號，無法匯入。請至「廠商管理」確認該模板的批號設定（批號儲存格／標籤／檔名規則）是否對得上這個檔案。",
    },
    "zh-CN": {
        "cannot_detect": "无法识别文件格式，请先选择厂商再上传",
        "no_site": "请先选择要上传到哪一个厂区。未指定厂区的批次，各厂区用户都看不到。",
        "xls_not_supported": "此 .xls 文件无法读取，可能已损坏或受密码保护；请用 Excel 另存后再上传",
        "parse_failed": "文件解析失败：{detail}",
        "no_format_config": "厂商 {vendor} 尚未设定格式模板，请先至「厂商管理」设定后再上传",
        "format_other_site": "厂商 {vendor} 的格式模板目前挂在{sites}，本厂区无法使用。请至「厂商管理」将模板加挂本厂区后再上传。",
        "detect_other_site": "此文件比对到的是{sites}的格式模板（{vendor}），本厂区无法使用。请至「厂商管理」将模板加挂本厂区，或改选本厂区已设定的厂商。",
        "unsupported_format": "不支持此文件格式，请上传 .xlsx、.xlsm、.xls、.csv、.txt 或 .dbf 格式",
        "product_vendor_mismatch": "产品 {code} 已属于厂商 {existing}，无法以 {new} 导入。请确认厂商选择，或先在\"审核规则\"删除冲突的产品规则。",
        "product_choice_mismatch": "文件里的型号是 {file}，与选择的型号 {chosen} 不一致。请确认型号，或清空型号栏位改用文件里的型号。",
        "product_choice_invalid": "型号「{chosen}」格式不正确，请重新选择。",
        "product_required": "这份模板的型号要在上传时选择（文件里没有型号），请先选择型号再上传。",
        "vendor_disabled": "厂商「{vendor}」在本厂区已停用，无法上传新的 CP。请到「厂商管理」重新启用。",
        "no_lot_id": "文件 {file} 以格式模板「{template}」读不到批号，无法导入。请至「厂商管理」确认该模板的批号设定（批号储存格／标签／文件名规则）是否对得上这个文件。",
    },
    "en": {
        "cannot_detect": "Cannot detect file format. Please select a vendor and try again.",
        "no_site": "Choose a site to upload into. Lots with no site are invisible to every site user.",
        "xls_not_supported": "This .xls file could not be read; it may be corrupt or password-protected.",
        "parse_failed": "Failed to parse file: {detail}",
        "no_format_config": "Vendor {vendor} has no format configured. Please set it up in Vendor Management first.",
        "format_other_site": "Vendor {vendor}'s format templates belong to {sites} and are not available to this site. Add the template to your site in Vendor Management first.",
        "detect_other_site": "This file matches a {sites} format template ({vendor}), which this site cannot use. Add the template to your site in Vendor Management, or pick a vendor configured for this site.",
        "unsupported_format": "Unsupported file format. Please upload .xlsx, .xlsm, .xls, .csv, .txt or .dbf files.",
        "product_vendor_mismatch": "Product {code} already belongs to vendor {existing}, cannot import as {new}. Please verify the vendor selection, or remove the conflicting product rules first.",
        "product_choice_mismatch": "The file says product {file}, but {chosen} was chosen. Check the product, or clear the field to use the file's.",
        "product_choice_invalid": "Product \"{chosen}\" is not a valid product code; please choose again.",
        "product_required": "This template takes the product at upload (the file names none). Choose a product, then upload.",
        "vendor_disabled": "Vendor \"{vendor}\" is switched off at this site; new CP files cannot be uploaded. Switch it back on in Vendor Management.",
        "no_lot_id": "No lot number could be read from {file} using format template \"{template}\". Check that template's lot-number settings (cell / label / file-name pattern) in Vendor Management.",
    },
}


def _safe_name(name: str) -> str:
    """Reduce an uploaded name to a bare, safe file name.

    A multipart part can carry any string as its filename, including "../..",
    which os.path.join would happily follow out of the upload directory.
    """
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    base = re.sub(r'[<>:"|?*\x00-\x1f]', "_", base)
    base = base.lstrip(".") or "upload"
    return base[:180]


def _save_upload(file: UploadFile) -> str:
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    file_path = os.path.join(settings.UPLOAD_DIR, _safe_name(file.filename))
    with open(file_path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    return file_path


def _check_supported(original_name: str, err: dict) -> None:
    """Reject file types the parser cannot read.

    No format conversion happens any more: the parser's grid layer reads
    .xlsx/.xlsm/.xls/.csv/.txt directly, so CSV and XLS uploads are no longer
    rewritten into a temporary .xlsx first. That round-trip lost cell types and
    could not represent the tab-delimited .txt dumps two 無錫 vendors ship.
    """
    if not is_supported(original_name or ""):
        raise HTTPException(400, err.get("unsupported_format", "Unsupported format"))


def _refuse_disabled(db: Session, vendor_obj, site: str | None, err: dict) -> None:
    """A vendor switched off at this site takes no new uploads (2026-12-10)."""
    from app.services.vendor_status import is_disabled
    if vendor_obj is not None and is_disabled(db, vendor_obj.id, site):
        raise HTTPException(400, err["vendor_disabled"].format(vendor=vendor_obj.name or vendor_obj.code))


def _build_vendor_parser(vendor: str, actual_path: str, err: dict, db: Session, user=None,
                         site: str | None = None) -> DynamicParser:
    """Build a parser for an explicitly chosen vendor, picking the best of that
    vendor's templates. Only the uploader's own site templates are considered
    (no cross-site mix)."""
    vendor_obj = db.query(Vendor).filter(Vendor.code == vendor).first()
    if not vendor_obj:
        raise HTTPException(400, err["no_format_config"].format(vendor=vendor))
    _refuse_disabled(db, vendor_obj, site, err)

    fmts = scope_formats_by_domain(
        db.query(VendorFormat).filter(VendorFormat.vendor_id == vendor_obj.id), user
    ).all()
    if not fmts:
        raise HTTPException(
            400,
            _no_format_message(err, vendor, db, user, vendor_obj),
        )

    return _best_format_parser(vendor, fmts, actual_path)


def _product_vendor(db: Session, product_code: str | None, domain: str | None):
    """The vendor a site's existing 型號 belongs to, if any."""
    if not product_code or not domain:
        return None
    product = (db.query(Product)
               .filter(Product.product_code == product_code, Product.domain == domain)
               .first())
    if product is None or product.vendor_id is None:
        return None
    return db.query(Vendor).filter(Vendor.id == product.vendor_id).first()


def _preview_quality(pv: dict, affinity: float = 0.0) -> tuple:
    """Rank one template's reading of a file, best first when sorted descending.

    Row count alone is not evidence of a match. Every template walks the same
    sheet, so a wrong one still counts roughly the same number of non-blank
    rows -- 東部高科's file scored 5,556 rows under XRW's template versus 5,550
    under its own, and XRW won by six rows while extracting no parameters, no
    lot and a product id of "PROBE CARD ID:" (a stray label, not a value).

    What actually separates right from wrong is whether the template pulled
    structured data out: parameters and wafers first, identifiers next, and
    only then row count as a tie-break.
    """
    # A blank header reads as "None" names: no parameters were found.
    n_params = len([n for n in pv.get("paramNames") or []
                    if n is not None and str(n).strip() not in ("", "None")])
    n_wafers = pv.get("wafersDetected") or 0
    rows = pv.get("dataRows") or 0
    # 大中's template read on 璟茂's .dbf made 1702 "wafers" of 1702 rows - a
    # measurement taken for the wafer id. Real wafers hold many dies.
    wafers_ok = n_wafers > 0 and rows >= n_wafers * 20
    names = {str(n).strip().lower() for n in (pv.get("paramNames") or [])}
    product = pv.get("productId")
    product_ok = _looks_like_id(product) and str(product).strip().lower() not in names
    return (
        1 if (n_params > 0 and wafers_ok) else 0,   # read both -> real match
        # Same-vendor evidence: this file's parameters against the ones the
        # template read from its own sample. 元隆 and 绿星 share a layout; only
        # the names tell whose file it is.
        round(affinity, 2),
        1 if n_params > 0 else 0,
        1 if wafers_ok else 0,
        1 if _looks_like_id(pv.get("lotId")) else 0,
        1 if product_ok else 0,
        # Fewer non-die rows beats more rows: a template aimed one row too high
        # reads a separator line as data and would otherwise win on row count.
        -(pv.get("junkRows") or 0),
        pv.get("dataRows", 0),
    )


def _reads_as_well(chosen: dict, other: dict) -> bool:
    """The chosen template reads this file as completely as another one: a real
    match, the same tests, the same wafers and the same lot."""
    def names(pv):
        return [str(n).strip() for n in pv.get("paramNames") or []
                if n is not None and str(n).strip() not in ("", "None")]
    return (_preview_quality(chosen)[0] == 1
            and len(names(chosen)) >= len(names(other))
            and (chosen.get("wafersDetected") or 0) == (other.get("wafersDetected") or 0)
            and str(chosen.get("lotId") or "") == str(other.get("lotId") or ""))


def _looks_like_id(value) -> bool:
    """True for something that reads as a lot/product code rather than a label
    that leaked out of a neighbouring cell (e.g. "PROBE CARD ID:")."""
    if not value:
        return False
    text = str(value).strip()
    # A reading, not a code: "291.7712", "0.0" (a template aimed at the dies).
    if re.fullmatch(r"-?\d*\.\d+(e[-+]?\d+)?", text, re.I):
        return False
    return bool(text) and ":" not in text and len(text) <= 40


_SAMPLE_PARAMS: dict = {}


def _sample_params(fmt) -> set:
    """Parameter names the template reads from its own newest sample. Cached."""
    from sqlalchemy.orm import object_session
    if getattr(fmt, "id", None) is None:
        return set()   # not a saved template (a draft, or a test stand-in)
    key = (fmt.id, str(getattr(fmt, "updated_at", "")))
    if key in _SAMPLE_PARAMS:
        return _SAMPLE_PARAMS[key]
    names: set = set()
    try:
        db = object_session(fmt)
    except Exception:  # noqa: BLE001 - not a mapped object
        db = None
    sample = (db.query(VendorFormatSample)
              .filter(VendorFormatSample.vendor_format_id == fmt.id)
              .order_by(VendorFormatSample.id.desc()).first()) if db else None
    if sample:
        path = os.path.join(settings.UPLOAD_DIR, sample.stored_name)
        if os.path.exists(path):
            try:
                pv = DynamicParser.from_vendor_format("X", fmt).preview(path)
                names = {str(n).strip().lower() for n in pv.get("paramNames") or []}
            except Exception:  # noqa: BLE001
                names = set()
    _SAMPLE_PARAMS[key] = names
    return names


def _affinity(fmt, pv: dict) -> float:
    """Overlap of this file's parameter names with the template's sample's."""
    mine = {str(n).strip().lower() for n in pv.get("paramNames") or []}
    theirs = _sample_params(fmt)
    if not mine or not theirs:
        return 0.0
    return len(mine & theirs) / len(mine | theirs)


def _best_format_parser(vendor_code: str, fmts: list, file_path: str) -> DynamicParser:
    """Pick the template that reads `file_path` best, ranked by _preview_quality.

    This used to be decided on row count alone, in two separate copies (the
    explicit-vendor preview and the confirm step), while auto-detection ranked
    on _preview_quality. That split is what 無錫 hit: choosing 東部高科 by hand
    landed on whichever DBH template read the most rows, which was not the one
    carrying the 型號/批號 metadata cells, so the file imported as
    "DBH_default" with a blank lot. One ranking now serves all three paths.
    """
    if len(fmts) == 1:
        return DynamicParser.from_vendor_format(vendor_code, fmts[0])

    best_parser, best_score = None, None
    for fmt in fmts:
        parser = DynamicParser.from_vendor_format(vendor_code, fmt)
        try:
            pv = parser.preview(file_path)
        except Exception:
            continue
        if pv.get("dataRows", 0) <= 0:
            continue
        score = _preview_quality(pv, _affinity(fmt, pv))
        if best_score is None or score > best_score:
            best_parser, best_score = parser, score

    # Nothing read a single row: fall back to the first template so the caller
    # reports a parse failure on a real attempt rather than a missing parser.
    return best_parser or DynamicParser.from_vendor_format(vendor_code, fmts[0])


def _clean_id(value) -> str | None:
    """The value when it reads as a real identifier, None when it is a label or
    a stray cell that leaked in from a misaimed template."""
    return str(value).strip() if _looks_like_id(value) else None


def _site_names(domains) -> str:
    """Readable site names for a set of domain codes, for an error message."""
    from app.services.ad_auth import AD_DOMAINS
    labels = {d["code"]: d["name"] for d in AD_DOMAINS}
    names = sorted({labels.get(d, d) for d in domains if d})
    return "、".join(names) if names else "其他廠區"


def _out_of_scope_formats(db: Session, user, vendor_obj=None) -> list:
    """Other sites' templates — the ones this site may not use but another
    site may. Empty for an admin, who may use every template.

    Unassigned templates are out of scope too, but they belong to no site,
    and naming them would tell the user to look for one at "其他廠區"."""
    q = db.query(VendorFormat)
    if vendor_obj is not None:
        q = q.filter(VendorFormat.vendor_id == vendor_obj.id)
    in_scope = {f.id for f in scope_formats_by_domain(q, user).all()}
    return [f for f in q.all() if f.id not in in_scope and f.domain]


def _no_format_message(err: dict, vendor: str, db: Session, user, vendor_obj) -> str:
    """Why this vendor has no usable template.

    "尚未設定格式模板" is wrong — and sends the user off to build a duplicate —
    when the template exists but is tagged to another 廠區. 無錫 hit exactly
    this: 東部高科's PJ0120N600G1 template was filed under 徐州, and the upload
    simply behaved as if no template existed.
    """
    others = _out_of_scope_formats(db, user, vendor_obj)
    if others:
        return err["format_other_site"].format(
            vendor=vendor, sites=_site_names(f.domain for f in others)
        )
    return err["no_format_config"].format(vendor=vendor)


def _cross_site_detect(file_path: str, db: Session, user) -> tuple[str, str] | None:
    """When nothing in this site matched, find whether another site's template
    reads the file. Returns (vendor_code, site_names) or None.

    Only ever reached on the failure path, so probing the out-of-scope
    templates costs nothing in the normal case.
    """
    candidates = _out_of_scope_formats(db, user)
    if not candidates:
        return None
    vendor_codes = {
        v.id: v.code for v in db.query(Vendor).all()
    }
    best, best_score = None, None
    for fmt in candidates:
        code = vendor_codes.get(fmt.vendor_id)
        if not code:
            continue
        try:
            pv = DynamicParser.from_vendor_format(code, fmt).preview(file_path)
        except Exception:
            continue
        if pv.get("dataRows", 0) <= 0:
            continue
        score = _preview_quality(pv, _affinity(fmt, pv))
        if best_score is None or score > best_score:
            best, best_score = (code, fmt.domain), score
    if not best:
        return None
    return best[0], _site_names([best[1]])


def _detect_best_across_vendors(actual_path: str, db: Session, user=None,
                                site: str | None = None) -> tuple[str | None, DynamicParser | None, int]:
    """Probe every vendor's every format template against the file and return
    the (vendor_code, parser, data_rows) of the best reading. Only the
    uploader's own site templates are tried, so one site's template never
    detects another site's file. Ranking is by _preview_quality, not row count.
    """
    from app.services.vendor_status import disabled_vendor_ids
    off = disabled_vendor_ids(db, site)
    best_vendor, best_parser, best_rows = None, None, 0
    best_score: tuple | None = None
    for v in db.query(Vendor).all():
        if v.id in off:          # switched off here: never the detected vendor
            continue
        fmts = scope_formats_by_domain(
            db.query(VendorFormat).filter(VendorFormat.vendor_id == v.id), user
        ).all()
        for fmt in fmts:
            parser = DynamicParser.from_vendor_format(v.code, fmt)
            try:
                pv = parser.preview(actual_path)
            except Exception:
                continue
            rows = pv.get("dataRows", 0)
            if rows <= 0:
                continue
            score = _preview_quality(pv, _affinity(fmt, pv))
            if best_score is None or score > best_score:
                best_vendor, best_parser, best_rows, best_score = v.code, parser, rows, score
    return best_vendor, best_parser, best_rows


def _cannot_detect_message(err: dict, file_path: str, db: Session, user) -> str:
    """"Cannot detect" is a dead end when the matching template merely belongs
    to another 廠區. Say which site has it, so the fix is one setting away
    instead of a rebuilt template."""
    hit = _cross_site_detect(file_path, db, user)
    if hit:
        vendor_code, sites = hit
        return err["detect_other_site"].format(vendor=vendor_code, sites=sites)
    return err["cannot_detect"]


def _resolve_parser(file_path: str, original_name: str, vendor: str, err: dict, db: Session = None, user=None,
                    site: str | None = None):
    """Return (parser_instance, path_to_use).

    When a vendor is given it is used (probing its own templates); when it is
    blank the file is auto-detected across the uploader's site templates.
    """
    _check_supported(original_name, err)
    actual_path = file_path
    if not db:
        raise HTTPException(500, "Database session not available")

    if vendor:
        return _build_vendor_parser(vendor, actual_path, err, db, user, site), actual_path

    _, parser, _ = _detect_best_across_vendors(actual_path, db, user, site)
    if not parser:
        raise HTTPException(400, _cannot_detect_message(err, actual_path, db, user))
    return parser, actual_path


def _upload_domain(user: User, site: str, err: dict) -> str | None:
    """Which 廠區 this upload belongs to.

    A site user's own, always. An admin has none of their own, and letting that
    through wrote lots and products with a null 廠區 — which is not "shared":
    scope_lots_by_domain and scope_products_by_domain both match on equality,
    so those rows are invisible to every site user and only an admin can see
    them. 無錫 and 徐州 were given admin accounts before sites existed, so this
    is where their early data went.
    """
    if not can_see_all_domains(user):
        return user.domain
    if not site:
        raise HTTPException(400, err["no_site"])
    return site


# Everything that points at a wafer, in the order the foreign keys allow.
#
# This was db.delete(wafer), which went wrong twice. The ORM cascade loaded
# every die and every electrical value into the session to delete them one at a
# time, so re-uploading 捷捷微's 13-wafer, 2,639-die file spent minutes on
# round trips. And the cascade only covers the two relationships declared on the
# model, so the three tables that are not — an AI summary, an anomaly, an SPC
# point written for that wafer — left the foreign key in place and the whole
# re-upload failed with 1451 after the user had already waited.
_WAFER_CHILDREN = ("review_results", "review_group_results", "spc_data_points",
                   "ai_anomalies", "ai_review_summaries")


def _purge_wafer(db: Session, wafer_id: int) -> None:
    """Remove a wafer and everything recorded about it, in bulk."""
    db.flush()      # so nothing pending is written after these deletes
    db.execute(text("""
        DELETE ev FROM electrical_values ev
        JOIN die_data d ON ev.die_id = d.id
        WHERE d.wafer_id = :w
    """), {"w": wafer_id})
    db.execute(text("DELETE FROM die_data WHERE wafer_id = :w"), {"w": wafer_id})
    for table in _WAFER_CHILDREN:
        db.execute(text("DELETE FROM %s WHERE wafer_id = :w" % table), {"w": wafer_id})
    db.execute(text("DELETE FROM wafers WHERE id = :w"), {"w": wafer_id})


def _chip_product(db: Session, domain: str | None, file_product, wafer_parts) -> str | None:
    """The site's 型號 for the chip the file names, when the file's own
    product name is not one of the site's.

    茂矽 writes its own product name (P40PJ009N60053) and 強茂's chip number
    beside it (WAF009287_OP); 強茂 file their rules under the chip model the
    ERP 用料表 gives (MSMFB012060CB0). Filed under the vendor's name, the lot
    met none of its rules. A product the site already has keeps winning, and
    a site without chip numbers (徐州, 無錫) is never touched.
    """
    from app.models.erp_bom import ErpBomItem
    from app.services.erp_bom import chip_model
    if not domain:
        return None
    name = _clean_id(file_product)
    if name and db.query(Product.id).filter(Product.product_code == name,
                                            Product.domain == domain).first():
        return None
    if not wafer_parts:
        # No chip number in the file: the vendor's model may still be the
        # ERP chip model written without its plating mark - 晶新微's program
        # says BZX84C6V2, the 用料表 BZX84C6V2(Sn)-K. Taken only when exactly
        # one chip model fits.
        if not name or len(name) < 4:
            return None
        rows = (db.query(ErpBomItem.wafer_type)
                .filter(ErpBomItem.domain == domain,
                        (ErpBomItem.wafer_type == name) | (ErpBomItem.wafer_type == name + "-K")
                        | ErpBomItem.wafer_type.like(name + "(%"))
                .distinct().all())
        models = {chip_model(r[0]) for r in rows if chip_model(r[0])}
        return models.pop() if len(models) == 1 else None
    for waf in wafer_parts:
        p = (db.query(Product.product_code)
             .filter(same_chip(Product.wafer_part_no, waf), Product.domain == domain).first())
        if p:
            return p[0]
        row = (db.query(ErpBomItem.wafer_type)
               .filter(ErpBomItem.domain == domain, same_chip(ErpBomItem.wafer_part_no, waf)).first())
        if row and chip_model(row[0]):
            return chip_model(row[0])
    return None


def _wafer_part_for(db: Session, domain: str | None, product_code: str | None,
                    file_name: str | None) -> tuple[str | None, str | None]:
    """(WAF number, 型號 it points to) for the upload preview.

    With a 型號: its chip number - the product's own, else the ERP 用料表's
    line for that chip model. Without one: a WAF number in the file name, and
    the 型號 it belongs to (a product carrying it, else the ERP chip model).
    """
    from app.models.erp_bom import ErpBomItem
    from app.services.erp_bom import chip_model
    from app.services.wafer_part import canonical, find_all

    if product_code:
        p = (db.query(Product)
             .filter(Product.product_code == product_code, Product.domain == domain).first())
        if p is not None and p.wafer_part_no:
            return p.wafer_part_no, None
        row = (db.query(ErpBomItem.wafer_part_no)
               .filter(ErpBomItem.domain == domain,
                       ErpBomItem.wafer_type.in_([product_code, product_code + "-K"])).first())
        return (row[0] if row else None), None
    found = find_all(file_name or "")
    if not found:
        return _erp_model_from_name(db, domain, file_name)
    waf = canonical(found[0])
    p = (db.query(Product)
         .filter(same_chip(Product.wafer_part_no, waf), Product.domain == domain).first())
    if p is not None:
        return waf, p.product_code
    row = (db.query(ErpBomItem.wafer_type)
           .filter(ErpBomItem.domain == domain, same_chip(ErpBomItem.wafer_part_no, waf)).first())
    return waf, chip_model(row[0]) if row else None


def _parse_lots(parser, path: str) -> list:
    """Every lot in the file: several when each row names its own (Phenitec
    ships a day's delivery - several lots and models - as one file)."""
    if hasattr(parser, "parse_all"):
        results = [r for r in parser.parse_all(path) if r.wafers]
        if results:
            return results
    return [parser.parse(path)]


def _erp_model_from_name(db: Session, domain: str | None,
                         file_name: str | None) -> tuple[str | None, str | None]:
    """(WAF, 型號) when the file name carries the vendor's own code for a chip
    that the ERP 用料表 writes in brackets: 博盛 names a file
    "PM002A-NDVS-C7-CGNGL0-01.csv", the 用料表 MSG80N040(PM002A-NDVS)-K.
    Taken only when exactly one chip matches."""
    import re as _re
    from app.models.erp_bom import ErpBomItem
    from app.services.erp_bom import chip_model
    stem = os.path.splitext(os.path.basename(file_name or ""))[0].upper()
    if not domain or len(stem) < 6:
        return None, None
    hits: dict[str, str] = {}
    for waf, wtype in (db.query(ErpBomItem.wafer_part_no, ErpBomItem.wafer_type)
                       .filter(ErpBomItem.domain == domain, ErpBomItem.wafer_type.like("%(%)%"))
                       .distinct()):
        m = _re.search(r"\(([^()]{6,})\)", wtype or "")
        if m and m.group(1).upper() in stem:
            model = chip_model(wtype)
            if model:
                hits[model] = waf
    if len(hits) != 1:
        return None, None
    model, waf = next(iter(hits.items()))
    return waf, model


def _current_lot(db: Session, lot_code: str, product_id: int, domain: str | None):
    """The lot a file with this number joins: the latest version of it."""
    return (db.query(Lot)
            .filter(Lot.lot_id == lot_code, Lot.product_id == product_id,
                    Lot.domain == domain, Lot.replaced_by.is_(None))
            .order_by(Lot.id).first())


def _existing_lot(db: Session, product_code: str | None, lot_code: str | None,
                  domain: str | None, wafer_ids) -> dict | None:
    """What the site already holds under this 型號 and lot number, for the
    preview's overwrite-or-keep question. None when the lot is new."""
    if not product_code or not lot_code:
        return None
    product = (db.query(Product)
               .filter(Product.product_code == product_code, Product.domain == domain).first())
    if product is None:
        return None
    lot = _current_lot(db, lot_code, product.id, domain)
    if lot is None:
        return None
    have = sorted(w for (w,) in db.query(Wafer.wafer_id).filter(Wafer.lot_id == lot.id))
    incoming = {str(w) for w in (wafer_ids or [])}
    return {"lotId": lot.id, "version": lot.version or 1, "wafers": len(have),
            "overlap": sorted(set(have) & incoming) if incoming else have,
            "overlapKnown": bool(incoming),
            "confirmed": lot.confirmed_judgement,
            "uploadedAt": lot.upload_time.isoformat() if lot.upload_time else None}


def _choose_product(file_value, chosen: str | None, err: dict) -> str | None:
    """The product code a lot is filed under, given what the file says and what
    the uploader picked.

    广闳 (無錫) ships files that name the lot and wafer but never the product;
    the uploader knows it from the shipping list and now says so at upload. The
    file still wins when it states one, and the two disagreeing is refused:
    filing a lot under the wrong product applies the wrong rules, silently.
    """
    from_file = _clean_id(file_value)
    pick = (chosen or "").strip() or None
    if pick and not _looks_like_id(pick):
        raise HTTPException(400, err["product_choice_invalid"].format(chosen=pick))
    if from_file and pick and from_file.lower() != pick.lower():
        raise HTTPException(400, err["product_choice_mismatch"].format(file=from_file, chosen=pick))
    return from_file or pick


def _require_product(parser, chosen: str | None, err: dict, db: Session | None = None,
                     domain: str | None = None, results=None, file_name: str | None = None) -> None:
    """Refuse an upload through a 「上傳時選擇型號」 template that names none -
    unless the site can tell the 型號 by itself. 強茂's files mostly carry no
    型號, but their WAF number or the vendor code in the file name finds it in
    ERP; making the uploader pick it anyway would be a step back."""
    if not getattr(parser, "PRODUCT_AT_UPLOAD", False) or (chosen or "").strip():
        return
    if db is not None and domain and results:
        found = all(_chip_product(db, domain, r.product_id, getattr(r, "wafer_parts", None))
                    or _erp_model_from_name(db, domain, file_name)[1] for r in results)
        if found:
            return
    raise HTTPException(400, err["product_required"])


def _persist_result(result, db: Session, err: dict | None = None, domain: str | None = None,
                    user=None, file_name: str | None = None,
                    product_code: str | None = None, on_duplicate: str = "overwrite",
                    template: str | None = None) -> dict:
    """Persist parsed CP data to DB, return import summary.

    `on_duplicate` = "keep": when the lot already holds wafers this file
    carries, the upload becomes the lot's next version (a new lot row with the
    same number) and the old one is left as it was, pointing at its
    replacement. Otherwise those wafers are replaced, as before.

    `domain` tags the lot with the uploader's AD site (廠區) so later reads can
    scope data per site. None = unassigned (legacy/admin), admin-only visibility.

    `user` is recorded in the audit log. 無錫's misread template went unnoticed
    partly because nothing said which plant had uploaded a given lot or which
    template read it — both are on the audit row now.
    """
    err = err or _ERR["en"]
    vendor = db.query(Vendor).filter(Vendor.code == result.vendor_code).first()
    if not vendor:
        raise HTTPException(400, f"Vendor {result.vendor_code} not found in database")
    read_with = None   # set when the 型號 files the lot under another vendor

    # Gate the parsed identifiers the same way the preview does. Hiding a bogus
    # product in the preview but writing it anyway would be worse than either
    # alone: it created real products named after stray labels ("End Time:")
    # that then had to be cleaned out of 審核規則 by hand.
    chip = _chip_product(db, domain, result.product_id, getattr(result, "wafer_parts", None))
    if chip:
        result.product_id = chip
    product_code = _choose_product(result.product_id, product_code, err) or ""
    lot_code = _clean_id(result.lot_id)
    if not product_code:
        # The file names no 型號, but its name may carry the vendor's own
        # code for the chip (博盛 "PM002A-NDVS-C7-CGNGL0-01.csv").
        _waf, named = _erp_model_from_name(db, domain, file_name)
        if named:
            product_code = named
    if not product_code:
        product_code = f"{result.vendor_code}_default"

    # A lot with no number cannot be written at all -- lots.lot_id is NOT NULL
    # -- and used to surface as a raw pymysql IntegrityError in the import
    # result, SQL and all. 無錫 hit this when a save cleared the template's lot
    # cell and left only a hard-coded file-name pattern, which matched nothing:
    # the message named neither the template nor the field to go fix.
    if not lot_code:
        raise HTTPException(
            400,
            err["no_lot_id"].format(
                file=file_name or "-",
                template=template or result.vendor_code,
            ),
        )

    # product_code is unique PER SITE — look it up within the uploader's own
    # domain so 無錫's upload uses 無錫's product/specs, never 徐州's.
    product = (
        db.query(Product)
        .filter(Product.product_code == product_code, Product.domain == domain)
        .first()
    )
    if product:
        if product.vendor_id is None:
            # Orphaned product (rules-imported without a vendor) → claim it.
            product.vendor_id = vendor.id
            db.flush()
        elif product.vendor_id != vendor.id:
            existing_vendor = (
                db.query(Vendor).filter(Vendor.id == product.vendor_id).first()
            )
            if existing_vendor is None:
                raise HTTPException(
                    400,
                    err["product_vendor_mismatch"].format(
                        code=product_code, existing=f"id={product.vendor_id}", new=vendor.code),
                )
            # The 型號 already says whose part this is. 無錫's 世界先进, 绿星 and
            # 大中 share one tester format, so a file can read equally well under
            # any of their templates; the template only says how to read it, the
            # product says who supplied it. This used to refuse the upload
            # ("產品已屬於廠商…"), which is what stranded LV-WMP0007A.
            read_with = vendor.code
            vendor = existing_vendor
    else:
        product = Product(product_code=product_code, vendor_id=vendor.id, domain=domain)
        db.add(product)
        db.flush()

    # Several vendors (新潔能, 禾納, 天狼芯) ship one file per wafer, so a single
    # lot arrives as N uploads. Creating a lot per file split one 5-wafer lot
    # into five 1-wafer lots: the picker showed five identical rows and every
    # yield figure was computed over one wafer. Same site + same product + same
    # lot number is the same lot, so later files join the existing one.
    #
    # A lot with no readable number cannot be identified, so it always gets its
    # own row rather than collecting unrelated uploads together.
    lot = _current_lot(db, lot_code, product.id, domain) if lot_code else None

    superseded = None
    if lot is not None and on_duplicate == "keep":
        have = {w for (w,) in db.query(Wafer.wafer_id).filter(Wafer.lot_id == lot.id)}
        if have & {pw.wafer_id for pw in result.wafers}:
            superseded, lot = lot, None

    merged_into_existing = lot is not None
    if lot is None:
        lot = Lot(
            lot_id=lot_code,
            mark_lot_id=result.mark_lot_id,
            product_id=product.id,
            test_program=result.test_program,
            file_name=lot_code,
            status="pending",
            domain=domain,
            test_date=getattr(result, "test_date", None),
            version=((superseded.version or 1) + 1) if superseded is not None else None,
        )
        db.add(lot)
        db.flush()
        if superseded is not None:
            superseded.replaced_by = lot.id

    # A lot assembled from several files spans whatever period they were tested
    # over; the earliest stamp is when that lot's testing began.
    incoming_date = getattr(result, "test_date", None)
    if incoming_date is not None and (lot.test_date is None or incoming_date < lot.test_date):
        lot.test_date = incoming_date

    # Limits are per lot, not per file. Keep the first file's and only fill in
    # parameters the earlier files did not carry - unless this file replaces
    # wafers already on the lot: then it is a corrected reading of the same
    # data, and keeping the old limits kept whatever the first read got wrong
    # (莫迅 L00698: bias settings read as limits stayed after the fix).
    replacing = merged_into_existing and bool(
        {w for (w,) in db.query(Wafer.wafer_id).filter(Wafer.lot_id == lot.id)}
        & {pw.wafer_id for pw in result.wafers})
    known = {s.param_name: s for s in db.query(CpSpec).filter(CpSpec.lot_id == lot.id).all()}
    known_params = set(known)
    for spec in result.cp_specs:
        if spec.param_name in known_params:
            if replacing:
                old = known[spec.param_name]
                old.lower_limit, old.upper_limit, old.unit = (
                    spec.lower_limit, spec.upper_limit, spec.unit)
            continue
        known_params.add(spec.param_name)
        db.add(CpSpec(
            lot_id=lot.id,
            param_name=spec.param_name,
            lower_limit=spec.lower_limit,
            upper_limit=spec.upper_limit,
            unit=spec.unit,
        ))

    # Re-uploading a file already in the lot must not double its dies, so a
    # wafer id already present is replaced rather than added alongside.
    # _purge_wafer does the replacing; see its note for why not db.delete().
    existing_wafers = {
        w.wafer_id: w for w in db.query(Wafer).filter(Wafer.lot_id == lot.id).all()
    }
    added_wafers = 0

    replaced_wafers = 0
    for pw in result.wafers:
        prior = existing_wafers.get(pw.wafer_id)
        if prior is not None:
            prior_id = prior.id
            db.expunge(prior)        # the ORM must not try to delete it again
            _purge_wafer(db, prior_id)
            replaced_wafers += 1
        else:
            added_wafers += 1
        wafer = Wafer(
            lot_id=lot.id,
            wafer_id=pw.wafer_id,
            gross_die=pw.gross_die,
            bin1_count=pw.bin1_count,
            bin1_yield=pw.bin1_count / pw.gross_die if pw.gross_die > 0 else 0,
            cp_step=pw.cp_step,
        )
        db.add(wafer)
        db.flush()

        die_rows = [
            {"wafer_id": wafer.id, "site_no": d.site_no, "bin": d.bin,
             "x_coord": d.x_coord, "y_coord": d.y_coord}
            for d in pw.dies
        ]
        if die_rows:
            db.execute(DieData.__table__.insert(), die_rows)
            db.flush()

        die_ids = [
            r[0] for r in db.execute(
                text("SELECT id FROM die_data WHERE wafer_id = :wid ORDER BY id"),
                {"wid": wafer.id}
            ).fetchall()
        ]

        ev_rows = []
        for die_id, die in zip(die_ids, pw.dies):
            for pname, val in die.electrical.items():
                if val is not None:
                    ev_rows.append({"die_id": die_id, "param_name": pname, "value": val})
        if ev_rows:
            db.execute(ElectricalValue.__table__.insert(), ev_rows)

    # Appending wafers invalidates any review already run on this lot — and so
    # does replacing one, since the judgement on file was reached on die data
    # that is no longer what is stored.
    if merged_into_existing and (added_wafers or replaced_wafers):
        lot.status = "pending"
    # A lot picked up new data just now, so it is recent now. Leaving the
    # original stamp meant a re-upload sank back among lots from months ago:
    # 捷捷微's A670996 was uploaded again and stayed where its September entry
    # had been, which reads as the upload not having happened.
    if added_wafers or replaced_wafers:
        lot.upload_time = func.now()

    # Limits for parameters this lot no longer measures. They are left behind
    # when a re-upload reads the file differently from the first import — the
    # HFE grading ladder 捷苯微 writes into eighteen columns was imported as
    # eighteen parameters, and dropping it from the parser alone would have
    # left eighteen sets of band edges on the lot with nothing behind them,
    # still listed on the per-parameter table as though they had been measured.
    db.flush()
    db.execute(text("""
        DELETE FROM cp_specs
        WHERE lot_id = :lot
          AND param_name NOT IN (
            SELECT DISTINCT ev.param_name FROM electrical_values ev
            JOIN die_data d ON ev.die_id = d.id
            JOIN wafers w ON d.wafer_id = w.id
            WHERE w.lot_id = :lot)
    """), {"lot": lot.id})

    db.flush()


    lot_wafers = db.query(Wafer).filter(Wafer.lot_id == lot.id).count()
    audit.record(
        db, user, "merge_upload" if merged_into_existing else "create_upload",
        audit.UPLOAD, lot.id, domain=domain,
        summary="%s / %s %s %d 片（共 %d 片）%s" % (
            vendor.code, product_code, lot.lot_id,
            added_wafers if merged_into_existing else lot_wafers, lot_wafers,
            "（以 %s 模板讀取，依型號歸 %s）" % (read_with, vendor.code) if read_with else ""),
        detail={"fileName": file_name or getattr(result, "file_name", None),
                "vendor": vendor.code, "readWith": read_with, "product": product_code,
                "lotCode": lot.lot_id, "wafersAdded": added_wafers,
                "wafersTotal": lot_wafers, "merged": merged_into_existing,
                "parsedProductId": getattr(result, "product_id", None),
                "parsedLotId": getattr(result, "lot_id", None)},
    )
    db.commit()
    return {
        "success": True,
        "lotId": lot.id,
        "lotCode": lot.lot_id,
        # Which 型號 it was filed under — chosen at upload or read from the file.
        "productCode": product_code,
        # The lot's wafer count, not the file's: after a merge the second
        # number is what the user needs to see.
        "waferCount": lot_wafers,
        "mergedIntoExisting": merged_into_existing,
        # Filed as a new version beside the old lot ("keep").
        "version": lot.version,
        "totalRows": result.total_rows,
        # Echoed back so a batch row can say which supplier the file was read
        # as. With auto-detect on, that is the one thing the uploader cannot
        # tell by looking at the file name.
        "vendor": vendor.code,
        "vendorName": vendor.name,
        # The template's vendor, when the 型號 filed the lot under another.
        "readWith": read_with,
    }


@router.post("/cp-data", response_model=UploadPreview)
async def upload_cp_data(
    file: UploadFile = File(...),
    vendor: str = Form(""),
    lang: str = Form("zh-TW"),
    product: str = Form(""),
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
):
    """Upload CP Excel file and return a preview.

    The file is always auto-detected across all vendors so the UI can tell the
    user which vendor it belongs to. An explicitly chosen `vendor` still wins for
    the parse (so users can override), and `detectedVendor` lets the UI warn when
    the choice doesn't match the file.
    """
    err = _ERR.get(lang, _ERR["zh-TW"])
    file_path = _save_upload(file)

    _check_supported(file.filename, err)
    actual_path = file_path

    # Always detect the best-matching vendor from the uploader's site templates.
    # An administrator previews for no site in particular; confirming names one.
    own_site = getattr(user, "domain", None) if user is not None and not can_see_all_domains(user) else None
    det_vendor, det_parser, det_rows = _detect_best_across_vendors(actual_path, db, user, own_site)

    # Selection wins for the actual parse; fall back to detection when blank.
    if vendor:
        parser = _build_vendor_parser(vendor, actual_path, err, db, user, own_site)
    elif det_parser:
        parser = det_parser
    else:
        raise HTTPException(400, _cannot_detect_message(err, actual_path, db, user))

    try:
        preview = parser.preview(actual_path)
    except Exception as e:
        err_str = str(e)
        if "old .xls" in err_str or "xlrd" in err_str:
            raise HTTPException(400, err["xls_not_supported"])
        raise HTTPException(400, err["parse_failed"].format(detail=err_str))

    # Two vendors on the same tester write the same layout (禾纳 and 新洁能's
    # TXT, 元隆 and 绿星's CSV): either template reads the other's file. When
    # the chosen vendor's reading is as complete as the detected one, the file
    # gives no reason to doubt the choice, so no "switch vendor" warning.
    if vendor and det_vendor and det_vendor != vendor and det_parser is not None:
        try:
            det_pv = det_parser.preview(actual_path)
        except Exception:  # noqa: BLE001
            det_pv = None
        if det_pv is not None and _reads_as_well(preview, det_pv):
            det_vendor = vendor

    # The 型號 decides the vendor when the site already knows it (see
    # _persist_result); say so before confirming, not after.
    owner =_product_vendor(db, _clean_id(preview.get("productId")), getattr(user, "domain", None))
    if owner is not None:
        det_vendor = owner.code
    site_domain = getattr(user, "domain", None)
    chip = _chip_product(db, site_domain, preview.get("productId"), preview.get("waferParts"))
    if chip:
        preview["productId"] = chip
    chosen_product = _choose_product(preview.get("productId"), product, err)
    waf, suggested = _wafer_part_for(db, site_domain, chosen_product, file.filename)
    if not waf and preview.get("waferParts"):
        waf = preview["waferParts"][0]
    existing = _existing_lot(db, chosen_product, _clean_id(preview.get("lotId")),
                             getattr(user, "domain", None), preview.get("waferIds"))

    lot_count = max(1, len(preview.get("rowLots") or []))
    # The template's own gaps, less what this upload settles anyway: a 型號
    # the file, ERP or the WAF number supplies, a lot that was read.
    from app.services.template_check import layout_gaps, site_has_erp
    gaps = layout_gaps(parser.LAYOUT, site_has_erp(db, site_domain)) \
        if getattr(parser, "LAYOUT", None) else []
    if _clean_id(preview.get("productId")) or suggested or chosen_product or waf:
        gaps = [g for g in gaps if g["key"] != "product_id"]
    if _clean_id(preview.get("lotId")):
        gaps = [g for g in gaps if g["key"] != "lot_id"]
    return UploadPreview(
        templateGaps=gaps,
        templateName=getattr(parser, "FORMAT_NAME", None),
        fileName=file.filename,
        wafersDetected=preview.get("lotWafers") if lot_count > 1 and preview.get("lotWafers")
        else preview["wafersDetected"],
        diePerWafer=preview.get("diePerWafer"),
        dataRows=preview["dataRows"],
        format=preview["format"],
        # A template aimed at the wrong cells still returns *something* here: a
        # VIS file read under XRW's template previewed its product as
        # "End Time:" and its lot as a timestamp. _looks_like_id already gates
        # these for ranking; showing them unfiltered claimed a reading the
        # parse had not actually made. Blank is the honest answer.
        # What the lot will be filed under: the file's product, else the one
        # chosen at upload. A disagreement is refused here, before confirming.
        productId=_choose_product(preview.get("productId"), product, err),
        productFromFile=bool(_clean_id(preview.get("productId"))),
        # 「上傳時選擇」 needs a pick only when the site cannot tell by itself
        # (ERP via the WAF number or the vendor code in the file name).
        productRequired=bool(getattr(parser, "PRODUCT_AT_UPLOAD", False))
        and not (suggested or waf or _erp_model_from_name(db, site_domain, file.filename)[1]),
        lotId=_clean_id(preview.get("lotId")),
        paramNames=preview.get("paramNames", []),
        detectedVendor=det_vendor,
        detectedRows=det_rows,
        existingLot=existing,
        waferPartNo=waf,
        suggestedProduct=suggested if not chosen_product else None,
        lotCount=lot_count,
        lots=(preview.get("rowLots") or [])[:50],
    )


@router.post("/confirm")
def confirm_upload(
    req: UploadConfirmRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Parse file fully and persist to database."""
    err = _ERR.get(getattr(req, "lang", None) or "zh-TW", _ERR["zh-TW"])
    domain = _upload_domain(user, getattr(req, "site", "") or "", err)
    file_path = req.file_path
    if not os.path.exists(file_path):
        file_path = os.path.join(settings.UPLOAD_DIR, req.file_path)
    if not os.path.exists(file_path):
        raise HTTPException(400, "File not found")

    # No conversion step: the parser reads every supported extension directly.
    # Use VendorFormat from DB (configured in 廠商管理)
    vendor_code = req.vendor_code
    vendor_obj = db.query(Vendor).filter(Vendor.code == vendor_code).first()
    if not vendor_obj:
        raise HTTPException(400, f"Vendor {vendor_code} not found in database")
    _refuse_disabled(db, vendor_obj, domain, err)

    # Only the uploader's own site templates (matches the preview step).
    fmts = scope_formats_by_domain(
        db.query(VendorFormat).filter(VendorFormat.vendor_id == vendor_obj.id), user
    ).all()
    if not fmts:
        raise HTTPException(
            400, _no_format_message(err, vendor_code, db, user, vendor_obj)
        )

    # Same ranking as the preview step, so confirming imports the file the
    # preview showed rather than whatever template happened to read most rows.
    parser = _best_format_parser(vendor_code, fmts, file_path)
    parser.site = domain       # site-specific reading rules (晶新微 at 岡山)
    results = _parse_lots(parser, file_path)
    typed_lot = _clean_id(getattr(req, "lot_code", None))
    if typed_lot and len(results) == 1:
        results[0].lot_id = typed_lot
    _require_product(parser, req.product_code, err, db, domain, results, os.path.basename(file_path))
    summaries = [_persist_result(r, db, err, domain=domain, user=user,
                                 file_name=os.path.basename(file_path),
                                 product_code=req.product_code if len(results) == 1 else None,
                                 on_duplicate=req.on_duplicate,
                                 template=getattr(parser, "format_name", None))
                 for r in results]
    out = dict(summaries[0])
    if len(summaries) > 1:
        # Phenitec: one file, several lots - each filed on its own.
        out["lots"] = summaries
    return out


@router.post("/batch")
async def batch_upload(
    files: List[UploadFile] = File(...),
    vendor: str = Form(""),
    lang: str = Form("zh-TW"),
    site: str = Form(""),
    product: str = Form(""),
    on_duplicate: str = Form("overwrite"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Upload and auto-import multiple CP Excel files without a preview step."""
    err = _ERR.get(lang, _ERR["zh-TW"])
    domain = _upload_domain(user, site, err)
    results = []

    for file in files:
        entry: dict = {"fileName": file.filename, "success": False, "error": None,
                       "vendor": vendor or None, "vendorName": None}
        try:
            file_path = _save_upload(file)
            parser, actual_path = _resolve_parser(file_path, file.filename, vendor, err, db, user, domain)
            parser.site = domain
            # Set before parsing: a file that fails halfway is still worth
            # labelling, since "which vendor did it think this was" is usually
            # the first question about a failure.
            entry["vendor"] = getattr(parser, "vendor_code", None) or entry["vendor"]
            # Not `results`: that is the per-file list this endpoint returns.
            lots = _parse_lots(parser, actual_path)
            _require_product(parser, product, err, db, domain, lots, file.filename)
            # One product for the whole batch: 無錫 uploads a shipping list's
            # wafers together, and the list names the product once.
            summaries = [_persist_result(r, db, err, domain=domain, user=user,
                                         file_name=file.filename,
                                         product_code=(product or None) if len(lots) == 1 else None,
                                         on_duplicate=on_duplicate,
                                         template=getattr(parser, "format_name", None))
                         for r in lots]
            entry.update(summaries[0])
            if len(summaries) > 1:
                entry["lots"] = summaries
        except HTTPException as exc:
            entry["error"] = exc.detail
        except Exception as exc:
            entry["error"] = str(exc)
        results.append(entry)

    return results
