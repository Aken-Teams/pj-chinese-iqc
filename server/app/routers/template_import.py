# -*- coding: utf-8 -*-
"""Bring a CP file's own spec limits into 審核規則, read through a template.

徐州 set up vendors and templates and then did not know which rules to write.
The answer was in the file they had just uploaded: a CP sheet carries its own
spec rows, and the template already says which rows those are. Retyping them,
or preparing a separate Excel, is copying a document the system can read.

Started from a template on 廠商管理 — the one place CP files come into the
system. The template is only used to read the file; nothing here changes it.

What it writes, and what it does not:

  * the 型號 is the Product ID in the file, never one typed by a person;
  * only Q1 (CP 上下限). TMTT and 特規 are the customer's own limits and no
    CP file knows them;
  * a rule that already exists is changed only when the person ticks it — a
    differing Q1 may be a limit someone corrected by hand;
  * a measurement already covered under another spelling is skipped, because
    the exact-name rule would take the measurement away from it;
  * one ruleset version for the whole import, so it can be read and restored
    from the history like any other.
"""
from __future__ import annotations

import os
import time
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.dependencies import get_current_user, get_db, scope_formats_by_domain
from app.models.product import Product
from app.models.review import ReviewRule, RuleRevision
from app.models.user import User
from app.models.vendor import Vendor, VendorFormat, VendorFormatSample
from app.routers.format_wizard import _safe_token
from app.routers.rules import _file_revision, _rules_count
from app.routers.upload import _clean_id
from app.services import audit
from app.services.param_resolve import same_measurement
from app.services.parser.dynamic_parser import DynamicParser
from app.services.parser.grid import is_supported

router = APIRouter(prefix="/api/rules/template-import", tags=["rules"])

_PREFIX = "tplimport_"
_STALE_SECONDS = 24 * 3600


class ConfirmRequest(BaseModel):
    format_id: int
    # A file uploaded at preview; null to read the template's own sample.
    file_token: str | None = None
    # Parameter names, as the preview listed them.
    create: list[str] = []
    update: list[str] = []


# ---------------------------------------------------------------------------

def _format(db: Session, format_id: int, user: User) -> VendorFormat:
    fmt = scope_formats_by_domain(
        db.query(VendorFormat).filter(VendorFormat.id == format_id), user
    ).first()
    if not fmt:
        raise HTTPException(404, "找不到模板")
    if not fmt.domain:
        # Its sample belongs to one plant and nothing records which, so there
        # is no saying where the 型號 should be created.
        raise HTTPException(400, "此模板未指定廠區，無法判斷型號屬於哪一廠。請先設定模板廠區。")
    return fmt


def _sample_path(db: Session, fmt: VendorFormat) -> tuple[str, str]:
    sample = (db.query(VendorFormatSample)
              .filter(VendorFormatSample.vendor_format_id == fmt.id)
              .order_by(VendorFormatSample.id.desc()).first())
    if not sample:
        raise HTTPException(400, "這個模板沒有保存樣本檔，請上傳一份 CP 檔。")
    path = os.path.join(settings.UPLOAD_DIR, sample.stored_name)
    if not os.path.exists(path):
        raise HTTPException(400, "模板的樣本檔已不在伺服器上，請上傳一份 CP 檔。")
    return path, sample.file_name


def _token_path(token: str) -> str:
    """The uploaded file a token names — only ever one this module wrote."""
    name = os.path.basename(token or "")
    if name != token or not name.startswith(_PREFIX):
        raise HTTPException(400, "檔案代碼無效，請重新上傳。")
    path = os.path.join(settings.UPLOAD_DIR, name)
    if not os.path.exists(path):
        raise HTTPException(400, "上傳的檔案已過期，請重新上傳。")
    return path


def _prune() -> None:
    """Drop uploads a preview left behind and nobody confirmed."""
    try:
        cutoff = time.time() - _STALE_SECONDS
        for name in os.listdir(settings.UPLOAD_DIR):
            if name.startswith(_PREFIX):
                p = os.path.join(settings.UPLOAD_DIR, name)
                if os.path.getmtime(p) < cutoff:
                    os.remove(p)
    except OSError:
        pass


