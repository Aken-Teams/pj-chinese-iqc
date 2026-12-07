# -*- coding: utf-8 -*-
"""Bring a CP file's own spec limits into 審核規則, read through a template.

徐州 set up vendors and templates and then did not know which rules to write.
The answer was in the file they had just uploaded: a CP sheet carries its own
spec rows, and the template already says which rows those are. Retyping them,
or preparing a separate Excel, is copying a document the system can read.

The file is always one of the template's own samples — never one uploaded
here. CP files come into the system through the template wizard and nowhere
else, because that is where a file is checked against the layout. A file
uploaded straight into this import could be a slightly different format that
still "reads": a shifted column yields the wrong limits under the wrong names,
and nothing would say so.

What it writes, and what it does not:

  * the 型號 is the Product ID in the file. Only when the file names none —
    广闳, whose template takes the 型號 at upload — does the person choose it,
    exactly as they do when uploading; a file that names one is never
    overridden;
  * only Q1 (CP 上下限). TMTT and 特規 are the customer's own limits and no
    CP file knows them;
  * a rule that already exists is changed only when the person ticks it — a
    differing Q1 may be a limit someone corrected by hand;
  * a measurement already covered under another spelling is skipped, because
    the exact-name rule would take the measurement away from it;
  * one ruleset version for the whole import, so it can be read and restored
    from the history like any other;
  * the template itself is never changed.
"""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.dependencies import get_current_user, get_db, scope_formats_by_domain
from app.models.product import Product
from app.models.review import ReviewRule, RuleRevision
from app.models.user import User
from app.models.vendor import Vendor, VendorFormat, VendorFormatSample
from app.routers.rules import _file_revision, _rules_count
from app.routers.upload import _choose_product, _clean_id, _ERR
from app.services import audit
from app.services.param_resolve import resolve
from app.services.parser.dynamic_parser import DynamicParser

router = APIRouter(prefix="/api/rules/template-import", tags=["rules"])

# The same cap the wizard's sample list uses.
_SAMPLE_LIMIT = 20


class PreviewRequest(BaseModel):
    format_id: int
    # One of this template's samples; null for the newest.
    sample_id: int | None = None
    # The 型號 to import to, for a file that names none (product chosen at
    # upload). Ignored-but-checked when the file does name one.
    product_code: str | None = None


class ConfirmRequest(PreviewRequest):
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
        # Its samples belong to one plant and nothing records which, so there
        # is no saying where the 型號 should be created.
        raise HTTPException(400, "此模板未指定廠區，無法判斷型號屬於哪一廠。請先設定模板廠區。")
    return fmt


def _site(fmt: VendorFormat, user: User) -> str:
    """The 廠區 whose 型號 an import creates or updates.

    A template shared with other sites (migration 034) is read by all of them,
    but each keeps its own products and rules: 無錫 importing through 岡山's
    莫迅 template writes 無錫's rules. An administrator has no site of their
    own and imports to the template's."""
    if user is not None and user.role != "admin" and user.domain:
        return user.domain
    return fmt.domain


def _vendor(db: Session, fmt: VendorFormat) -> Vendor | None:
    return db.query(Vendor).filter(Vendor.id == fmt.vendor_id).first()


def _samples(db: Session, fmt: VendorFormat) -> list[tuple[VendorFormatSample, str]]:
    """This template's samples whose file is still here, newest first."""
    rows = (db.query(VendorFormatSample)
            .filter(VendorFormatSample.vendor_format_id == fmt.id)
            .order_by(VendorFormatSample.id.desc())
            .limit(_SAMPLE_LIMIT).all())
    # The wizard records a sample on every save, the same file included, so
    # one file can appear several times; it is offered once.
    out, seen = [], set()
    for s in rows:
        if s.stored_name in seen:
            continue
        seen.add(s.stored_name)
        path = os.path.join(settings.UPLOAD_DIR, s.stored_name)
        if os.path.exists(path):
            out.append((s, path))
    return out


