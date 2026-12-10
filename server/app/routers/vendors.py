from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.services import audit
from app.dependencies import get_db, get_current_user, can_see_all_domains, scope_products_by_domain, scope_formats_by_domain, formats_for_site
from app.models.user import User
from app.models.vendor import (
    Vendor, VendorFormat, VendorDomain, VendorFormatDomain,
    VendorFormatSample, VendorFormatRevision,
)
from app.services.ad_auth import AD_DOMAINS
from app.models.product import Product
from app.models.lot import Lot
from app.models.wafer import Wafer
from app.models.analytics import CpkResult as CpkResultModel
from app.models.ai import AiAnomaly
from app.models.vendor_score import VendorScore
from app.services.format_health import cached_check, check_format
from app.services.site_copy import CopyError, copy_format_to_site
from app.schemas.vendor import (
    ProductCreate,
    ProductDisplayNameUpdate,
    ProductDomainUpdate,
    ProductVendorUpdate,
    VendorCreate,
    VendorUpdate, VendorResponse,
    VendorFormatCreate, VendorFormatUpdate, VendorFormatResponse,
    ProductResponse,
)

router = APIRouter(prefix="/api/vendors", tags=["vendors"])


@router.get("", response_model=list[VendorResponse])
def list_vendors(site: str = "", db: Session = Depends(get_db),
                 user: User = Depends(get_current_user), q: str = ""):
    """List vendors visible to the caller's site. A vendor with NO site links is
    unassigned and visible to everyone; otherwise a site user sees only vendors
    linked to their domain. Admin sees all (optionally narrowed by `site`)."""
    from collections import defaultdict
    dmap: dict[int, list[str]] = defaultdict(list)
    for vd in db.query(VendorDomain).all():
        dmap[vd.vendor_id].append(vd.domain)

    # Which sites each vendor has a template for ("" = unassigned), and how
    # many per site, so a site user can be told about their own only.
    fmap: dict[int, list[str]] = defaultdict(list)
    fcount: dict[tuple, int] = defaultdict(int)
    shared: dict[int, list[str]] = defaultdict(list)
    for fid, sdom in db.query(VendorFormatDomain.vendor_format_id, VendorFormatDomain.domain).all():
        shared[fid].append(sdom)
    for fid, vid, fdom in db.query(VendorFormat.id, VendorFormat.vendor_id, VendorFormat.domain).all():
        # A shared template counts for every site that may use it.
        for tag in dict.fromkeys([fdom or "", *shared.get(fid, [])]):
            fcount[(vid, tag)] += 1
            if tag not in fmap[vid]:
                fmap[vid].append(tag)

    admin = can_see_all_domains(user)
    # Search: a vendor's code or name, or the name or sample file of a template
    # the caller can see - "L00698" finds 莫迅, 綠星 finds 绿星. The templates
    # that matched come back so the list can open them.
    from app.services.vba_import import _name_key
    key = _name_key(q)
    hits: dict[int, list[dict]] = defaultdict(list)
    if key:
        samples: dict[int, list[str]] = defaultdict(list)
        for fid, fname in db.query(VendorFormatSample.vendor_format_id, VendorFormatSample.file_name).all():
            samples[fid].append(fname or "")
        own = None if admin else (user.domain if user else None)
        for f in db.query(VendorFormat).all():
            sites = [f.domain or "", *shared.get(f.id, [])]
            if admin and site and site not in sites:
                continue
            if not admin and user is not None and not (own and own in sites):
                continue
            via = next((n for n in [f.format_name or "", *samples.get(f.id, [])]
                        if key in _name_key(n)), None)
            if via is not None:
                hits[f.vendor_id].append({"id": f.id, "name": f.format_name, "domain": f.domain,
                                          "via": None if via == f.format_name else via})
    from app.services.vendor_status import disabled_sites
    off = disabled_sites(db)
    out = []
    for v in db.query(Vendor).order_by(Vendor.code).all():
        if key and v.id not in hits and key not in _name_key(v.code) and key not in _name_key(v.name):
            continue
        vdomains = sorted(dmap.get(v.id, []))
        if not admin and user is not None:
            visible = (not vdomains) or (user.domain in vdomains)
            if not visible:
                continue
        elif admin and site:  # admin narrowing to one site
            if site not in vdomains:
                continue
        # What this caller can actually use. Visibility of the vendor itself is
        # unchanged above — only the badges now describe the contents.
        all_sites = sorted(fmap.get(v.id, []))
        if admin or user is None:
            usable, shown_sites, declared = all_sites, all_sites, vdomains
        else:
            # A site account is told about its own site and nothing else —
            # not how many templates other sites keep, not which other sites
            # the vendor is linked to, and not the unassigned ones (see
            # scope_formats_by_domain). The count used to include every
            # site's, so 徐州 read "4 份模板" over a list that showed fewer.
            own = user.domain or None
            usable = [d for d in all_sites if own and d == own]
            shown_sites = usable
            declared = [d for d in vdomains if own and d == own]
        out.append(VendorResponse(
            id=v.id, name=v.name, code=v.code, domains=declared,
            formatCount=sum(fcount.get((v.id, d), 0) for d in usable),
            formatDomains=shown_sites,
            templateSites=usable,
            matchedTemplates=hits.get(v.id, []),
            # Every site the vendor is shared with, so the list can show that
            # 晶新微 is 徐州's too - the badges above only describe templates.
            linkedSites=vdomains,
            # Sites that switched it off; a site account sees only its own.
            disabledSites=off.get(v.id, []) if (admin or user is None)
            else [d for d in off.get(v.id, []) if d == user.domain],
        ))
    return out


def _same_name(a: str | None, b: str | None) -> bool:
    return (a or "").strip().casefold() == (b or "").strip().casefold()


