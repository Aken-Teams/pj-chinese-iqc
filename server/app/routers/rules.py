import io
import os
import shutil
from urllib.parse import quote

from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from app.config import settings
from app.dependencies import (
    get_db, get_current_user, can_see_all_domains, scope_formats_by_domain, formats_for_site,
    scope_products_by_domain,
)
from app.services.site_copy import CopyError, copy_product_to_site
from app.models.user import User
from app.models.lot import Lot
from app.models.product import Product, ProductPackageCode
from app.models.param_alias import ParamAlias
from app.models.review import ReviewRule, RuleRevision
from app.models.spec import PackagingSpec
from app.models.vendor import Vendor, VendorFormat, VendorFormatSample
from app.schemas.rules import (
    ReviewRuleCreate,
    ReviewRuleUpdate,
    ReviewRuleResponse,
    RulePreviewRow,
    RulesImportPreview,
    RulesImportConfirmRequest,
    RulesImportResult,
)
from app.services.rules_import_parser import (
    build_import_preview, fuzzy_match_param, get_product_param_names,
    match_datasheet_heading,
    parse_review_rules_excel)
from app.services.param_resolve import (
    is_heading, same_measurement, unresolved_rules, was_tested,
)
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

    rows = q.all()
    # One query for every product on the page rather than one per rule.
    reported: dict[int, set] = {}
    pids = {r.product_id for r, _p, _v in rows}
    if pids:
        for pid, name in db.execute(text("""
            SELECT DISTINCT l.product_id, ev.param_name
            FROM electrical_values ev
            JOIN die_data dd ON ev.die_id = dd.id
            JOIN wafers w ON dd.wafer_id = w.id
            JOIN lots l ON w.lot_id = l.id
            WHERE l.product_id IN :pids
        """).bindparams(bindparam("pids", expanding=True)), {"pids": list(pids)}):
            reported.setdefault(pid, set()).add(name)

    # Rule names per product, for telling a leftover from a misspelling.
    named: dict[int, set] = {}
    for r, _p, _v in rows:
        named.setdefault(r.product_id, set()).add(r.param_name)

    # The same answer the engine uses when it judges, so the list cannot call a
    # rule unchecked while the engine is applying it — which is what happened,
    # and what sent the customer off to correct a name that was already working.
    resolved: dict[int, set] = {}
    # Spellings the product records (VBA import: 莫迅's csv "Igs_20" is its
    # -Data.xls "3 Igss_20"); the engine applies a rule through them too.
    spelled: dict[int, set] = {}
    if pids:
        for a in db.query(ParamAlias).filter(ParamAlias.product_id.in_(pids)):
            if a.sheet_name in reported.get(a.product_id, ()):
                spelled.setdefault(a.product_id, set()).add(a.param_name)
    for pid, names in named.items():
        resolved[pid] = set(unresolved_rules(names, reported.get(pid, ()))) - spelled.get(pid, set())

    def diagnose(rule):
        """(duplicate_of, suggested_name) for a rule that answers for nothing."""
        names = reported.get(rule.product_id) or set()
        if not names:
            return None, None
        # Structural first: a heading is linked to a test by family and bias,
        # not by spelling, and asking only the string matcher reported every
        # leftover heading as "no matching test" when its twin was sitting
        # right there.
        hit = match_datasheet_heading(rule.param_name, sorted(names))
        if not hit:
            hit, score = fuzzy_match_param(rule.param_name, sorted(names))
            if not hit or score < 0.95:
                return None, None
        # The right name already carries limits: this row is the leftover.
        if hit in named.get(rule.product_id, set()):
            return hit, None
        return None, hit

    def _measured(rule) -> bool:
        return rule.param_name not in resolved.get(rule.product_id, set())

    def _pending_kind(rule):
        if _measured(rule):
            return None
        if diagnose(rule)[0]:
            return "duplicate"
        # The program did not run this measurement. Nothing to correct, and
        # nobody's mistake — a CP recipe covers what it covers.
        if not was_tested(rule.param_name, reported.get(rule.product_id, ())):
            return "not_tested"
        return "mismatch"

    from app.models.product import ProductGroup
    group_names = ({g.id: g.name for g in db.query(ProductGroup)
                    .filter(ProductGroup.product_id.in_(pids))} if pids else {})

    out: list[ReviewRuleResponse] = []
    for rule, product, vendor in rows:
        out.append(ReviewRuleResponse(
            id=rule.id,
            product_id=rule.product_id,
            param_name=rule.param_name,
            group_id=rule.group_id,
            group_name=group_names.get(rule.group_id) if rule.group_id else None,
            scale=rule.scale,
            q1_lower=rule.q1_lower,
            q1_upper=rule.q1_upper,
            q2_lower=rule.q2_lower,
            q2_upper=rule.q2_upper,
            q3_lower=rule.q3_lower,
            q3_upper=rule.q3_upper,
            product_code=product.product_code if product else None,
            vendor_code=vendor.code if vendor else None,
            domain=product.domain if product else None,
            # No CP data at all for the product is "not yet", not "wrong" — the
            # rule is only marked when there is data and this name is not in it.
            measured=_measured(rule),
            pending_kind=_pending_kind(rule),
            **dict(zip(("duplicate_of", "suggested_name"),
                       diagnose(rule)
                       if rule.product_id in reported
                       and rule.param_name not in reported[rule.product_id]
                       else (None, None))),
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


def _ruleset_snapshot(db: Session, domain) -> list[dict]:
    """Every rule in the site, flat, keyed by the names a restore can find.

    Product id is deliberately not the key: a restore may run after a product
    was deleted and recreated by an import, and the code is what both ends of
    that call the same thing.

    Taken inside the caller's transaction and after its changes are flushed, so
    it describes the ruleset the revision leaves behind, not the one it found.
    """
    rows = (db.query(ReviewRule, Product.product_code)
            .join(Product, ReviewRule.product_id == Product.id)
            .filter(Product.domain == domain)
            .all())
    return audit.jsonable([
        {"product_code": code,
         **{f: getattr(r, f) for f in _LIMIT_FIELDS}}
        for r, code in rows
    ])


def _file_revision(db: Session, user: User, domain, action: str,
                   before: int, after: int, note: str, changes) -> int:
    """Record a manual edit as a new ruleset version, and return that version.

    A hand edit changes the ruleset exactly as much as an import does, so it
    earns a version of its own — otherwise two lots judged either side of the
    edit would both claim to have used the same V.
    """
    version = current_version(db, domain) + 1
    # The session is autoflush=False, so a rule added or removed by the caller
    # is still pending and a query would not see it. The snapshot has to
    # describe the ruleset this revision leaves behind, so flush first.
    db.flush()
    db.add(RuleRevision(
        domain=domain, version=version, action=action,
        file_name=None, note=note, changed_by=user.id,
        rules_before=before, rules_after=after,
        # Same coercion as the audit row: limits read back from the database
        # are Decimal, and this column is JSON too. Missing it here made every
        # rule deletion fail at commit.
        changes=audit.jsonable(changes),
        snapshot=_ruleset_snapshot(db, domain),
    ))
    return version


def _record_package_code(db: Session, product_id: int, code: str) -> None:
    code = (code or "").strip()
    if not code:
        return
    # autoflush is off, so a code added earlier in this same import is pending
    # and a query would miss it; check the session's new objects as well.
    pending = any(isinstance(o, ProductPackageCode) and o.product_id == product_id
                  and o.package_code == code for o in db.new)
    if pending:
        return
    exists = (db.query(ProductPackageCode.id)
              .filter(ProductPackageCode.product_id == product_id,
                      ProductPackageCode.package_code == code).first())
    if exists is None:
        db.add(ProductPackageCode(product_id=product_id, package_code=code))


def _refuse_duplicate(db: Session, product_id: int, param_name: str,
                      except_id: int | None = None) -> None:
    """One rule per (型號, 電性). Two would leave CP review applying whichever
    it read last, an import updating one of them, and the matrix showing one
    cell for both. The add form already refused it; renaming a rule and every
    other caller of the API did not."""
    name = (param_name or "").strip()
    q = db.query(ReviewRule.id).filter(ReviewRule.product_id == product_id,
                                       ReviewRule.param_name == name)
    if except_id is not None:
        q = q.filter(ReviewRule.id != except_id)
    if q.first() is not None:
        raise HTTPException(400, "這個型號已經有「%s」的規則，請直接修改那一條。" % name)


def _rules_count(db: Session, domain) -> int:
    q = db.query(ReviewRule).join(Product, ReviewRule.product_id == Product.id)
    return q.filter(Product.domain == domain).count()


@router.post("", response_model=ReviewRuleResponse)
def create_rule(req: ReviewRuleCreate, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    product = _owned_product(db, req.product_id, user)
    _refuse_duplicate(db, product.id, req.param_name)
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

    fields = req.model_dump(exclude_unset=True)
    if fields.get("param_name") and fields["param_name"] != rule.param_name:
        _refuse_duplicate(db, rule.product_id, fields["param_name"], rule.id)

    before = _snapshot(rule)
    for field, value in fields.items():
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
    rule_id, param = rule.id, rule.param_name
    summary = "%s / %s 刪除規則" % (product.product_code, param)

    # Gone before the revision is written, not after. The revision now carries
    # a snapshot of the ruleset it leaves behind, and one taken while this row
    # still existed would record the very rule this revision removes — making
    # a restore to it put the rule back.
    db.delete(rule)
    db.flush()

    version = _file_revision(
        db, user, product.domain, "edit", count, count - 1, summary,
        [{"product": product.product_code, "param": param,
          "action": "delete", "limits": limits}],
    )
    audit.record(db, user, "delete_rule", audit.RULE, rule_id,
                 summary=summary, domain=product.domain,
                 detail={"productId": product.id, "ruleVersion": version,
                         "limits": limits})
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
    summary = ("%s 自 %s 複製到 %s，含 %d 筆規則"
               % (result.product_code, result.from_domain or "未分廠區",
                  result.to_domain, result.rules_copied))
    # The receiving site's ruleset just grew, so it earns a version like any
    # other change to it. Without this a copy was the one way rules moved with
    # no revision behind them: two lots judged either side of it both claimed
    # the same V, and the newest revision's snapshot described a ruleset that
    # no longer existed — which would make a restore quietly drop the copy.
    after = _rules_count(db, result.to_domain)
    version = _file_revision(
        db, user, result.to_domain, "copy",
        after - result.rules_copied, after, summary,
        [{"product": result.product_code, "action": "copy",
          "from": result.from_domain, "rules": result.rules_copied}],
    )
    audit.record(db, user, "copy_product_to_site", audit.PRODUCT, result.new_id,
                 domain=result.to_domain,
                 summary=summary,
                 detail={"sourceProductId": product_id, "rulesCopied": result.rules_copied,
                         "ruleVersion": version,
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
    target_site = site if (site and can_see_all_domains(user)) else user.domain
    dest = _sheet_path(target_site, file.filename)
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

    return _preview_response(dest, parsed, preview_rows)


# The statuses nobody but a person can settle: the sheet names a 型號 or a
# 電性項目 that nothing in the system matches.
# Must match the preview's `warning` set (see _preview_response): a status the
# upload preview shows as needing attention but which is missing here would show
# on upload and then vanish on refresh, because import_pending would delete the
# sheet as "nothing left to answer". new_param_heading is exactly that case — a
# limit stored under a spec-sheet heading name that a person still has to rename
# once CP data arrives — so it belongs here too.
_NEEDS_ANSWER = ("no_product_id", "no_vendor", "no_cp_param", "no_param_match",
                 "new_param_heading")


def _sheet_path(site: str | None, file_name: str) -> str:
    """Where a site's uploaded sheet lives.

    The site is in the name because the file is the record of what that site
    still has to answer, and two sites sending a sheet of the same name used to
    overwrite each other's. It also lets the pending list find a sheet by
    reading the directory, instead of only knowing about sheets that reached a
    confirmed import — a sheet uploaded and left on the preview screen is
    exactly the case where someone needs to be told there is something waiting.
    """
    safe = (site or "_").replace(os.sep, "_").replace("/", "_")
    return os.path.join(settings.UPLOAD_DIR,
                        f"rules_import_{safe}__{os.path.basename(file_name)}")


def _preview_response(dest, parsed, preview_rows) -> RulesImportPreview:
    """Shared by the upload path and the resume path, so a sheet read again
    later is counted exactly as it was the first time."""
    # Importable covers everything the confirm step can actually write.
    ready = sum(
        1 for r in preview_rows
        if r["status"] in ("ready", "update_existing", "auto_create",
                           "new_param", "new_param_heading")
    )
    warning = sum(
        1 for r in preview_rows
        if r["status"] in ("new_param_heading", "no_param_match", "no_cp_param",
                           "no_product_id", "no_vendor")
    )
    return RulesImportPreview(
        file_path=dest,
        sheets_parsed=parsed["sheets_parsed"],
        total_rules=len(preview_rows),
        ready_count=ready,
        warning_count=warning,
        rules=[RulePreviewRow(**r) for r in preview_rows],
    )


@router.post("/import-preview-saved", response_model=RulesImportPreview)
def import_preview_saved(
    file_name: str = Form(...),
    lang: str = Form("zh-TW"),
    site: str = Form(""),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Re-read a sheet already uploaded, by its original name.

    Rows that could not be identified were only ever page state: refreshing
    took them with it, and the only way back to "these 6 still need a model"
    was to find the file and upload it again. The file is already on disk under
    a deterministic name, so reading it again is cheaper and — because the
    preview is rebuilt against the database as it stands now — more correct
    than restoring what the browser remembered.
    """
    dest = _sheet_path(site or user.domain, file_name)
    if not os.path.exists(dest):
        raise HTTPException(404, _err(lang, "no_file"))

    target = site or user.domain
    if can_see_all_domains(user) and not target:
        raise HTTPException(400, _err(lang, "no_site_for_import"))

    try:
        parsed = parse_review_rules_excel(dest)
    except Exception as e:
        raise HTTPException(400, _err(lang, "parse_failed", detail=str(e)))
    rows = build_import_preview(db, parsed["rules"], domain=target)
    return _preview_response(dest, parsed, rows)


def _fold_twins(db: Session, product_id: int, param_name: str, existing):
    """Leave one rule for this measurement, and return it.

    The survivor is the rule whose name the CP files actually report, because
    that is the one that answers without relying on resolution. Where this
    product has no CP data yet, the oldest rule stands — it is the one any
    alias or hand-made mapping already points at.

    Returns None when there is nothing to fold, so the caller's own lookups
    stand.
    """
    rules = (db.query(ReviewRule)
             .filter(ReviewRule.product_id == product_id)
             .order_by(ReviewRule.id).all())
    twins = [r for r in rules
             if same_measurement(param_name, [r.param_name]) is not None]
    if len(twins) < 2:
        return existing if existing in twins else None

    # Never two test-named rules. Matched one at a time, a heading such as
    # "VTH  @250uA" pairs with VTH1_250UA and with VTH2_250UA alike, and the
    # fold would keep one and delete the other — two different tests. Which
    # one a heading means is a question for the person who wrote the sheet, so
    # nothing is folded; a rule named after a test is never deleted here.
    if sum(1 for r in twins if not is_heading(r.param_name)) > 1:
        return existing if existing in twins else None

    measured = {r[0] for r in db.execute(text("""
        SELECT DISTINCT ev.param_name FROM electrical_values ev
        JOIN die_data d ON ev.die_id = d.id
        JOIN wafers w ON d.wafer_id = w.id
        JOIN lots l ON w.lot_id = l.id
        WHERE l.product_id = :p
    """), {"p": product_id})}
    survivor = next((r for r in twins if r.param_name in measured), twins[0])
    for r in twins:
        if r.id != survivor.id:
            db.delete(r)
    return survivor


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
    merged = 0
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
    # no_param_match joins them: it only ever fires when the product *does*
    # have CP parameters and none of them is this one, so the rule would sit in
    # the table measuring nothing. A product with no CP data yet is a different
    # status (new_param) and still imports — setting limits ahead of a first
    # delivery is normal.
    BLOCKED = {"no_vendor", "no_cp_param", "no_param_match"}

    for item in req.rules:
        status = getattr(item, "status", "") or ""
        # no_product_id is blocked only while it is still unresolved. The
        # preview lets a person say which product an unrecognised 型號 is, and
        # that answer arrives as a product_id on a row the server itself had
        # refused — the whole point being that the mapping exists nowhere in the
        # data and only a person can supply it.
        resolved_by_hand = (item.param_name_excel or "") not in ("", item.param_name)
        if (status in BLOCKED and not resolved_by_hand)                 or (status == "no_product_id" and not item.product_id):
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
        if item.external_code or item.product_code_pjxz or item.package_codes:
            prod = db.query(Product).filter(Product.id == product_id).first()
            if prod is not None:
                if item.external_code and not prod.external_code:
                    prod.external_code = item.external_code
                if item.product_code_pjxz:
                    if not prod.package_code:
                        prod.package_code = item.product_code_pjxz
                    # All of them, not only the first. One chip ships under
                    # several package codes, and keeping one left a sheet keyed
                    # on any other unable to find its chip.
                    _record_package_code(db, prod.id, item.product_code_pjxz)
                for code in item.package_codes or []:
                    _record_package_code(db, prod.id, code)

        # A heading resolved by hand is worth keeping. Recorded per product,
        # because the same heading means a different test on a different part.
        heading = (item.param_name_excel or "").strip()
        if heading and heading != item.param_name:
            known = (db.query(ParamAlias)
                     .filter(ParamAlias.product_id == product_id,
                             ParamAlias.sheet_name == heading).first())
            if known is None:
                db.add(ParamAlias(product_id=product_id, sheet_name=heading,
                                  param_name=item.param_name, created_by=user.id))
            elif known.param_name != item.param_name:
                known.param_name = item.param_name

        existing = (
            db.query(ReviewRule)
            .filter(
                ReviewRule.product_id == product_id,
                ReviewRule.param_name == item.param_name,
            )
            .first()
        )
        # The person said this column means that test. If a rule is already
        # filed under the column heading, it is the same limit — rename it.
        # Creating a second one was how JA30070B ended up holding both
        # "BVDSS @250uA" and "BVDS1_250uA&Bin5": one answered, one inert, and
        # the inert one then reported as a problem the answer had just caused.
        if existing is None and heading and heading != item.param_name:
            existing = (
                db.query(ReviewRule)
                .filter(ReviewRule.product_id == product_id,
                        ReviewRule.param_name == heading)
                .first()
            )
            if existing is not None:
                existing.param_name = item.param_name

        # Every rule on this product that names the same measurement, under
        # whatever spelling. 徐州's two documents name one test two ways, and
        # matching on the stored name alone filed a second rule rather than
        # correcting the first: the test-named one kept answering while the
        # heading-named one sat inert with the newer limits on it.
        #
        # Folding them here, rather than only avoiding new duplicates, is what
        # makes re-importing the sheet enough to put the data right — which is
        # what anyone would reasonably expect a fixed import to do.
        folded = _fold_twins(db, product_id, item.param_name, existing)
        if folded is not None:
            existing = folded
            merged += 1

        if existing is None and item.rename_from:
            # The same limit under a name the CP files never report. Renaming
            # it keeps one rule where there would otherwise be two, one of them
            # permanently unmeasured.
            existing = (
                db.query(ReviewRule)
                .filter(
                    ReviewRule.product_id == product_id,
                    ReviewRule.param_name == item.rename_from,
                )
                .first()
            )
            if existing is not None:
                existing.param_name = item.param_name
        if existing:
            # Only the cells the sheet fills. A blank — or "/" — used to be
            # written as "no limit", so a sheet carrying CP and TMTT cleared the
            # 特規 someone had entered by hand, and one carrying 特規 alone
            # cleared the CP limits a template import had just brought in. Now
            # that rules arrive three ways, a blank means "not this sheet's
            # business". Clearing a limit is done on the screen.
            moved = False
            for field in _LIMIT_FIELDS[1:]:
                value = getattr(item, field)
                if value is not None and getattr(existing, field) != value:
                    setattr(existing, field, value)
                    moved = True
            if moved or (item.rename_from and existing.param_name == item.param_name):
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
    # Same reason as in _file_revision: the rules just added are pending, and
    # autoflush is off, so the snapshot would be taken without them.
    db.flush()
    revision = RuleRevision(
        domain=domain,
        version=current_version(db, domain) + 1,
        action="import",
        file_name=req.file_name,
        note=req.note,
        changed_by=user.id,
        rules_before=rules_before,
        rules_after=rules_before + created,
        # These come from the request, so they are already plain floats — but
        # the column is JSON and the coercion is free, and the one place that
        # skipped it is the one that broke.
        changes=audit.jsonable([{
            "product": r.product_code, "param": r.param_name,
            "q1": [r.q1_lower, r.q1_upper], "q2": [r.q2_lower, r.q2_upper],
            "q3": [r.q3_lower, r.q3_upper],
        } for r in req.rules[:500]]),
        # `changes` above is capped and records only what the sheet wrote. The
        # snapshot is neither: a restore has to be able to put back limits this
        # import replaced, and those appear nowhere else.
        snapshot=_ruleset_snapshot(db, domain),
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

    # The sheet is kept while any of its rows is still unanswered, and only
    # then deleted. It used to be deleted here every time, which is what made
    # the unanswered rows unreachable: the one endpoint that could rebuild
    # them reads the file, so it answered 404 and the page fell back to a copy
    # the browser had kept — one machine's copy, frozen at the moment it was
    # taken. Those rows are the whole point of the preview, and they were the
    # one thing the import threw away.
    # Whether anything only a person can settle is still outstanding is read from
    # the sheet against the database as it now stands — NOT from `skipped`. The
    # client sends only the importable rows to confirm (see RulesPage), so
    # `skipped` was 0 even when the sheet still held unanswered rows (an
    # unidentified 型號, a column matching no test), and this deleted the sheet
    # and made those rows unreachable — which is exactly why the 須確認 badge
    # never came back on refresh. Re-read the file (the same reading
    # import_pending does) and keep it while anything in it still needs an answer.
    if req.file_path and os.path.exists(req.file_path):
        try:
            leftover = parse_review_rules_excel(req.file_path)
            still = build_import_preview(db, leftover["rules"], domain=target_domain)
            if not any(r["status"] in _NEEDS_ANSWER for r in still):
                os.remove(req.file_path)
        except Exception:
            pass

    return RulesImportResult(
        created=created,
        updated=updated,
        skipped=skipped,
        products_created=products_created,
    )


@router.get("/import-pending", response_model=RulesImportPreview | None)
def import_pending(
    site: str = Query("", description="廠區；管理者必填"),
    lang: str = Query("zh-TW"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """The sheet this site still has unanswered rows in, rebuilt from scratch.

    Not a record of what was left — a reading of the sheet against the database
    as it stands. So it is the same for everyone at that site, it survives a
    refresh, and it shrinks by itself as the products it was waiting for get
    created, whether by a dropdown here or by someone importing a fuller sheet.

    Returns null when there is nothing outstanding.
    """
    # A site user gets their own. An administrator has no site of their own,
    # so naming none means every site they can see — otherwise the badge was
    # simply never there for the account that spends the most time looking at
    # all of them, which is how this read as "it disappears on refresh".
    if site and can_see_all_domains(user):
        wanted = [site]
    elif user.domain:
        wanted = [user.domain]
    elif can_see_all_domains(user):
        wanted = None          # anything on disk
    else:
        return None

    # Sheets on disk, newest first. One is kept only while something in it is
    # unanswered, so finding one is itself the signal — including a sheet
    # uploaded and left on the preview screen, which never reached a confirmed
    # import.
    try:
        names = [n for n in os.listdir(settings.UPLOAD_DIR)
                 if n.startswith("rules_import_")]
    except OSError:
        return None
    names.sort(key=lambda n: os.path.getmtime(os.path.join(settings.UPLOAD_DIR, n)),
               reverse=True)

    for name in names:
        # rules_import_<SITE>__<original name>. A sheet saved before the site
        # was part of the name has no site to read, and is only offered to an
        # administrator, who can tell from the file which one it is.
        rest = name[len("rules_import_"):]
        owner, sep, _ = rest.partition("__")
        if not sep:
            owner = None
        if wanted is not None and owner not in wanted:
            continue
        domain = owner or (wanted[0] if wanted else None)
        if not domain:
            continue

        dest = os.path.join(settings.UPLOAD_DIR, name)
        try:
            parsed = parse_review_rules_excel(dest)
        except Exception:
            continue
        preview = build_import_preview(db, parsed["rules"], domain=domain)
        if not any(r["status"] in _NEEDS_ANSWER for r in preview):
            # Everything in it has been answered since. Nothing is waiting, and
            # the sheet has no further use.
            try:
                os.remove(dest)
            except OSError:
                pass
            continue
        return _preview_response(dest, parsed, preview)
    return None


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
    names = _user_names(db, {r.changed_by for r in rows})
    return [{
        "id": r.id,
        "domain": r.domain,
        "version": r.version,
        "action": r.action,
        "fileName": r.file_name,
        "changedBy": r.changed_by,
        # The list showed a version, a time and two counts — not who, and not
        # what. 徐州 could not tell which version to restore without opening
        # the audit log beside it.
        "changedByName": names.get(r.changed_by),
        "changedAt": r.changed_at.isoformat() if r.changed_at else None,
        "note": r.note,
        "rulesBefore": r.rules_before,
        "rulesAfter": r.rules_after,
        "changeCount": len(r.changes or []),
        # Revisions written before migration 029 have nothing to restore from.
        # Saying so here keeps the button honest rather than letting it fail.
        "canRestore": r.snapshot is not None,
        "ruleCount": len(r.snapshot) if r.snapshot is not None else None,
    } for r in rows]


def _user_names(db: Session, ids) -> dict:
    ids = [i for i in ids if i]
    if not ids:
        return {}
    return {u.id: u.name for u in db.query(User).filter(User.id.in_(ids)).all()}


_Q_FIELDS = ["q1_lower", "q1_upper", "q2_lower", "q2_upper", "q3_lower", "q3_upper"]


def _limits(row: dict | None) -> dict | None:
    if row is None:
        return None
    return {f: row.get(f) for f in _Q_FIELDS}


def _snapshot_diff(before: list, after: list) -> list[dict]:
    """Every rule that differs between two snapshots of one site."""
    key = lambda r: (r.get("product_code") or "", r.get("param_name") or "")  # noqa: E731
    old = {key(r): r for r in before}
    new = {key(r): r for r in after}
    out = []
    for k in sorted(set(old) | set(new)):
        a, b = old.get(k), new.get(k)
        if a is None:
            kind = "added"
        elif b is None:
            kind = "removed"
        elif _limits(a) != _limits(b):
            kind = "changed"
        else:
            continue
        out.append({"product": k[0], "param": k[1], "kind": kind,
                    "before": _limits(a), "after": _limits(b)})
    return out


def _recorded_changes(rev: RuleRevision) -> list[dict]:
    """The same shape, read from what the revision wrote down about itself.

    Only for revisions whose neighbour has no snapshot (before migration 029).
    Less than the snapshot diff: an import recorded the values it wrote and
    not the ones they replaced, so its rows have no `before`."""
    out = []
    for c in rev.changes or []:
        product, param, action = c.get("product"), c.get("param"), c.get("action")
        if action == "create":
            out.append({"product": product, "param": param, "kind": "added",
                        "before": None, "after": _limits(c.get("limits") or {})})
        elif action == "delete":
            out.append({"product": product, "param": param, "kind": "removed",
                        "before": _limits(c.get("limits") or {}), "after": None})
        elif action == "update":
            diff = c.get("changes") or {}
            before = {f: (diff[f][0] if f in diff else None) for f in _Q_FIELDS}
            after = {f: (diff[f][1] if f in diff else None) for f in _Q_FIELDS}
            out.append({"product": product, "param": param, "kind": "changed",
                        "before": before, "after": after})
        elif action == "clear":
            for r in c.get("rules") or []:
                out.append({"product": product, "param": r.get("param"),
                            "kind": "removed", "before": _limits(r), "after": None})
        elif "q1" in c or "q2" in c or "q3" in c:
            # An import row: what it wrote, with nothing on what it replaced.
            after = {}
            for q in ("q1", "q2", "q3"):
                lo, hi = (c.get(q) or [None, None])[:2]
                after["%s_lower" % q], after["%s_upper" % q] = lo, hi
            out.append({"product": product, "param": param, "kind": "written",
                        "before": None, "after": after})
    return out


@router.get("/revisions/{revision_id}")
def get_rule_revision(revision_id: int, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    """One version in full: who, what, and every rule it changed.

    The change list is the difference between this version's snapshot and the
    one before it in the same site, so every kind of version reads the same —
    an import included, which recorded only the values it wrote. Versions from
    before snapshots existed fall back to what they recorded about themselves.
    """
    rev = db.query(RuleRevision).filter(RuleRevision.id == revision_id).first()
    # 404 for another site's, as everywhere: a site has no business learning
    # what another site changed, or that it changed anything.
    if rev is None or (not can_see_all_domains(user) and rev.domain != user.domain):
        raise HTTPException(404, "找不到此版次")

    prev = (db.query(RuleRevision)
            .filter(RuleRevision.domain == rev.domain,
                    RuleRevision.version < rev.version)
            .order_by(RuleRevision.version.desc())
            .first())
    if rev.snapshot is not None and (prev is None or prev.snapshot is not None):
        changes = _snapshot_diff(prev.snapshot if prev else [], rev.snapshot)
        source = "snapshot"
    else:
        changes = _recorded_changes(rev)
        source = "recorded"

    return {
        "id": rev.id,
        "domain": rev.domain,
        "version": rev.version,
        "previousVersion": prev.version if prev else None,
        "action": rev.action,
        "fileName": rev.file_name,
        "note": rev.note,
        "changedAt": rev.changed_at.isoformat() if rev.changed_at else None,
        "changedByName": _user_names(db, {rev.changed_by}).get(rev.changed_by),
        "rulesBefore": rev.rules_before,
        "rulesAfter": rev.rules_after,
        "canRestore": rev.snapshot is not None,
        "ruleCount": len(rev.snapshot) if rev.snapshot is not None else None,
        "diffSource": source,
        "changes": audit.jsonable(changes),
    }


@router.post("/revisions/{revision_id}/restore")
def restore_rule_revision(revision_id: int, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    """Put the site's rules back to how this version left them.

    Applied as a copy of that version's snapshot, not as a replay of the
    revisions in between: replaying cannot undo an import, which records the
    limits it wrote and not the ones it replaced.

    History is never rewritten. The restore is itself a new version, with its
    own snapshot, so the thing being undone stays on the record and the restore
    can in turn be undone.
    """
    rev = db.query(RuleRevision).filter(RuleRevision.id == revision_id).first()
    if not rev:
        raise HTTPException(404, "找不到版次")
    if not can_see_all_domains(user) and rev.domain != user.domain:
        raise HTTPException(404, "找不到版次")
    if rev.snapshot is None:
        raise HTTPException(
            400, "此版次早於快照功能，沒有留下完整規則內容，無法還原。")

    domain = rev.domain
    # Products are per site and keyed on their code, which is what the snapshot
    # carries. A product the snapshot names but the site no longer has cannot
    # be rebuilt from limits alone, so it is reported rather than guessed at.
    products = {p.product_code: p for p in
                db.query(Product).filter(Product.domain == domain).all()}
    current = {(r.product_id, r.param_name): r for r in
               db.query(ReviewRule)
               .join(Product, ReviewRule.product_id == Product.id)
               .filter(Product.domain == domain).all()}

    before_count = len(current)
    created = updated = 0
    missing: list[str] = []
    keep: set[tuple[int, str]] = set()

    for row in rev.snapshot:
        code = row.get("product_code")
        param = row.get("param_name")
        product = products.get(code)
        if product is None or not param:
            if code and code not in missing:
                missing.append(code)
            continue
        key = (product.id, param)
        keep.add(key)
        limits = {f: row.get(f) for f in _LIMIT_FIELDS if f != "param_name"}
        rule = current.get(key)
        if rule is None:
            db.add(ReviewRule(product_id=product.id, param_name=param,
                              created_by=user.id, **limits))
            created += 1
        else:
            if any(getattr(rule, f) != v for f, v in limits.items()):
                for f, v in limits.items():
                    setattr(rule, f, v)
                updated += 1

    # Anything added since that version goes, or this would be a merge rather
    # than a restore — and a merge would leave limits nobody chose.
    removed = 0
    for key, rule in current.items():
        if key not in keep:
            db.delete(rule)
            removed += 1
    db.flush()

    after_count = before_count + created - removed
    summary = "還原至 v%d：%d 筆規則（新增 %d、修改 %d、刪除 %d）" % (
        rev.version, len(keep), created, updated, removed)
    version = current_version(db, domain) + 1
    db.add(RuleRevision(
        domain=domain, version=version, action="restore",
        file_name=None, note=summary, changed_by=user.id,
        rules_before=before_count, rules_after=after_count,
        changes=audit.jsonable([{"restoredFrom": rev.version,
                                 "created": created, "updated": updated,
                                 "deleted": removed, "missing": missing}]),
        snapshot=_ruleset_snapshot(db, domain),
    ))
    audit.record(db, user, "restore_rules", audit.RULE, rev.id,
                 summary=summary, domain=domain,
                 detail={"restoredFrom": rev.version, "ruleVersion": version,
                         "created": created, "updated": updated,
                         "deletedRules": removed,
                         "missingProducts": missing or None})
    db.commit()
    return {
        "success": True,
        "version": version,
        "restoredFrom": rev.version,
        "created": created,
        "updated": updated,
        "deleted": removed,
        "missingProducts": missing,
    }


@router.get("/vendor-params", response_model=list[str])
def list_vendor_template_params(vendor_id: int, site: str = "",
                                db: Session = Depends(get_db),
                                user: User = Depends(get_current_user)):
    """The electrical tests a vendor's CP template says its files contain.

    徐州 reported both halves of the same thing: a vendor and its CP template
    are set up, and 新增審核規則 then offers nothing to pick. Every other source
    we had is downstream of an upload — the tests a product's CP files have
    actually reported, and the rules it already has — so a product that has
    never been uploaded for has no names anywhere, which is exactly when the
    rules are being written.

    The template is the one place that knows before any data arrives: it was
    built from a real file of that vendor's, and its header row names every
    test the vendor ships. Read from the stored sample rather than recorded at
    save time, so editing the template cannot leave a stale list behind.

    Vendor-scoped on purpose, and only for naming. It is not a claim that any
    particular 型號 runs all of these — the card's "N 項未設" count stays
    product-specific.
    """
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        raise HTTPException(404, "找不到廠商")

    q = db.query(VendorFormat).filter(VendorFormat.vendor_id == vendor_id)
    if can_see_all_domains(user):
        # An administrator may narrow to one site, or read them all.
        if site:
            q = formats_for_site(q, site)
    else:
        # The site's own templates only, the same rule as everywhere else.
        q = scope_formats_by_domain(q, user)
    formats = q.all()
    if not formats:
        return []

    names: list[str] = []
    seen: set[str] = set()
    for fmt in formats:
        sample = (db.query(VendorFormatSample)
                  .filter(VendorFormatSample.vendor_format_id == fmt.id)
                  .order_by(VendorFormatSample.id.desc())
                  .first())
        if not sample:
            continue
        path = os.path.join(settings.UPLOAD_DIR, sample.stored_name)
        if not os.path.exists(path):
            continue
        try:
            found = _template_param_names(fmt, path)
        except Exception:  # noqa: BLE001
            # One unreadable sample must not empty the whole list: the other
            # templates of this vendor are still worth offering.
            continue
        for n in found:
            if n and n not in seen:
                seen.add(n)
                names.append(n)
    return names


def _template_param_names(fmt: VendorFormat, path: str) -> list[str]:
    """Run the template over its own sample and return the header names."""
    from app.services.parser.dynamic_parser import DynamicParser

    parser = DynamicParser(
        vendor_code="template",
        header_row=fmt.header_row,
        data_start_row=fmt.data_start_row,
        lower_limit_row=fmt.lower_limit_row or 1,
        upper_limit_row=fmt.upper_limit_row or 1,
        electrical_start_col=fmt.electrical_start_col,
        bin_col=fmt.bin_col or 1,
        wafer_id_col=fmt.wafer_id_col,
        wafer_id_source=fmt.wafer_id_source or "column",
        wafer_id_cell=fmt.wafer_id_cell,
        wafer_id_label=fmt.wafer_id_label,
        wafer_id_pattern=fmt.wafer_id_pattern,
        x_coord_col=fmt.x_coord_col,
        y_coord_col=fmt.y_coord_col,
        product_id_col=fmt.product_id_col,
        lot_id_col=fmt.lot_id_col,
        product_id_cell=fmt.product_id_cell,
        lot_id_cell=fmt.lot_id_cell,
        product_id_label=fmt.product_id_label,
        lot_id_label=fmt.lot_id_label,
        product_id_pattern=fmt.product_id_pattern,
        lot_id_pattern=fmt.lot_id_pattern,
        product_id_filename_pattern=fmt.product_id_filename_pattern,
        lot_id_filename_pattern=fmt.lot_id_filename_pattern,
        id_header_row=fmt.id_header_row,
        unit_row=fmt.unit_row,
        sheet_selector=fmt.sheet_selector,
        param_cols=fmt.param_cols,
        text_delimiter=fmt.text_delimiter,
        fixed_die_count=fmt.fixed_die_count,
        pass_rule=fmt.pass_rule,
        pass_col=fmt.pass_col,
        pass_value=fmt.pass_value,
    )
    return list(parser.preview(path).get("paramNames") or [])


@router.get("/products/params", response_model=dict[str, list[str]])
def list_all_product_params(db: Session = Depends(get_db),
                            user: User = Depends(get_current_user)):
    """Every visible product's CP-reported test names, keyed by product id.

    The per-product endpoint below needs one request per card, so the "N 項未設"
    badge could only appear after a card was opened — and a badge you have to
    open the thing to see cannot answer the question it exists for, which is
    "which of these am I not checking?".

    Declared before the per-product route so "params" is not read as an id;
    the two differ in shape anyway, but the order makes that independent of
    how the matcher happens to work.
    """
    ids = [r[0] for r in scope_products_by_domain(db.query(Product.id), user).all()]
    if not ids:
        return {}
    rows = db.execute(
        text("""
            SELECT DISTINCT l.product_id, ev.param_name
            FROM electrical_values ev
            JOIN die_data dd ON ev.die_id = dd.id
            JOIN wafers w ON dd.wafer_id = w.id
            JOIN lots l ON w.lot_id = l.id
            WHERE l.product_id IN :pids
        """).bindparams(bindparam("pids", expanding=True)),
        {"pids": ids},
    ).fetchall()

    # A test the product records under another spelling (VBA import) is
    # listed by the rule's name, so the badge does not count it as unset.
    spelling = {(a.product_id, a.sheet_name): a.param_name
                for a in db.query(ParamAlias).filter(ParamAlias.product_id.in_(ids))}
    out: dict[str, set] = {}
    for pid, name in rows:
        if name:
            out.setdefault(str(pid), set()).add(spelling.get((pid, name), name))
    return {pid: sorted(names) for pid, names in out.items()}


@router.get("/products/{product_id}/params", response_model=list[str])
def list_product_params(product_id: int, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    """The tests this product's CP files actually report.

    What the import preview offers when a sheet's column heading names no test
    the product runs. Only these names are worth choosing: a limit on anything
    else is never measured.
    """
    product = _owned_product(db, product_id, user)
    return get_product_param_names(db, product.id)