def _sample(db: Session, fmt: VendorFormat, sample_id: int | None):
    available = _samples(db, fmt)
    if not available:
        raise HTTPException(400, "這個模板沒有可讀取的樣本檔。請先「打開模板」上傳一份 CP 檔。")
    if sample_id is None:
        return available[0]
    for s, path in available:
        if s.id == sample_id:
            return s, path
    # Not this template's, or its file is gone: either way not something to read.
    raise HTTPException(404, "找不到這份樣本檔")


def _parser(db: Session, fmt: VendorFormat) -> DynamicParser:
    """Built the way upload builds it, so a file reads here exactly as a CP
    upload through this template would."""
    vendor = _vendor(db, fmt)
    return DynamicParser.from_vendor_format(vendor.code if vendor else "", fmt)


def _read(db: Session, fmt: VendorFormat, path: str):
    """(product_code, specs) — the file read with the template, unchanged."""
    try:
        result = _parser(db, fmt).parse(path)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "樣本檔用模板「%s」讀取失敗：%s"
                            % (fmt.format_name or fmt.id, str(e)[:200]))
    code = _clean_id(result.product_id)
    specs = [s for s in result.cp_specs if (s.param_name or "").strip()]
    if not specs:
        raise HTTPException(400, "這份樣本檔用模板「%s」讀不到任何電性項目。"
                            % (fmt.format_name or fmt.id))
    return code, specs


def _target(file_code: str | None, chosen: str | None) -> str | None:
    """The 型號 to import to: the file's, else the one chosen. The two
    disagreeing is refused, the same rule as at upload."""
    return _choose_product(file_code, chosen, _ERR["zh-TW"])


def _same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) < 1e-9


def _classify(specs, rules: list[ReviewRule]) -> list[dict]:
    """Each spec in the file, and what importing it would do.

    "Covered" means exactly what CP review would do: the same resolution the
    review engine applies, run over this file's tests. It used to ask the
    datasheet-heading matcher, which pairs names by family and bias and so
    ignores the test number — it called VTH2_250UA covered by VTH1_250UA, two
    different tests in the same file, and skipped it, though CP review gives
    VTH2 no rule at all.
    """
    by_name = {r.param_name: r for r in rules}
    file_names = [s.param_name.strip() for s in specs]
    answers = resolve(list(by_name), file_names)     # test -> the rule CP review uses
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
        elif answers.get(name):
            row["status"], row["existing"] = "equivalent", answers[name]
        else:
            row["status"] = "new"
        out.append(row)
    return out


def _product(db: Session, code: str, domain: str) -> Product | None:
    return (db.query(Product)
            .filter(Product.product_code == code, Product.domain == domain).first())


def _check_vendor(db: Session, product: Product | None, fmt: VendorFormat, code: str):
    if product is not None and product.vendor_id not in (None, fmt.vendor_id):
        other = db.query(Vendor).filter(Vendor.id == product.vendor_id).first()
        raise HTTPException(400, "此廠區已有型號 %s，隸屬廠商 %s，不是這個模板的廠商。"
                            % (code, other.code if other else "—"))


# ---------------------------------------------------------------------------