@router.post("", response_model=VendorResponse)
def create_vendor(req: VendorCreate, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    code = req.code.strip().upper()
    existing = db.query(Vendor).filter(Vendor.code == code).first()
    if existing:
        return _link_existing_vendor(db, user, existing, req.name)
    vendor = Vendor(code=req.code.upper(), name=req.name)
    db.add(vendor)
    db.flush()
    # A site user's new vendor belongs to their site; an admin creates an
    # unassigned vendor (visible to all until scoped).
    domains: list[str] = []
    if not can_see_all_domains(user) and user.domain:
        db.add(VendorDomain(vendor_id=vendor.id, domain=user.domain))
        domains = [user.domain]
    db.commit()
    db.refresh(vendor)
    return VendorResponse(id=vendor.id, name=vendor.name, code=vendor.code, domains=domains)


def _link_existing_vendor(db: Session, user: User, vendor: Vendor, name: str) -> VendorResponse:
    """A code another site already uses.

    A vendor is a company and its code is shared by every site; what a site
    sees is the vendors linked to it. 無錫 went to add 莫迅 as MX, which 徐州 had
    already created — invisible to 無錫, and refused as a duplicate with no way
    forward. The same company under the same name now gets 無錫 linked to it.
    Templates stay per site: linking shows neither site the other's.

    A different name is a different company that happens to want the code, and
    is refused with the name in the way.
    """
    domains = [d.domain for d in
               db.query(VendorDomain).filter(VendorDomain.vendor_id == vendor.id).all()]
    site = None if can_see_all_domains(user) else user.domain
    if not site or site in domains or not domains:
        # An administrator, a site that already has it, or a vendor every site
        # already sees: there is nothing to link.
        raise HTTPException(400, "廠商代碼 %s 已存在（%s）" % (vendor.code, vendor.name))
    if not _same_name(vendor.name, name):
        raise HTTPException(
            400, "廠商代碼 %s 已被其他廠區的「%s」使用。若是同一家廠商，請把名稱填成「%s」；"
                 "不是的話，請換一個代碼。" % (vendor.code, vendor.name, vendor.name))
    db.add(VendorDomain(vendor_id=vendor.id, domain=site))
    audit.record(db, user, "link_vendor", audit.VENDOR, vendor.id, domain=site,
                 summary="廠商 %s（%s）加入廠區 %s" % (vendor.code, vendor.name, site),
                 detail={"code": vendor.code, "name": vendor.name, "site": site,
                         "alreadyIn": domains})
    db.commit()
    # Shown as this site sees it: its own link, no templates yet.
    return VendorResponse(id=vendor.id, name=vendor.name, code=vendor.code,
                          domains=[site], linkedExisting=True)


@router.put("/{vendor_id}", response_model=VendorResponse)
def update_vendor(vendor_id: int, req: VendorUpdate,
                  db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Rename a vendor. Only a site that may see it may rename it."""
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        raise HTTPException(404, "Vendor not found")

    name = (req.name or "").strip()
    if not name:
        raise HTTPException(400, "廠商名稱不能留空")
    if len(name) > 100:
        raise HTTPException(400, "廠商名稱過長")

    # A site user may only rename a vendor their own site uses. A vendor with
    # no site is shared, and renaming a shared one is an administrator's call.
    domains = [d.domain for d in
               db.query(VendorDomain).filter(VendorDomain.vendor_id == vendor_id).all()]
    if not can_see_all_domains(user):
        if not user.domain or (domains and user.domain not in domains):
            raise HTTPException(403, "只能修改本廠區的廠商")
        if not domains:
            raise HTTPException(403, "共用廠商請由系統管理者修改")

    before = vendor.name
    if before == name:
        return VendorResponse(id=vendor.id, name=vendor.name,
                              code=vendor.code, domains=domains)
    vendor.name = name
    audit.record(db, user, "update_vendor", audit.VENDOR, vendor.id,
                 domain=user.domain,
                 summary="廠商 %s 改名：%s → %s" % (vendor.code, before, name),
                 detail={"code": vendor.code, "from": before, "to": name})
    db.commit()
    db.refresh(vendor)
    return VendorResponse(id=vendor.id, name=vendor.name,
                          code=vendor.code, domains=domains)


@router.delete("/{vendor_id}")
def delete_vendor(vendor_id: int, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Delete a vendor, its site links and its format templates.

    Refused while any lot exists for the vendor: CP data is the record of what
    was actually shipped and reviewed, and removing the vendor would orphan it.
    The counts come back with the refusal so the caller can say what is in the
    way rather than just failing.

    A site user may only delete a vendor their own site can see, and never one
    shared with another site — deleting it there would remove it for everyone.
    """
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        raise HTTPException(404, "找不到廠商")

    domains = [d.domain for d in
               db.query(VendorDomain).filter(VendorDomain.vendor_id == vendor_id).all()]
    if not can_see_all_domains(user):
        if domains and user.domain not in domains:
            raise HTTPException(404, "找不到廠商")
        others = [d for d in domains if d != user.domain]
        if others:
            raise HTTPException(
                400, "此廠商同時屬於其他廠區（%s），請由管理員處理" % "、".join(others))

    products = db.query(Product).filter(Product.vendor_id == vendor_id).all()
    product_ids = [p.id for p in products]
    # Uploaded lots are never deleted, and neither are specs: a vendor with
    # either is switched off instead (2026-12-10). Deleting took the specs
    # with it - 璟茂's 2,787 VBA rules hung on one click.
    from app.services.vendor_status import what_blocks_delete
    held = what_blocks_delete(db, vendor_id)
    if held["lots"] or held["rules"] or held["specs"]:
        parts = []
        if held["lots"]:
            parts.append("%d 筆批次資料" % held["lots"])
        if held["rules"] or held["specs"]:
            parts.append("%d 條規格" % (held["rules"] + held["specs"]))
        raise HTTPException(
            400,
            "無法刪除：此廠商有%s（%d 個型號）。請改用「停用」：資料與規格都會保留，"
            "只是不能再上傳新的 CP，之後可以再啟用。" % ("、".join(parts), held["products"]))

    format_ids = [f.id for f in
                  db.query(VendorFormat).filter(VendorFormat.vendor_id == vendor_id).all()]
    if format_ids:
        # Samples and revisions reference the templates, so they go first.
        db.query(VendorFormatSample).filter(
            VendorFormatSample.vendor_format_id.in_(format_ids)
        ).delete(synchronize_session=False)
        db.query(VendorFormatRevision).filter(
            VendorFormatRevision.vendor_format_id.in_(format_ids)
        ).delete(synchronize_session=False)
        db.query(VendorFormat).filter(
            VendorFormat.vendor_id == vendor_id
        ).delete(synchronize_session=False)

    # Products with no lots carry only rules/specs, which go with the vendor.
    removed_products = 0
    if product_ids:
        from app.models.review import ReviewRule
        from app.models.spec import PackagingSpec
        db.query(ReviewRule).filter(
            ReviewRule.product_id.in_(product_ids)).delete(synchronize_session=False)
        db.query(PackagingSpec).filter(
            PackagingSpec.product_id.in_(product_ids)).delete(synchronize_session=False)
        removed_products = db.query(Product).filter(
            Product.vendor_id == vendor_id).delete(synchronize_session=False)

    # Rows that point at the vendor and mean nothing without it: its computed
    # scores (a vendor with no lots has nothing behind them) and any
    # per-vendor judging bar. Left in place, the foreign keys refused the
    # delete with a bare 500 - 強茂's leftover test vendors could not go.
    from app.models.vendor_score import VendorScore
    from app.models.review import ReviewThreshold
    db.query(VendorScore).filter(VendorScore.vendor_id == vendor_id).delete(synchronize_session=False)
    db.query(ReviewThreshold).filter(ReviewThreshold.vendor_id == vendor_id).delete(synchronize_session=False)
    db.query(VendorDomain).filter(
        VendorDomain.vendor_id == vendor_id).delete(synchronize_session=False)
    from app.services import audit
    audit.record(db, user, "delete_vendor", "vendor", vendor_id,
                 domain=domains[0] if len(domains) == 1 else None,
                 summary="刪除廠商 %s %s（模板 %d、型號 %d）" % (
                     vendor.code, vendor.name, len(format_ids), len(product_ids)),
                 detail={"code": vendor.code, "name": vendor.name, "sites": domains})
    db.delete(vendor)
    db.commit()
    return {"success": True, "deletedFormats": len(format_ids),
            "deletedProducts": removed_products}


class VendorSiteRequest(BaseModel):
    # The 廠區 to switch it at. A site user's own, always; an administrator
    # names one (or the vendor's only site is taken).
    site: str = ""


def _switch_site(db: Session, user: User, vendor: Vendor, site: str) -> str:
    domains = [d.domain for d in db.query(VendorDomain).filter(VendorDomain.vendor_id == vendor.id)]
    if not can_see_all_domains(user):
        if not user.domain or (domains and user.domain not in domains):
            raise HTTPException(404, "找不到廠商")
        return user.domain
    if site:
        return site
    if len(domains) == 1:
        return domains[0]
    raise HTTPException(400, "請選擇要停用或啟用的廠區")


@router.post("/{vendor_id}/disable")
def disable_vendor(vendor_id: int, req: VendorSiteRequest, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    """Switch a vendor off at one 廠區: nothing is deleted - templates, specs and
    uploaded lots stay - but that site cannot upload its CP until it is
    switched back on."""
    from app.models.vendor import VendorSiteDisabled
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        raise HTTPException(404, "找不到廠商")
    site = _switch_site(db, user, vendor, req.site)
    if not db.query(VendorSiteDisabled).filter_by(vendor_id=vendor_id, domain=site).first():
        db.add(VendorSiteDisabled(vendor_id=vendor_id, domain=site,
                                  disabled_by=getattr(user, "employee_id", None)))
        audit.record(db, user, "disable_vendor", "vendor", vendor_id, domain=site,
                     summary="停用廠商 %s %s（%s）" % (vendor.code, vendor.name, site),
                     detail={"code": vendor.code, "site": site})
    db.commit()
    return {"success": True, "site": site}


@router.post("/{vendor_id}/enable")
def enable_vendor(vendor_id: int, req: VendorSiteRequest, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    from app.models.vendor import VendorSiteDisabled
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        raise HTTPException(404, "找不到廠商")
    site = _switch_site(db, user, vendor, req.site)
    n = db.query(VendorSiteDisabled).filter_by(vendor_id=vendor_id, domain=site).delete()
    if n:
        audit.record(db, user, "enable_vendor", "vendor", vendor_id, domain=site,
                     summary="啟用廠商 %s %s（%s）" % (vendor.code, vendor.name, site),
                     detail={"code": vendor.code, "site": site})
    db.commit()
    return {"success": True, "site": site}


@router.post("/products", response_model=ProductResponse)
def create_product(req: ProductCreate, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    """Create a 型號 by hand, so its limits can be recorded before its first lot.

    Idempotent on (product_code, 廠區), which is the pair the table is unique
    on: asked for a product that already exists under the same vendor, it hands
    back that one. The caller is a form where someone types a code, and typing
    one that already exists means "this one", not "make a second".
    """
    code = (req.product_code or "").strip()
    if not code:
        raise HTTPException(400, "請輸入型號")

    vendor = db.query(Vendor).filter(Vendor.id == req.vendor_id).first()
    if not vendor:
        raise HTTPException(404, "找不到廠商")

    admin = can_see_all_domains(user)
    if admin:
        # An administrator has no site of their own, so there is nothing to
        # fall back to. Guessing here is what strands a product: NULL is not
        # "shared", it is "nobody can see this".
        if not req.domain:
            raise HTTPException(400, "請選擇廠區：未指定廠區的型號各廠區都看不到")
        domain = req.domain
    else:
        # A site user's product is their site's, whatever the form claims.
        if req.domain and req.domain != user.domain:
            raise HTTPException(403, "無法在其他廠區建立型號")
        if not user.domain:
            raise HTTPException(400, "此帳號沒有所屬廠區，無法建立型號")
        domain = user.domain

    # A site user may only hang a product off a vendor their site can see —
    # the same rule list_vendors applies, including "no links means shared".
    if not admin:
        links = [d.domain for d in
                 db.query(VendorDomain).filter(VendorDomain.vendor_id == vendor.id).all()]
        if links and user.domain not in links:
            raise HTTPException(404, "找不到廠商")

    existing = (db.query(Product)
                .filter(Product.product_code == code, Product.domain == domain)
                .first())
    if existing is not None:
        if existing.vendor_id != vendor.id:
            other = existing.vendor.code if existing.vendor else "—"
            raise HTTPException(
                400,
                f"{_site_name(domain)} 已有型號 {code}，隸屬廠商 {other}。"
                "請改用該型號，或先在廠商管理調整。",
            )
        return _product_response(existing)

    product = Product(product_code=code, vendor_id=vendor.id, domain=domain)
    db.add(product)
    db.flush()
    audit.record(db, user, "create_product", audit.PRODUCT, product.id,
                 summary="%s / %s 建立型號" % (vendor.code, code),
                 domain=domain,
                 detail={"productCode": code, "vendor": vendor.code, "domain": domain})
    db.commit()
    db.refresh(product)
    return _product_response(product)


@router.put("/products/{product_id}/display-name", response_model=ProductResponse)
def update_product_display_name(product_id: int, req: ProductDisplayNameUpdate,
                                db: Session = Depends(get_db),
                                user: User = Depends(get_current_user)):
    """Give a product the name people know it by. The code is not touched.

    Unique within the site against both names and codes: the dropdowns list
    them side by side, and two rows reading the same would be the confusion
    this exists to remove.
    """
    product = scope_products_by_domain(
        db.query(Product).filter(Product.id == product_id), user
    ).first()
    if product is None:
        raise HTTPException(404, "Product not found")

    name = (req.display_name or "").strip() or None
    if name and len(name) > 100:
        raise HTTPException(400, "名稱最多 100 個字")
    if name and name == product.product_code:
        name = None   # the same as showing the code
    if name:
        lowered = name.lower()
        others = (db.query(Product)
                  .filter(Product.domain == product.domain, Product.id != product.id)
                  .all())
        clash = next((o for o in others
                      if (o.display_name or "").lower() == lowered
                      or o.product_code.lower() == lowered), None)
        if clash is not None:
            raise HTTPException(
                400, "此廠區已有型號叫「%s」（%s），請換一個名稱。"
                     % (name, clash.product_code))

    before = product.display_name
    if before != name:
        product.display_name = name
        audit.record(db, user, "rename_product", audit.PRODUCT, product.id,
                     summary="%s 顯示名稱：%s → %s" % (
                         product.product_code, before or "（代碼）", name or "（代碼）"),
                     domain=product.domain,
                     detail={"productCode": product.product_code,
                             "from": before, "to": name})
    db.commit()
    db.refresh(product)
    return _product_response(product)


@router.put("/products/{product_id}/vendor", response_model=ProductResponse)
def update_product_vendor(product_id: int, req: ProductVendorUpdate,
                          db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    """Move a 型號 - with its rules, specs and lots - to another vendor.

    Everything hangs off the product, so the move is the one field. A site
    user may only move it to a vendor their own site can see.
    """
    product = scope_products_by_domain(
        db.query(Product).filter(Product.id == product_id), user
    ).first()
    if product is None:
        raise HTTPException(404, "Product not found")
    vendor = db.query(Vendor).filter(Vendor.id == req.vendor_id).first()
    if vendor is None:
        raise HTTPException(404, "找不到廠商")
    if not can_see_all_domains(user):
        sites = [d.domain for d in db.query(VendorDomain)
                 .filter(VendorDomain.vendor_id == vendor.id).all()]
        if sites and user.domain not in sites:
            raise HTTPException(404, "找不到廠商")
    before = product.vendor
    if product.vendor_id != vendor.id:
        product.vendor_id = vendor.id
        lots = db.query(Lot).filter(Lot.product_id == product.id).count()
        audit.record(db, user, "move_product_vendor", audit.PRODUCT, product.id,
                     summary="%s 廠商：%s → %s（含 %d 個批次）" % (
                         product.product_code, before.code if before else "—", vendor.code, lots),
                     domain=product.domain,
                     detail={"productCode": product.product_code,
                             "from": before.code if before else None, "to": vendor.code,
                             "lots": lots})
    db.commit()
    db.refresh(product)
    return _product_response(product)


@router.put("/products/{product_id}/domain", response_model=ProductResponse)
def update_product_domain(product_id: int, req: ProductDomainUpdate,
                          db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    """Reassign a product's 廠區 — see ProductDomainUpdate for why this exists.

    Scoped like the template equivalent: a site may share its product with
    everyone or keep it, but handing it to a third site is an admin's call.
    """
    product = scope_products_by_domain(
        db.query(Product).filter(Product.id == product_id), user
    ).first()
    if product is None:
        # An unassigned product is invisible to a site user by the same rule,
        # so admins are the ones who can rescue those.
        raise HTTPException(404, "Product not found")

    if not can_see_all_domains(user) and req.domain not in (None, user.domain):
        raise HTTPException(403, "Cannot assign a product to another site")

    # product_code is unique per site, so moving one into a site that already
    # has that code would collide — say so rather than let the database do it.
    clash = (db.query(Product)
             .filter(Product.product_code == product.product_code,
                     Product.domain == req.domain,
                     Product.id != product.id)
             .first())
    if clash is not None:
        raise HTTPException(
            400,
            f"該廠區已有產品 {product.product_code}，無法移入。請先合併或刪除其中一個。",
        )

    product.domain = req.domain
    db.commit()
    db.refresh(product)
    return ProductResponse(
        id=product.id, product_code=product.product_code,
        display_name=product.display_name,
        vendor_id=product.vendor_id,
        vendor_code=product.vendor.code if product.vendor else "",
        vendor_name=product.vendor.name if product.vendor else "",
        domain=product.domain,
    )


@router.post("/{vendor_id}/formats/{fmt_id}/copy", response_model=VendorFormatResponse)
def copy_format(vendor_id: int, fmt_id: int, req: ProductDomainUpdate,
                db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    """Copy a template into another 廠區. Administrators only.

    A site can move its own template between "mine" and "unassigned" from the
    row itself; giving one to a *different* site has no undo, and the wrong
    target leaves a site parsing files with a layout that was never theirs.
    See app/services/site_copy.py for what travels and what does not.
    """
    if not can_see_all_domains(user):
        raise HTTPException(403, "Only an administrator can copy to another site")
    fmt = (db.query(VendorFormat)
           .filter(VendorFormat.id == fmt_id, VendorFormat.vendor_id == vendor_id)
           .first())
    if fmt is None:
        raise HTTPException(404, "Format not found")
    try:
        result = copy_format_to_site(db, fmt_id, req.domain, actor_id=user.id)
    except CopyError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    db.commit()
    return db.query(VendorFormat).filter(VendorFormat.id == result.new_id).first()


def _site_name(domain: str | None) -> str:
    """The readable 廠區 name, for an error someone has to act on."""
    from app.services.ad_auth import AD_DOMAINS
    if not domain:
        return "未分廠"
    return {d["code"]: d["name"] for d in AD_DOMAINS}.get(domain, domain)


def _product_response(p: Product) -> ProductResponse:
    return ProductResponse(
        id=p.id,
        product_code=p.product_code,
        display_name=p.display_name,
        vendor_id=p.vendor_id,
        vendor_code=p.vendor.code if p.vendor else "",
        vendor_name=p.vendor.name if p.vendor else "",
        domain=p.domain,
    )


@router.get("/products", response_model=list[ProductResponse])
def list_products(site: str = "", db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    q = db.query(Product).join(Vendor, Product.vendor_id == Vendor.id)
    q = scope_products_by_domain(q, user)  # site user -> own; admin -> all
    if site and can_see_all_domains(user):  # admin narrowing to one site
        q = q.filter(Product.domain == site)
    products = q.order_by(Product.product_code).all()
    return [
        ProductResponse(
            id=p.id,
            product_code=p.product_code,
            display_name=p.display_name,
            vendor_id=p.vendor_id,
            vendor_code=p.vendor.code if p.vendor else "",
            vendor_name=p.vendor.name if p.vendor else "",
            domain=p.domain,
        )
        for p in products
    ]


@router.get("/{vendor_id}/formats", response_model=list[VendorFormatResponse])
def list_formats(vendor_id: int, site: str = "", db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        raise HTTPException(404, "Vendor not found")
    q = db.query(VendorFormat).filter(VendorFormat.vendor_id == vendor_id)
    q = scope_formats_by_domain(q, user)  # site user -> own + unassigned; admin -> all
    if site and can_see_all_domains(user):  # admin narrowing to one site
        q = formats_for_site(q, site)

    from app.services.template_check import site_has_erp
    erp_sites: dict = {}
    out = []
    for fmt in q.all():
        if fmt.domain not in erp_sites:
            erp_sites[fmt.domain] = site_has_erp(db, fmt.domain)
        version = db.query(VendorFormatRevision).filter(
            VendorFormatRevision.vendor_format_id == fmt.id).count()
        newest = (db.query(VendorFormatSample)
                  .filter(VendorFormatSample.vendor_format_id == fmt.id)
                  .order_by(VendorFormatSample.uploaded_at.desc()).first())
        item = VendorFormatResponse.model_validate(fmt)
        item.version = version
        if newest:
            item.sampleToken = newest.stored_name
            item.sampleName = newest.file_name
        from app.services.template_check import layout_gaps
        from sqlalchemy import inspect as _insp
        item.gaps = layout_gaps({c.key: getattr(fmt, c.key) for c in _insp(VendorFormat).mapper.column_attrs},
                                erp_sites[fmt.domain])
        # Only a remembered result: re-reading every sample made this list
        # take as long as the slowest file (38 s for 漢磊). A template not yet
        # checked comes back "pending"; the page asks /health for it.
        health = cached_check(db, fmt, vendor.code)
        if health is None:
            item.health = "pending"
        else:
            item.health = health["status"]
            item.healthReason = health["reason"]
            item.healthDetail = health["detail"]
        out.append(item)
    return out


@router.get("/{vendor_id}/formats/{fmt_id}/health")
def format_health(vendor_id: int, fmt_id: int, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Whether one template still reads its sample - the slow part of the
    template list, asked for separately so the list itself comes back at once."""
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    q = db.query(VendorFormat).filter(VendorFormat.id == fmt_id, VendorFormat.vendor_id == vendor_id)
    fmt = scope_formats_by_domain(q, user).first()
    if vendor is None or fmt is None:
        raise HTTPException(404, "Format not found")
    h = check_format(db, fmt, vendor.code)
    return {"health": h["status"], "healthReason": h["reason"], "healthDetail": h["detail"]}


@router.post("/{vendor_id}/formats", response_model=VendorFormatResponse)
def create_format(vendor_id: int, req: VendorFormatCreate, site: str = "",
                  db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        raise HTTPException(404, "Vendor not found")
    fmt = VendorFormat(vendor_id=vendor_id, **req.model_dump())
    # An administrator files the template wherever they choose, including
    # nowhere (不分廠區). A site user's template is their own site's: the
    # screen never offers them anything else, and the API now agrees with it.
    chosen = site or None
    if can_see_all_domains(user):
        fmt.domain = chosen
    elif chosen in (None, user.domain):
        fmt.domain = user.domain
    else:
        raise HTTPException(403, "Cannot create a template for another site")
    db.add(fmt)
    db.flush()
    audit.record(db, user, "create_format", audit.FORMAT, fmt.id, domain=fmt.domain,
                 summary="%s 新增格式模板「%s」" % (vendor.code, fmt.format_name or fmt.id),
                 detail={"vendor": vendor.code, "formatName": fmt.format_name})
    db.commit()
    db.refresh(fmt)
    return fmt


@router.put("/{vendor_id}/formats/{fmt_id}", response_model=VendorFormatResponse)
def update_format(vendor_id: int, fmt_id: int, req: VendorFormatUpdate,
                  db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Edit a template. `domain` moves it between 廠區 — see the schema.

    This used to take no user at all, so any site could rewrite another site's
    template. That was survivable while the layout was all that could change;
    it is not once a template can be reassigned.
    """
    fmt = scope_formats_by_domain(
        db.query(VendorFormat).filter(
            VendorFormat.id == fmt_id, VendorFormat.vendor_id == vendor_id
        ),
        user,
    ).first()
    if not fmt:
        # 404 rather than 403: a site has no business learning that another
        # site's template exists.
        raise HTTPException(404, "Format not found")

    fields = req.model_dump(exclude_unset=True)
    share_change = None
    if "shared_domains" in fields:
        share_change = _set_shares(fmt, fields.pop("shared_domains"), user)
    vendor_change = None
    if "vendor_id" in fields:
        vendor_change = _move_format_vendor(db, fmt, fields.pop("vendor_id"), user)
    if "domain" in fields and not can_see_all_domains(user):
        # Only an administrator moves a template between sites or unassigns
        # it. A site user's screen has no 廠區 control, so this only refuses
        # what the screen cannot send.
        if fields["domain"] != user.domain or fmt.domain != user.domain:
            # The second test: a site a template is merely shared with must
            # not move it to itself and take it from the site that owns it.
            raise HTTPException(403, "Cannot assign a template to another site")

    tracked = list(fields.keys())
    before = {f: getattr(fmt, f, None) for f in tracked}
    for field, value in fields.items():
        setattr(fmt, field, value)
    changed = audit.diff(before, {f: getattr(fmt, f, None) for f in tracked}, tracked)
    if share_change:
        changed = {**(changed or {}), "shared_domains": share_change}
    if vendor_change:
        changed = {**(changed or {}), "vendor": vendor_change}
    if changed:
        # 無錫 ran for weeks on a template built from 徐州's layout and nobody
        # could say when it had been changed or by whom. This row is that answer.
        vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
        audit.record(db, user, "update_format", audit.FORMAT, fmt.id, domain=fmt.domain,
                     summary="%s 模板「%s」%s" % (vendor.code if vendor else vendor_id,
                                                 fmt.format_name or fmt.id,
                                                 audit.describe(changed)),
                     detail={"changes": changed})
    db.commit()
    db.refresh(fmt)
    return fmt


_SITE_CODES = {d["code"] for d in AD_DOMAINS}


def _move_format_vendor(db: Session, fmt: VendorFormat, vendor_id: int | None,
                        user: User) -> list | None:
    """Move a template to another vendor. Returns the audit diff.

    Only the owning site (or an administrator) moves it, and only to a vendor
    that site can see: a template shared with a site is read by it, not filed
    by it."""
    if not vendor_id or vendor_id == fmt.vendor_id:
        return None
    if not can_see_all_domains(user) and fmt.domain != user.domain:
        raise HTTPException(403, "只有建立此模板的廠區可以更換廠商")
    target = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if target is None:
        raise HTTPException(404, "找不到廠商")
    if not can_see_all_domains(user):
        sites = [d.domain for d in db.query(VendorDomain)
                 .filter(VendorDomain.vendor_id == target.id).all()]
        if sites and user.domain not in sites:
            raise HTTPException(404, "找不到廠商")
    before = db.query(Vendor).filter(Vendor.id == fmt.vendor_id).first()
    fmt.vendor_id = target.id
    return [before.code if before else None, target.code]


def _set_shares(fmt: VendorFormat, wanted: list[str] | None, user: User) -> list | None:
    """Replace the sites a template is shared with. Returns the audit diff.

    Only the owning site, or an administrator, decides who else may use a
    template; a site it was shared with may edit the layout but not hand it
    on, or take it away from a third site."""
    if not can_see_all_domains(user) and fmt.domain != user.domain:
        raise HTTPException(403, "只有建立此模板的廠區可以設定共用")
    codes = {(c or "").strip().upper() for c in (wanted or [])} - {""}
    unknown = codes - _SITE_CODES
    if unknown:
        raise HTTPException(400, "未知的廠區：%s" % "、".join(sorted(unknown)))
    codes.discard(fmt.domain or "")
    before = fmt.shared_domains
    if set(before) == codes:
        return None
    fmt.shares = [s for s in fmt.shares if s.domain in codes] + [
        VendorFormatDomain(domain=c) for c in sorted(codes - set(before))]
    return ["、".join(before) or None, "、".join(sorted(codes)) or None]


@router.delete("/{vendor_id}/formats/{fmt_id}")
def delete_format(vendor_id: int, fmt_id: int, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Delete a template, its kept samples and its revisions.

    Scoped like update_format — this took no user at all, so one site could
    delete another's template and leave their uploads with nothing to parse
    against, with no record of what had happened.
    """
    fmt = scope_formats_by_domain(
        db.query(VendorFormat).filter(
            VendorFormat.id == fmt_id, VendorFormat.vendor_id == vendor_id
        ),
        user,
    ).first()
    if not fmt:
        raise HTTPException(404, "Format not found")
    if fmt.domain is None and not can_see_all_domains(user):
        # A shared template belongs to every site, so no single site may remove it.
        raise HTTPException(403, "不分廠區的模板只有系統管理者可以刪除")
    if not can_see_all_domains(user) and fmt.domain != user.domain:
        # Shared with this site, not owned by it: removing it would leave the
        # owning site's uploads with nothing to parse against.
        raise HTTPException(403, "此模板由其他廠區共用給你，只有建立的廠區可以刪除")

    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    audit.record(db, user, "delete_format", audit.FORMAT, fmt_id, domain=fmt.domain,
                 summary="%s 刪除格式模板「%s」" % (vendor.code if vendor else vendor_id,
                                                 fmt.format_name or fmt_id),
                 detail={"vendor": vendor.code if vendor else None,
                         "formatName": fmt.format_name})

    # Kept samples and revisions both reference the template, so they have to go
    # first or the foreign keys reject the delete — and revisions before
    # samples, because a revision names the sample it was made from. The other
    # order deleted the samples out from under them and MySQL refused the whole
    # statement, so the template could not be removed at all.
    sample_ids = [s_.id for s_ in db.query(VendorFormatSample.id)
                  .filter(VendorFormatSample.vendor_format_id == fmt_id)]
    db.query(VendorFormatRevision).filter(
        VendorFormatRevision.vendor_format_id == fmt_id).delete(synchronize_session=False)
    if sample_ids:
        # A revision of another template may point at one of these samples —
        # the wizard can be opened on one template with another's file. Those
        # revisions are not ours to delete, so the reference is cleared instead.
        db.query(VendorFormatRevision).filter(
            VendorFormatRevision.sample_id.in_(sample_ids)).update(
                {VendorFormatRevision.sample_id: None}, synchronize_session=False)
    db.query(VendorFormatSample).filter(
        VendorFormatSample.vendor_format_id == fmt_id).delete(synchronize_session=False)

    db.delete(fmt)
    db.commit()
    return {"success": True}


def _score_domain(user: User, site: str = "") -> str | None:
    """Resolve which site scope to score.

    Admins may pick a site via `site` ("" = group-wide/all sites); a regular
    site user is always locked to their own domain regardless of `site`.
    """
    if can_see_all_domains(user):
        return site or None
    return user.domain


def _filter_score_domain(query, domain: str | None):
    if domain is None:
        return query.filter(VendorScore.domain.is_(None))
    return query.filter(VendorScore.domain == domain)


@router.get("/scores")
def list_vendor_scores(period: str = "", site: str = "", db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    """Get vendor scores for a period (YYYY-MM), always freshly computed.

    Scoped to a site: a site user always sees their own; an admin sees the
    group-wide ranking by default, or a specific site via `site`. We recompute
    on every read (a cheap monthly aggregate) rather than serving a cache, so
    scores can never go stale as new lots are reviewed — which previously made
    the group-wide view show fewer vendors than a single site.
    """
    if not period:
        period = datetime.now().strftime("%Y-%m")

    domain = _score_domain(user, site)
    _filter_score_domain(
        db.query(VendorScore).filter(VendorScore.period == period), domain
    ).delete(synchronize_session=False)
    db.commit()
    return _calculate_and_save_scores(period, db, domain)


@router.post("/scores/calculate")
def calculate_vendor_scores(period: str = "", site: str = "", db: Session = Depends(get_db),
                            user: User = Depends(get_current_user)):
    """Recalculate vendor scores for a given period (YYYY-MM), overwriting existing.

    Only the selected site scope is recomputed (admin can target a site via
    `site`, or the group-wide ranking by default), so one site's recalculation
    never wipes another's cached scores.
    """
    if not period:
        period = datetime.now().strftime("%Y-%m")

    domain = _score_domain(user, site)
    # Delete existing scores for this period + site scope
    _filter_score_domain(
        db.query(VendorScore).filter(VendorScore.period == period), domain
    ).delete(synchronize_session=False)
    db.commit()

    return _calculate_and_save_scores(period, db, domain)


def _calculate_and_save_scores(period: str, db: Session, domain: str | None = None) -> list:
    """Core logic: calculate scores per vendor for a period and persist."""
    year, month = period.split("-")
    year_int, month_int = int(year), int(month)

    vendors = db.query(Vendor).all()
    results = []

    for vendor in vendors:
        product_ids = [p.id for p in db.query(Product.id).filter(Product.vendor_id == vendor.id).all()]
        if not product_ids:
            continue

        # Lots in this period (MySQL: YEAR() / MONTH()); scope to the site when
        # a domain is given (None = group-wide / admin, all sites).
        lots_q = db.query(Lot).filter(
            Lot.product_id.in_(product_ids),
            func.year(Lot.upload_time) == year_int,
            func.month(Lot.upload_time) == month_int,
        )
        if domain is not None:
            lots_q = lots_q.filter(Lot.domain == domain)
        lots = lots_q.all()
        if not lots:
            continue

        lot_ids = [lot.id for lot in lots]
        lot_count = len(lots)

        # Average yield from wafers
        wafers = db.query(Wafer).filter(Wafer.lot_id.in_(lot_ids)).all()
        yields = [float(w.bin1_yield) for w in wafers if w.bin1_yield is not None]
        avg_yield = sum(yields) / len(yields) if yields else None

        # Anomaly count (unresolved)
        anomaly_count = (
            db.query(AiAnomaly)
            .filter(AiAnomaly.lot_id.in_(lot_ids), AiAnomaly.is_resolved == False)  # noqa: E712
            .count()
        )

        # Average Cpk from persisted results
        cpk_rows = db.query(CpkResultModel).filter(CpkResultModel.lot_id.in_(lot_ids)).all()
        cpk_vals = [float(c.cpk) for c in cpk_rows if c.cpk is not None]
        cpk_avg = sum(cpk_vals) / len(cpk_vals) if cpk_vals else None

        # Score formula (0-100):
        # yield contributes 50%, cpk 30%, anomaly penalty 20%
        yield_score = (avg_yield * 100 * 0.5) if avg_yield is not None else 0.0
        cpk_score = (min(cpk_avg / 1.33, 1.0) * 100 * 0.3) if cpk_avg is not None else 0.0
        anomaly_ratio = anomaly_count / max(lot_count, 1)
        anomaly_score = max(0.0, 1.0 - anomaly_ratio * 0.5) * 100 * 0.2
        score = round(yield_score + cpk_score + anomaly_score, 2)

        results.append({
            "vendor": vendor,
            "vendorId": vendor.id,
            "vendorName": vendor.name,
            "vendorCode": vendor.code,
            "period": period,
            "avgYield": round(avg_yield, 4) if avg_yield is not None else None,
            "lotCount": lot_count,
            "anomalyCount": anomaly_count,
            "cpkAvg": round(cpk_avg, 3) if cpk_avg is not None else None,
            "score": score,
        })

    # Rank by score descending
    results.sort(key=lambda x: x["score"] or 0, reverse=True)

    now = datetime.now()
    saved = []
    for rank, item in enumerate(results, start=1):
        vs = VendorScore(
            vendor_id=item["vendorId"],
            period=period,
            avg_yield=item["avgYield"],
            lot_count=item["lotCount"],
            anomaly_count=item["anomalyCount"],
            cpk_avg=item["cpkAvg"],
            score=item["score"],
            rank=rank,
            domain=domain,
            calculated_at=now,
        )
        db.add(vs)
        saved.append({
            "vendorId": item["vendorId"],
            "vendorName": item["vendorName"],
            "vendorCode": item["vendorCode"],
            "period": period,
            "avgYield": item["avgYield"],
            "lotCount": item["lotCount"],
            "anomalyCount": item["anomalyCount"],
            "cpkAvg": item["cpkAvg"],
            "score": item["score"],
            "rank": rank,
        })

    db.commit()
    return saved


# ---------------------------------------------------------------------------
# Which 廠區 use a vendor - the vendor is shared, its templates are each site's
# ---------------------------------------------------------------------------

def _vendor_or_404(db: Session, vendor_id: int) -> Vendor:
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if vendor is None:
        raise HTTPException(404, "找不到廠商")
    return vendor


# The short names the page shows everywhere (src/config/sites.ts SITE_LABELS),
# so a message in the sharing dialog names a site the way its checkbox does.
_SHORT_SITE = {"PANJIT": "台灣", "PYNMAX": "璟茂", "WXPJ": "無錫", "PJWS": "深圳",
               "GDPJ": "蘇州", "PJXZ": "徐州", "PJSD": "山東"}


def _site_usage(db: Session, vendor_id: int) -> dict[str, dict]:
    """Per site: linked or not, and how many templates and lots it keeps for
    the vendor - a site holding either cannot be taken off it."""
    linked = {d.domain for d in db.query(VendorDomain).filter(VendorDomain.vendor_id == vendor_id)}
    tpl = dict(db.query(VendorFormat.domain, func.count(VendorFormat.id))
               .filter(VendorFormat.vendor_id == vendor_id).group_by(VendorFormat.domain).all())
    lots = dict(db.query(Lot.domain, func.count(Lot.id)).join(Product, Product.id == Lot.product_id)
                .filter(Product.vendor_id == vendor_id).group_by(Lot.domain).all())
    return {d["code"]: {"site": d["code"], "name": _SHORT_SITE.get(d["code"], d["name"]), "linked": d["code"] in linked,
                        "templates": tpl.get(d["code"], 0), "lots": lots.get(d["code"], 0)}
            for d in AD_DOMAINS}


def _may_manage_vendor(db: Session, user: User, vendor_id: int) -> None:
    """An administrator, or a site the vendor is linked to."""
    if can_see_all_domains(user):
        return
    linked = [d.domain for d in db.query(VendorDomain).filter(VendorDomain.vendor_id == vendor_id)]
    if user.domain not in linked:
        raise HTTPException(403, "這家廠商沒有掛在你的廠區")


@router.get("/{vendor_id}/sites")
def vendor_sites(vendor_id: int, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    """The 廠區 a vendor is shared with, and what each may change.

    Any site using the vendor may share it with another - that only lets the
    other site see the company and build or copy its own template - and may
    take a site off again, so a wrong tick is undone by the site managers
    themselves rather than an administrator. A site that keeps templates or
    lots for the vendor cannot be taken off by anyone.
    """
    vendor = _vendor_or_404(db, vendor_id)
    _may_manage_vendor(db, user, vendor_id)
    return _sites_response(db, vendor, user)


def _sites_response(db: Session, vendor: Vendor, user: User) -> dict:
    admin = can_see_all_domains(user)
    out = []
    for u in _site_usage(db, vendor.id).values():
        in_use = bool(u["templates"] or u["lots"])
        u["removable"] = u["linked"] and not in_use
        u["mine"] = u["site"] == user.domain
        out.append(u)
    return {"vendor": {"id": vendor.id, "code": vendor.code, "name": vendor.name}, "sites": out}


class VendorSitesUpdate(BaseModel):
    sites: list[str]


@router.put("/{vendor_id}/sites")
def set_vendor_sites(vendor_id: int, req: VendorSitesUpdate, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    vendor = _vendor_or_404(db, vendor_id)
    _may_manage_vendor(db, user, vendor_id)
    admin = can_see_all_domains(user)
    usage = _site_usage(db, vendor_id)
    wanted = {s for s in req.sites if s in usage}
    unknown = set(req.sites) - set(usage)
    if unknown:
        raise HTTPException(400, "不認得的廠區：%s" % "、".join(sorted(unknown)))
    now = {s for s, u in usage.items() if u["linked"]}
    added, removed = wanted - now, now - wanted
    for s in sorted(removed):
        u = usage[s]
        if u["templates"] or u["lots"]:
            raise HTTPException(400, "%s 還有這家廠商的 %d 份模板、%d 個批次，不能移出"
                                % (u["name"], u["templates"], u["lots"]))
    if not wanted and (added or removed):
        # No links at all would mean "every site sees it" - the opposite.
        raise HTTPException(400, "至少要留一個廠區")
    for s in sorted(added):
        db.add(VendorDomain(vendor_id=vendor.id, domain=s))
    if removed:
        db.query(VendorDomain).filter(VendorDomain.vendor_id == vendor.id,
                                      VendorDomain.domain.in_(removed)).delete(synchronize_session=False)
    if added or removed:
        audit.record(db, user, "vendor_sites", audit.VENDOR, vendor.id,
                     domain=None if admin else user.domain,
                     summary="廠商 %s（%s）共用廠區：%s" % (
                         vendor.code, vendor.name,
                         "、".join(usage[s]["name"] for s in sorted(wanted)) or "無"),
                     detail={"added": sorted(added), "removed": sorted(removed)})
        db.commit()
    # Not vendor_sites(): a site that just took itself off may no longer ask.
    return _sites_response(db, vendor, user)


@router.get("/{vendor_id}/other-templates")
def other_site_templates(vendor_id: int, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    """This vendor's templates kept by other 廠區 and not shared with mine:
    seen, not edited - copied when wanted. An administrator already sees all."""
    _vendor_or_404(db, vendor_id)
    if can_see_all_domains(user) or not user.domain:
        return []
    _may_manage_vendor(db, user, vendor_id)
    usable = {f.id for f in formats_for_site(db.query(VendorFormat), user.domain)}
    out = []
    for f in (db.query(VendorFormat).filter(VendorFormat.vendor_id == vendor_id)
              .order_by(VendorFormat.domain, VendorFormat.format_name)):
        if f.id in usable or not f.domain:
            continue
        newest = (db.query(VendorFormatSample).filter(VendorFormatSample.vendor_format_id == f.id)
                  .order_by(VendorFormatSample.id.desc()).first())
        out.append({"id": f.id, "format_name": f.format_name, "domain": f.domain,
                    "site_name": _site_name(f.domain),
                    "sample": newest.file_name if newest else None})
    return out


@router.post("/{vendor_id}/formats/{fmt_id}/copy-to-mine", response_model=VendorFormatResponse)
def copy_to_my_site(vendor_id: int, fmt_id: int, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    """Copy another site's template of this vendor into my own 廠區.

    Unlike the administrators' copy, the target is never chosen: always the
    caller's own site, so a wrong pick cannot hand a layout to someone else.
    The original is untouched and stays its owner's to edit.
    """
    if not user.domain:
        raise HTTPException(400, "你的帳號沒有廠區")
    _may_manage_vendor(db, user, vendor_id)
    fmt = (db.query(VendorFormat)
           .filter(VendorFormat.id == fmt_id, VendorFormat.vendor_id == vendor_id).first())
    if fmt is None:
        raise HTTPException(404, "Format not found")
    try:
        result = copy_format_to_site(db, fmt_id, user.domain, actor_id=user.id)
    except CopyError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    copy = db.query(VendorFormat).filter(VendorFormat.id == result.new_id).first()
    from app.routers.format_wizard import _snapshot
    db.add(VendorFormatRevision(vendor_format_id=copy.id, snapshot=_snapshot(copy), action="create",
                                changed_by=user.id,
                                note="複製自 %s 的「%s」" % (_site_name(fmt.domain), fmt.format_name)))
    audit.record(db, user, "copy_template", audit.VENDOR, vendor_id, domain=user.domain,
                 summary="複製 %s 的模板「%s」到 %s" % (_site_name(fmt.domain), fmt.format_name,
                                                   _site_name(user.domain)),
                 detail={"source": fmt.id, "copy": copy.id})
    db.commit()
    db.refresh(copy)
    return copy


@router.get("/{vendor_id}/other-templates/{fmt_id}/preview")
def preview_other_site_template(vendor_id: int, fmt_id: int, db: Session = Depends(get_db),
                                user: User = Depends(get_current_user)):
    """Look inside another 廠區' template before copying it: every setting, the
    top of its newest sample, and what the template reads from that sample.

    View only. No file token is handed out - the sample cannot be downloaded
    from here - and nothing can be saved, edited or deleted.
    """
    import os
    from app.config import settings
    from app.routers.format_wizard import _preview
    from app.services.parser.dynamic_parser import DynamicParser
    from app.services.parser.grid import open_grid
    vendor = _vendor_or_404(db, vendor_id)
    _may_manage_vendor(db, user, vendor_id)
    fmt = (db.query(VendorFormat)
           .filter(VendorFormat.id == fmt_id, VendorFormat.vendor_id == vendor_id).first())
    if fmt is None:
        raise HTTPException(404, "找不到模板")
    out = {"format": VendorFormatResponse.model_validate(fmt).model_dump(),
           "site_name": _site_name(fmt.domain), "sample": None, "grid": None, "reads": None}
    newest = (db.query(VendorFormatSample).filter(VendorFormatSample.vendor_format_id == fmt.id)
              .order_by(VendorFormatSample.id.desc()).first())
    path = os.path.join(settings.UPLOAD_DIR, newest.stored_name) if newest else None
    if newest and os.path.exists(path):
        out["sample"] = newest.file_name
        try:
            out["grid"] = _preview(open_grid(path, sheet_selector=fmt.sheet_selector or None)).model_dump()
            pv = DynamicParser.from_vendor_format(vendor.code, fmt).preview(path)
            out["reads"] = {
                "wafers": pv.get("wafersDetected"), "waferIds": (pv.get("waferIds") or [])[:30],
                "rows": pv.get("dataRows"), "lot": pv.get("lotId"), "product": pv.get("productId"),
                "params": [n for n in pv.get("paramNames") or [] if n not in (None, "", "None")],
            }
        except Exception as e:  # noqa: BLE001 - show the settings even if the sample fails
            out["error"] = str(e)[:200]
    return out