def _read(db: Session, fmt: VendorFormat, path: str):
    """(product_code, specs) — the file read with the template, unchanged.

    Built the way upload builds it, so the import reads a file exactly as a
    CP upload through this template would."""
    vendor = db.query(Vendor).filter(Vendor.id == fmt.vendor_id).first()
    try:
        result = DynamicParser.from_vendor_format(vendor.code if vendor else "", fmt).parse(path)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "這份檔案用模板「%s」讀取失敗：%s。格式可能不同，請到「打開模板」確認。"
                            % (fmt.format_name or fmt.id, str(e)[:200]))
    code = _clean_id(result.product_id)
    if not code:
        raise HTTPException(400, "這份檔案讀不到型號（Product ID），無法決定規格要帶到哪個型號。"
                                 "請到「打開模板」確認型號來源的設定。")
    specs = [s for s in result.cp_specs if (s.param_name or "").strip()]
    if not specs:
        raise HTTPException(400, "這份檔案用模板「%s」讀不到任何電性項目，格式可能不同，請到「打開模板」確認。"
                            % (fmt.format_name or fmt.id))
    return code, specs


def _same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) < 1e-9


def _classify(specs, rules: list[ReviewRule]) -> list[dict]:
    """Each spec in the file, and what importing it would do."""
    by_name = {r.param_name: r for r in rules}
    taken = list(by_name)
    out = []
    for s in specs:
        name = s.param_name.strip()
        row = {"param_name": name, "lower": s.lower_limit, "upper": s.upper_limit,
               "unit": s.unit, "current_lower": None, "current_upper": None,
               "existing": None}
        rule = by_name.get(name)
        if rule is not None:
            row["current_lower"], row["current_upper"] = rule.q1_lower, rule.q1_upper
            row["status"] = ("same" if _same(rule.q1_lower, s.lower_limit)
                             and _same(rule.q1_upper, s.upper_limit) else "changed")
        else:
            twin = same_measurement(name, taken)
            if twin:
                row["status"], row["existing"] = "equivalent", twin
            else:
                row["status"] = "new"
                taken.append(name)   # two columns naming one test: one rule
        out.append(row)
    return out


def _product(db: Session, code: str, domain: str) -> Product | None:
    return (db.query(Product)
            .filter(Product.product_code == code, Product.domain == domain).first())


# ---------------------------------------------------------------------------