@router.get("/samples")
def list_samples(format_id: int, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    """The files this template has read, each with the 型號 it would import to.

    The 型號 is read from the file, and named the way 審核規則 shows it — the
    name a person gave it, with the code — so nobody has to recognise "4845".
    """
    fmt = _format(db, format_id, user)
    parser = _parser(db, fmt)
    out = []
    for s, path in _samples(db, fmt):
        try:
            code = _clean_id(parser.preview(path).get("productId"))
        except Exception:  # noqa: BLE001
            code = None
        product = _product(db, code, _site(fmt, user)) if code else None
        out.append({
            "sample_id": s.id,
            "file_name": s.file_name,
            "uploaded_at": s.uploaded_at.isoformat() if s.uploaded_at else None,
            "product_code": code,
            "display_name": product.display_name if product else None,
            "product_exists": product is not None,
            # The file names no 型號: the person chooses it on the next step.
            "needs_product": code is None,
        })
    return out


@router.post("/preview")
def preview(req: PreviewRequest, db: Session = Depends(get_db),
            user: User = Depends(get_current_user)):
    """What importing would do. Writes no rule, and leaves the template alone."""
    fmt = _format(db, req.format_id, user)
    sample, path = _sample(db, fmt, req.sample_id)
    file_code, specs = _read(db, fmt, path)
    code = _target(file_code, req.product_code)
    vendor = _vendor(db, fmt)
    head = {
        "format_id": fmt.id,
        "format_name": fmt.format_name,
        "sample_id": sample.id,
        "file_name": sample.file_name,
        "vendor_code": vendor.code if vendor else None,
        "domain": _site(fmt, user),
        "product_from_file": file_code is not None,
    }
    if code is None:
        # Not an error: the file says nothing of its 型號 (广闳), so ask for it.
        # It used to fail here with "請確認型號來源的設定", which read as if the
        # template were wrong when it was set up exactly as intended.
        return {**head, "needs_product": True, "product_id": None, "product_code": None,
                "display_name": None, "product_exists": False, "rows": []}

    product = _product(db, code, _site(fmt, user))
    _check_vendor(db, product, fmt, code)
    rules = (db.query(ReviewRule).filter(ReviewRule.product_id == product.id).all()
             if product else [])

    return {
        **head,
        "needs_product": False,
        "product_id": product.id if product else None,
        "product_code": product.product_code if product else code,
        "display_name": product.display_name if product else None,
        "product_exists": product is not None,
        "rows": audit.jsonable(_classify(specs, rules)),
    }


@router.post("/confirm")
def confirm(req: ConfirmRequest, db: Session = Depends(get_db),
            user: User = Depends(get_current_user)):
    """Create and update what the person ticked — re-read from the file, so
    nothing the client sends but the choices is trusted."""
    fmt = _format(db, req.format_id, user)
    sample, path = _sample(db, fmt, req.sample_id)
    file_code, specs = _read(db, fmt, path)
    code = _target(file_code, req.product_code)
    if code is None:
        raise HTTPException(400, "這份 CP 檔沒有型號，請先選擇要匯入到哪個型號。")
    domain = _site(fmt, user)

    product = _product(db, code, domain)
    _check_vendor(db, product, fmt, code)
    rules = (db.query(ReviewRule).filter(ReviewRule.product_id == product.id).all()
             if product else [])
    rows = {r["param_name"]: r for r in _classify(specs, rules)}

    to_create = [rows[n] for n in dict.fromkeys(req.create)
                 if n in rows and rows[n]["status"] == "new"]
    to_update = [rows[n] for n in dict.fromkeys(req.update)
                 if n in rows and rows[n]["status"] == "changed"]
    if not to_create and not to_update:
        raise HTTPException(400, "沒有勾選任何要新增或更新的項目。")

    vendor = _vendor(db, fmt)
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

    shown = "%s（%s）" % (product.display_name, code) if product.display_name else code
    summary = "%s 由模板「%s」匯入規格：新增 %d 條、更新 %d 條" % (
        shown, fmt.format_name or fmt.id, len(to_create), len(to_update))
    version = _file_revision(db, user, domain, "template", before,
                             before + len(to_create), summary, changes)
    rev = (db.query(RuleRevision)
           .filter(RuleRevision.domain == domain, RuleRevision.version == version).first())
    if rev is not None:
        rev.file_name = sample.file_name
    audit.record(db, user, "template_import_rules", audit.PRODUCT, product.id,
                 summary=summary, domain=domain,
                 detail={"formatId": fmt.id, "sampleId": sample.id, "fileName": sample.file_name,
                         "ruleVersion": version, "created": len(to_create),
                         "updated": len(to_update)})
    db.commit()

    return {"product_code": code, "product_id": product.id,
            "display_name": product.display_name,
            "vendor_code": vendor.code if vendor else None, "domain": domain,
            "created": len(to_create), "updated": len(to_update), "version": version}
