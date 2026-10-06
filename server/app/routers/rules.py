import io
import os
import shutil
from urllib.parse import quote

from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.dependencies import get_db, get_current_user, can_see_all_domains, scope_products_by_domain
from app.services.site_copy import CopyError, copy_product_to_site
from app.models.user import User
from app.models.lot import Lot
from app.models.product import Product
from app.models.review import ReviewRule, RuleRevision
from app.models.spec import PackagingSpec
from app.models.vendor import Vendor
from app.schemas.rules import (
    ReviewRuleCreate,
    ReviewRuleUpdate,
    ReviewRuleResponse,
    RulePreviewRow,
    RulesImportPreview,
    RulesImportConfirmRequest,
    RulesImportResult,
)
from app.services.rules_import_parser import build_import_preview, parse_review_rules_excel
from app.services.rules_export import build_rules_workbook, current_version
from app.services import audit

router = APIRouter(prefix="/api/rules", tags=["rules"])

_IMPORT_ERR = {
    "zh-TW": {
        "no_file": "請上傳 Excel 檔案（.xlsx）",
        "parse_failed": "檔案解析失敗：{detail}",
        "no_rules": "未從檔案中解析出任何規則",
        "no_rules_confirm": "沒有可匯入的規則",
        "no_site_for_import": "請先在上方「廠區」選擇要匯入到哪一個廠區。未指定廠區的產品，廠區使用者將完全看不到。",
    },
    "zh-CN": {
        "no_file": "请上传 Excel 文件（.xlsx）",
        "parse_failed": "文件解析失败：{detail}",
        "no_rules": "未从文件中解析出任何规则",
        "no_rules_confirm": "没有可导入的规则",
        "no_site_for_import": "请先在上方「厂区」选择要导入到哪一个厂区。未指定厂区的产品，厂区用户将完全看不到。",
    },
    "en": {
        "no_file": "Please upload an Excel file (.xlsx)",
        "parse_failed": "Failed to parse file: {detail}",
        "no_rules": "No rules were parsed from the file",
        "no_rules_confirm": "No rules to import",
        "no_site_for_import": "Choose a site above before importing. Products with no site are invisible to every site user.",
    },
}