@router.post("/preview")
def preview(format_id: int = Form(...), file: UploadFile | None = File(None),
            db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """What importing would do. Writes no rule, and leaves the template alone."""
    fmt = _format(db, format_id, user)
    _prune()

    token = None
    if file is not None and file.filename:
        if not is_supported(file.filename):
            raise HTTPException(400, "不支援的檔案格式")
        os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
        token = "%s%s_%s" % (_PREFIX, uuid.uuid4().hex[:12], _safe_token(file.filename))
        path = os.path.join(settings.UPLOAD_DIR, token)
        with open(path, "wb") as f:
            f.write(file.file.read())
        file_name = file.filename
    else:
        path, file_name = _sample_path(db, fmt)

    try:
        code, specs = _read(db, fmt, path)
    except HTTPException:
        if token:
            os.remove(path)
        raise

    product = _product(db, code, fmt.domain)
    rules = (db.query(ReviewRule).filter(ReviewRule.product_id == product.id).all()
             if product else [])
    if product and product.vendor_id not in (None, fmt.vendor_id):
        other = db.query(Vendor).filter(Vendor.id == product.vendor_id).first()
        if token:
            os.remove(path)
        raise HTTPException(400, "此廠區已有型號 %s，隸屬廠商 %s，不是這個模板的廠商。"
                            % (code, other.code if other else "—"))

    return {
        "format_id": fmt.id,
        "format_name": fmt.format_name,
        "file_token": token,
        "file_name": file_name,
        "product_code": code,
        "display_name": product.display_name if product else None,
        "domain": fmt.domain,
        "product_exists": product is not None,
        "rows": audit.jsonable(_classify(specs, rules)),
    }


@router.post("/confirm")
def confirm(req: ConfirmRequest, db: Session = Depends(get_db),
            user: User = Depends(get_current_user)):
    """Create and update what the person ticked — re-read from the file, so
    nothing the client sends but the choices is trusted."""
    fmt = _format(db, req.format_id, user)
    if req.file_token:
        path, file_name = _token_path(req.file_token), req.file_token[len(_PREFIX) + 13:]
    else:
        path, file_name = _sample_path(db, fmt)
    code, specs = _read(db, fmt, path)
    domain = fmt.domain

    product = _product(db, code, domain)
    if product is not None and product.vendor_id not in (None, fmt.vendor_id):
        raise HTTPException(400, "此廠區已有型號 %s，不是這個模板的廠商。" % code)
    rules = (db.query(ReviewRule).filter(ReviewRule.product_id == product.id).all()
             if product else [])
    rows = {r["param_name"]: r for r in _classify(specs, rules)}

    to_create = [rows[n] for n in dict.fromkeys(req.create)
                 if n in rows and rows[n]["status"] == "new"]
    to_update = [rows[n] for n in dict.fromkeys(req.update)
                 if n in rows and rows[n]["status"] == "changed"]
    if not to_create and not to_update:
        raise HTTPException(400, "沒有勾選任何要新增或更新的項目。")

    vendor = db.query(Vendor).filter(Vendor.id == fmt.vendor_id).first()
    if product is None:
        product = Product(product_code=code, vendor_id=fmt.vendor_id, domain=domain)
        db.add(product)
        db.flush()
        audit.record(db, user, "create_product", audit.PRODUCT, product.id,
                     summary="%s / %s 建立型號（模板匯入規格）" % (vendor.code if vendor else "—", code),
                     domain=domain,
                     detail={"productCode": code, "formatId": fmt.id})

    before = _rules_count(db, domain)
    by_name = {r.param_name: r for r in rules}
    changes = []
    for r in to_create:
        db.add(ReviewRule(product_id=product.id, param_name=r["param_name"],
                          q1_lower=r["lower"], q1_upper=r["upper"], created_by=user.id))
        changes.append({"product": code, "param": r["param_name"], "action": "create",
                        "limits": {"q1_lower": r["lower"], "q1_upper": r["upper"]}})
    for r in to_update:
        rule = by_name[r["param_name"]]
        diff = {}
        if not _same(rule.q1_lower, r["lower"]):
            diff["q1_lower"] = [rule.q1_lower, r["lower"]]
        if not _same(rule.q1_upper, r["upper"]):
            diff["q1_upper"] = [rule.q1_upper, r["upper"]]
        rule.q1_lower, rule.q1_upper = r["lower"], r["upper"]
        changes.append({"product": code, "param": r["param_name"], "action": "update",
                        "changes": diff})

    summary = "%s 由模板「%s」匯入規格：新增 %d 條、更新 %d 條" % (
        code, fmt.format_name or fmt.id, len(to_create), len(to_update))
    version = _file_revision(db, user, domain, "template", before,
                             before + len(to_create), summary, changes)
    rev = (db.query(RuleRevision)
           .filter(RuleRevision.domain == domain, RuleRevision.version == version).first())
    if rev is not None:
        rev.file_name = file_name
    audit.record(db, user, "template_import_rules", audit.PRODUCT, product.id,
                 summary=summary, domain=domain,
                 detail={"formatId": fmt.id, "fileName": file_name, "ruleVersion": version,
                         "created": len(to_create), "updated": len(to_update)})
    db.commit()

    if req.file_token:
        try:
            os.remove(path)
        except OSError:
            pass

    return {"product_code": code, "product_id": product.id,
            "created": len(to_create), "updated": len(to_update), "version": version}