@router.get("", response_model=list[ReviewRuleResponse])
def list_rules(
    product_id: int | None = Query(None),
    site: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """List review rules (scoped to the caller's site via the owning product).

    - With `product_id`: returns rules for that product.
    - Without: returns ALL rules joined with product/vendor info, ordered by
      vendor → product → param. Used by the master rules view.
    """
    q = (
        db.query(ReviewRule, Product, Vendor)
        .join(Product, ReviewRule.product_id == Product.id)
        .outerjoin(Vendor, Product.vendor_id == Vendor.id)
    )
    q = scope_products_by_domain(q, user)  # site user -> own site's rules
    if site and can_see_all_domains(user):  # admin narrowing to one site
        q = q.filter(Product.domain == site)
    if product_id is not None:
        q = q.filter(ReviewRule.product_id == product_id)
    q = q.order_by(Vendor.code, Product.product_code, ReviewRule.param_name)

    out: list[ReviewRuleResponse] = []
    for rule, product, vendor in q.all():
        out.append(ReviewRuleResponse(
            id=rule.id,
            product_id=rule.product_id,
            param_name=rule.param_name,
            q1_lower=rule.q1_lower,
            q1_upper=rule.q1_upper,
            q2_lower=rule.q2_lower,
            q2_upper=rule.q2_upper,
            q3_lower=rule.q3_lower,
            q3_upper=rule.q3_upper,
            product_code=product.product_code if product else None,
            vendor_code=vendor.code if vendor else None,
            domain=product.domain if product else None,
        ))
    return out


# ---------------------------------------------------------------------------
# Manual rule editing
#
# These four used to take no `user` at all — no login, no site check, no trail.
# Anyone who could reach the port could widen 徐州's limits and nothing recorded
# it, which is also why a lot's verdict could move without explanation.
#
# Every one of them now: identifies the caller, refuses a product outside their
# site, bumps the site's ruleset version, and writes both a rule revision (so a
# judgement can name the ruleset it used) and an audit row (so a person can see
# who moved which number, and from what to what).
# ---------------------------------------------------------------------------

_LIMIT_FIELDS = ["param_name", "q1_lower", "q1_upper",
                 "q2_lower", "q2_upper", "q3_lower", "q3_upper"]


def _owned_product(db: Session, product_id: int, user: User) -> Product:
    """The product, or 404 if it is not the caller's to touch.

    404 rather than 403, matching `assert_lot_visible`: a site should not be
    able to probe which product ids exist elsewhere.
    """
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(404, "Product not found")
    if not can_see_all_domains(user) and product.domain != user.domain:
        raise HTTPException(404, "Product not found")
    return product


def _snapshot(rule: ReviewRule) -> dict:
    return {f: getattr(rule, f) for f in _LIMIT_FIELDS}


def _file_revision(db: Session, user: User, domain, action: str,
                   before: int, after: int, note: str, changes) -> int:
    """Record a manual edit as a new ruleset version, and return that version.

    A hand edit changes the ruleset exactly as much as an import does, so it
    earns a version of its own — otherwise two lots judged either side of the
    edit would both claim to have used the same V.
    """
    version = current_version(db, domain) + 1
    db.add(RuleRevision(
        domain=domain, version=version, action=action,
        file_name=None, note=note, changed_by=user.id,
        rules_before=before, rules_after=after, changes=changes,
    ))
    return version


def _rules_count(db: Session, domain) -> int:
    q = db.query(ReviewRule).join(Product, ReviewRule.product_id == Product.id)
    return q.filter(Product.domain == domain).count()


@router.post("", response_model=ReviewRuleResponse)
def create_rule(req: ReviewRuleCreate, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    product = _owned_product(db, req.product_id, user)
    before = _rules_count(db, product.domain)

    rule = ReviewRule(**req.model_dump(), created_by=user.id)
    db.add(rule)
    db.flush()

    limits = {f: getattr(rule, f) for f in _LIMIT_FIELDS if getattr(rule, f) is not None}
    summary = "%s / %s 新增規則" % (product.product_code, rule.param_name)
    version = _file_revision(
        db, user, product.domain, "edit", before, before + 1, summary,
        [{"product": product.product_code, "param": rule.param_name,
          "action": "create", "limits": limits}],
    )
    audit.record(db, user, "create_rule", audit.RULE, rule.id,
                 summary=summary, domain=product.domain,
                 detail={"productId": product.id, "ruleVersion": version,
                         "limits": limits})
    db.commit()
    db.refresh(rule)
    return rule


@router.put("/{rule_id}", response_model=ReviewRuleResponse)
def update_rule(rule_id: int, req: ReviewRuleUpdate, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    rule = db.query(ReviewRule).filter(ReviewRule.id == rule_id).first()
    if not rule:
        raise HTTPException(404, "Rule not found")
    product = _owned_product(db, rule.product_id, user)

    before = _snapshot(rule)
    for field, value in req.model_dump(exclude_unset=True).items():
        setattr(rule, field, value)
    changed = audit.diff(before, _snapshot(rule), _LIMIT_FIELDS)
    if not changed:
        # Nothing moved, so nothing to version or log. Logging a no-op edit
        # would pad the trail with rows that mean "someone opened the form".
        db.commit()
        db.refresh(rule)
        return rule

    count = _rules_count(db, product.domain)
    summary = "%s / %s %s" % (product.product_code, rule.param_name,
                              audit.describe(changed))
    version = _file_revision(
        db, user, product.domain, "edit", count, count, summary,
        [{"product": product.product_code, "param": rule.param_name,
          "action": "update", "changes": changed}],
    )
    audit.record(db, user, "update_rule", audit.RULE, rule.id,
                 summary=summary, domain=product.domain,
                 detail={"productId": product.id, "ruleVersion": version,
                         "changes": changed})
    db.commit()
    db.refresh(rule)
    return rule


@router.delete("/{rule_id}")
def delete_rule(rule_id: int, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    rule = db.query(ReviewRule).filter(ReviewRule.id == rule_id).first()
    if not rule:
        raise HTTPException(404, "Rule not found")
    product = _owned_product(db, rule.product_id, user)

    # Captured before the delete: afterwards there is nothing left to describe.
    limits = _snapshot(rule)
    count = _rules_count(db, product.domain)
    summary = "%s / %s 刪除規則" % (product.product_code, rule.param_name)
    version = _file_revision(
        db, user, product.domain, "edit", count, count - 1, summary,
        [{"product": product.product_code, "param": rule.param_name,
          "action": "delete", "limits": limits}],
    )
    audit.record(db, user, "delete_rule", audit.RULE, rule.id,
                 summary=summary, domain=product.domain,
                 detail={"productId": product.id, "ruleVersion": version,
                         "limits": limits})
    db.delete(rule)
    db.commit()
    return {"success": True}


@router.delete("/product/{product_id}")
def delete_product_rules(product_id: int, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    """Delete all review rules for a product. If the product has no other
    data (no lots, no packaging specs), the product itself is also removed.
    Useful for cleaning up wrongly imported / auto-created products.
    """
    product = _owned_product(db, product_id, user)

    doomed = db.query(ReviewRule).filter(ReviewRule.product_id == product_id).all()
    # The limits themselves go into the revision, not just a count: this is the
    # one action with no undo, and a trail that says "12 rules deleted" cannot
    # rebuild them.
    wiped = [{"param": r.param_name, **{f: getattr(r, f) for f in _LIMIT_FIELDS[1:]}}
             for r in doomed]
    count = _rules_count(db, product.domain)

    deleted_rules = (
        db.query(ReviewRule)
        .filter(ReviewRule.product_id == product_id)
        .delete(synchronize_session=False)
    )

    has_lots = (
        db.query(Lot.id).filter(Lot.product_id == product_id).first() is not None
    )
    has_specs = (
        db.query(PackagingSpec.id)
        .filter(PackagingSpec.product_id == product_id)
        .first() is not None
    )

    deleted_product = False
    if not has_lots and not has_specs:
        db.delete(product)
        deleted_product = True

    summary = "%s 清除 %d 筆規則%s" % (product.product_code, deleted_rules,
                                      "，並刪除此型號" if deleted_product else "")
    version = _file_revision(
        db, user, product.domain, "clear", count, count - deleted_rules,
        summary, [{"product": product.product_code, "action": "clear",
                   "rules": wiped[:500]}],
    )
    audit.record(db, user, "clear_product_rules", audit.PRODUCT, product_id,
                 summary=summary, domain=product.domain,
                 detail={"ruleVersion": version, "deletedRules": deleted_rules,
                         "deletedProduct": deleted_product, "rules": wiped[:200]})
    db.commit()
    return {
        "success": True,
        "deleted_rules": deleted_rules,
        "deleted_product": deleted_product,
        "kept_reason": None if deleted_product else ("has_lots" if has_lots else "has_specs"),
    }


# ---------------------------------------------------------------------------
# Import endpoints
# ---------------------------------------------------------------------------

def _err(lang: str, key: str, **kw: str) -> str:
    msgs = _IMPORT_ERR.get(lang, _IMPORT_ERR["en"])
    return msgs.get(key, key).format(**kw)


class ProductCopyRequest(BaseModel):
    domain: str | None = None


@router.post("/products/{product_id}/copy")
def copy_product(product_id: int, req: ProductCopyRequest,
                 db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    """Copy a product and its review rules into another 廠區. Admins only.

    Rules travel; lots, wafers and CP specs do not — those are the other
    site's measurements, not their configuration. See services/site_copy.py.
    """
    if not can_see_all_domains(user):
        raise HTTPException(403, "Only an administrator can copy to another site")
    try:
        result = copy_product_to_site(db, product_id, req.domain, actor_id=user.id)
    except CopyError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    audit.record(db, user, "copy_product_to_site", audit.PRODUCT, result.new_id,
                 domain=result.to_domain,
                 summary="%s 自 %s 複製到 %s，含 %d 筆規則"
                         % (result.product_code, result.from_domain or "未分廠區",
                            result.to_domain, result.rules_copied),
                 detail={"sourceProductId": product_id, "rulesCopied": result.rules_copied,
                         "fromDomain": result.from_domain, "toDomain": result.to_domain})
    db.commit()
    return {"productId": result.new_id, "productCode": result.product_code,
            "domain": result.to_domain, "rulesCopied": result.rules_copied}


@router.post("/import-preview", response_model=RulesImportPreview)
def import_preview(
    file: UploadFile = File(...),
    lang: str = Form("zh-TW"),
    # Which 廠區 the sheet is for. A site user gets their own; an admin has
    # none, so the page's 廠區 filter supplies it — and the preview has to
    # agree with the confirm step about which site it is reading.
    site: str = Form(""),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not file.filename or not file.filename.lower().endswith((".xlsx", ".xls")):
        raise HTTPException(400, _err(lang, "no_file"))

    # Save to uploads dir
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    dest = os.path.join(settings.UPLOAD_DIR, f"rules_import_{file.filename}")
    with open(dest, "wb") as f:
        shutil.copyfileobj(file.file, f)

    # Parse
    try:
        parsed = parse_review_rules_excel(dest)
    except Exception as e:
        raise HTTPException(400, _err(lang, "parse_failed", detail=str(e)))

    raw_rules = parsed["rules"]
    if not raw_rules:
        raise HTTPException(400, _err(lang, "no_rules"))

    # Build preview with DB matching
    # Products are per-site, so the preview must look in the site being
    # imported into — otherwise it resolves to another site's product and the
    # confirm step writes the rules there.
    target_domain = site if (site and can_see_all_domains(user)) else user.domain
    preview_rows = build_import_preview(db, raw_rules, target_domain)

    # Importable covers everything the confirm step can actually write. A row
    # with no parameter match still has a name (the Excel one) and limits, and
    # import-confirm has always been able to create it — only the preview
    # counted it as a blocked warning, which made "set the rules up before the
    # first CP file arrives" impossible. Only a missing vendor is fatal.
    ready = sum(
        1 for r in preview_rows
        if r["status"] in ("ready", "update_existing", "auto_create", "new_param", "no_param_match")
    )
    warning = sum(
        1 for r in preview_rows
        if r["status"] in ("no_param_match", "no_vendor")
    )

    return RulesImportPreview(
        file_path=dest,
        sheets_parsed=parsed["sheets_parsed"],
        total_rules=len(preview_rows),
        ready_count=ready,
        warning_count=warning,
        rules=[RulePreviewRow(**r) for r in preview_rows],
    )


@router.post("/import-confirm", response_model=RulesImportResult)
def import_confirm(
    req: RulesImportConfirmRequest,
    lang: str = Query("zh-TW"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not req.rules:
        raise HTTPException(400, _err(lang, "no_rules_confirm"))

    # Which 廠區 the imported products belong to. A site user's own; an admin
    # has no site of their own, and letting that through wrote products with a
    # null 廠區 — which is not "shared": scope_products_by_domain matches on
    # equality, so those products are invisible to every site user. 無錫's
    # PJ0074N600F1R3 and its 16 rules landed exactly there. Admins say which
    # site they are importing for, using the page's 廠區 filter.
    target_domain = req.site or user.domain
    if can_see_all_domains(user) and not target_domain:
        raise HTTPException(400, _err(lang, "no_site_for_import"))

    created = 0
    updated = 0
    skipped = 0
    products_created = 0
    rules_before = (db.query(ReviewRule)
                    .join(Product, ReviewRule.product_id == Product.id)
                    .filter(Product.domain == target_domain).count())

    # Cache: vendor_code -> vendor_id
    vendor_cache = {v.code: v.id for v in db.query(Vendor).all()}
    # Cache: product_code -> product_id (refreshed after auto-create)
    product_cache: dict[str, int] = {}

    # Rows the preview refused. The client sends back what it was given, so the
    # guard lives here too: a blocked row that slipped through would write the
    # exact thing the preview exists to prevent — a limit on a parameter name no
    # CP file reports, which reads as configured and measures nothing.
    BLOCKED = {"no_vendor", "no_cp_param"}

    for item in req.rules:
        status = getattr(item, "status", "") or ""
        # no_product_id is blocked only while it is still unresolved. The
        # preview lets a person say which product an unrecognised 型號 is, and
        # that answer arrives as a product_id on a row the server itself had
        # refused — the whole point being that the mapping exists nowhere in the
        # data and only a person can supply it.
        if status in BLOCKED or (status == "no_product_id" and not item.product_id):
            skipped += 1
            continue
        product_id = item.product_id

        # Auto-create product if needed
        if product_id is None:
            if not item.product_code or not item.vendor_code:
                skipped += 1
                continue
            if item.product_code in product_cache:
                product_id = product_cache[item.product_code]
            else:
                vendor_id = vendor_cache.get(item.vendor_code)
                if not vendor_id:
                    skipped += 1
                    continue
                # Look up / create within the importer's own site so a rules
                # import never attaches to another site's product.
                existing_product = (
                    db.query(Product)
                    .filter(
                        Product.product_code == item.product_code,
                        Product.domain == target_domain,
                    )
                    .first()
                )
                if existing_product:
                    product_id = existing_product.id
                else:
                    new_product = Product(
                        product_code=item.product_code,
                        vendor_id=vendor_id,
                        domain=target_domain,
                    )
                    db.add(new_product)
                    db.flush()
                    product_id = new_product.id
                    products_created += 1
                product_cache[item.product_code] = product_id

        # Remember the other two names this product goes by. The control
        # standard carries all three on one row; recording them is what later
        # lets 徐州's 電性管控表 — which carries neither Product ID nor anything
        # else resolvable — be read at all.
        if item.external_code or item.product_code_pjxz:
            prod = db.query(Product).filter(Product.id == product_id).first()
            if prod is not None:
                if item.external_code and not prod.external_code:
                    prod.external_code = item.external_code
                if item.product_code_pjxz and not prod.package_code:
                    prod.package_code = item.product_code_pjxz

        existing = (
            db.query(ReviewRule)
            .filter(
                ReviewRule.product_id == product_id,
                ReviewRule.param_name == item.param_name,
            )
            .first()
        )
        if existing:
            existing.q1_lower = item.q1_lower
            existing.q1_upper = item.q1_upper
            existing.q2_lower = item.q2_lower
            existing.q2_upper = item.q2_upper
            existing.q3_lower = item.q3_lower
            existing.q3_upper = item.q3_upper
            updated += 1
        else:
            db.add(ReviewRule(
                product_id=product_id,
                param_name=item.param_name,
                q1_lower=item.q1_lower,
                q1_upper=item.q1_upper,
                q2_lower=item.q2_lower,
                q2_upper=item.q2_upper,
                q3_lower=item.q3_lower,
                q3_upper=item.q3_upper,
            ))
            created += 1

    # A version so a sheet sent back later can be traced to what it was based
    # on. Recorded before the commit so the rules and their revision land
    # together — a ruleset with no revision has no identity. Filed under the
    # site the products went to, not the importer's own.
    domain = target_domain
    revision = RuleRevision(
        domain=domain,
        version=current_version(db, domain) + 1,
        action="import",
        file_name=req.file_name,
        note=req.note,
        changed_by=user.id,
        rules_before=rules_before,
        rules_after=rules_before + created,
        changes=[{
            "product": r.product_code, "param": r.param_name,
            "q1": [r.q1_lower, r.q1_upper], "q2": [r.q2_lower, r.q2_upper],
            "q3": [r.q3_lower, r.q3_upper],
        } for r in req.rules[:500]],
    )
    db.add(revision)
    db.flush()
    audit.record(db, user, "import_rules", audit.RULE, revision.id, domain=domain,
                 summary="匯入「%s」v%d：%d 筆規則（%d → %d）"
                         % (req.file_name or "未命名", revision.version, created,
                            rules_before, rules_before + created),
                 detail={"fileName": req.file_name, "ruleVersion": revision.version,
                         "created": created, "note": req.note})
    db.commit()

    # Cleanup uploaded file
    if req.file_path and os.path.exists(req.file_path):
        try:
            os.remove(req.file_path)
        except OSError:
            pass

    return RulesImportResult(
        created=created,
        updated=updated,
        skipped=skipped,
        products_created=products_created,
    )


@router.get("/export")
def export_rules(
    site: str = Query("", description="AD site (廠區); admins may pick, others get their own"),
    lang: str = Query("zh-TW"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Download the review-rule sheet for a site, pre-filled.

    This is the same shape the importer reads, so the file that goes out is the
    file that comes back. Parameter rows carry the names the vendor's CP files
    actually use and Q1 is filled in from those files, leaving the site to enter
    only Q2 — the part the system cannot know.
    """
    domain = site if (site and can_see_all_domains(user)) else user.domain
    # An admin has no site of their own, so without an explicit one there is
    # nothing sensible to export: filtering on a NULL domain returns the handful
    # of pre-separation products rather than a site's ruleset, and exporting
    # every site at once cannot round-trip — two sites may hold the same product
    # code, and the importer writes back into one domain.
    if domain is None:
        raise HTTPException(
            400,
            "請先於上方「廠區」選擇要匯出的廠區。"
            if lang.startswith("zh") else
            "Pick a site to export before downloading the template.",
        )
    data, version = build_rules_workbook(db, domain)

    label = {"WXPJ": "無錫", "PJXZ": "徐州"}.get(domain or "", domain or "全部")
    stamp = datetime.now().strftime("%Y%m%d")
    filename = f"審核規則_{label}_v{version}_{stamp}.xlsx"
    # The name carries non-ASCII, so it goes in the RFC 5987 form; the plain
    # `filename` is kept as a fallback for clients that ignore filename*.
    quoted = quote(filename)
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"rules_v{version}_{stamp}.xlsx\"; "
                f"filename*=UTF-8\'\'{quoted}"
            ),
            "Cache-Control": "no-store",
        },
    )


@router.get("/revisions")
def list_rule_revisions(
    site: str = Query(""),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Import history, newest first.

    An admin with no site chosen sees every site's — previously that fell back
    to `user.domain`, which an admin does not have, so "全集團" quietly meant
    "only the imports that lost their 廠區". Each row carries its own domain so
    the list can say which site it belongs to.
    """
    admin = can_see_all_domains(user)
    q = db.query(RuleRevision)
    if site and admin:
        q = q.filter(RuleRevision.domain == site)
    elif not admin:
        q = q.filter(RuleRevision.domain == user.domain)
    rows = (q.order_by(RuleRevision.version.desc()).limit(limit).all())
    return [{
        "id": r.id,
        "domain": r.domain,
        "version": r.version,
        "action": r.action,
        "fileName": r.file_name,
        "changedBy": r.changed_by,
        "changedAt": r.changed_at.isoformat() if r.changed_at else None,
        "note": r.note,
        "rulesBefore": r.rules_before,
        "rulesAfter": r.rules_after,
        "changeCount": len(r.changes or []),
    } for r in rows]
