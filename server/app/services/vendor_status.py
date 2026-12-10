"""Vendors switched off per 廠區 (2026-12-10).

A vendor is switched off rather than deleted: its templates, specs and the
lots already uploaded all stay, only new uploads from that site are refused,
and switching it back on restores it. Delete is kept for a vendor with nothing
behind it (a code typed by mistake) - see what_blocks_delete.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.vendor import VendorSiteDisabled


def disabled_vendor_ids(db: Session, site: str | None) -> set[int]:
    """Vendors switched off at this site. No site (an admin previewing) - none."""
    if not site:
        return set()
    return {vid for (vid,) in db.query(VendorSiteDisabled.vendor_id)
            .filter(VendorSiteDisabled.domain == site)}


def disabled_sites(db: Session) -> dict[int, list[str]]:
    """vendor_id -> the sites that switched it off."""
    out: dict[int, list[str]] = {}
    for vid, dom in db.query(VendorSiteDisabled.vendor_id, VendorSiteDisabled.domain):
        out.setdefault(vid, []).append(dom)
    return {k: sorted(v) for k, v in out.items()}


def is_disabled(db: Session, vendor_id: int, site: str | None) -> bool:
    return bool(site) and db.query(VendorSiteDisabled).filter(
        VendorSiteDisabled.vendor_id == vendor_id,
        VendorSiteDisabled.domain == site).first() is not None


def what_blocks_delete(db: Session, vendor_id: int) -> dict:
    """What a delete would take with it: lots, specs. Either one refuses it.

    Specs were deleted along with the vendor - for 璟茂 that was 2,787 rules
    imported from VBA, gone on one click because no CP had been uploaded yet.
    """
    from app.models.lot import Lot
    from app.models.product import Product
    from app.models.review import ReviewRule
    from app.models.spec import PackagingSpec
    product_ids = [p for (p,) in db.query(Product.id).filter(Product.vendor_id == vendor_id)]
    if not product_ids:
        return {"lots": 0, "rules": 0, "specs": 0, "products": 0}
    return {
        "lots": db.query(Lot).filter(Lot.product_id.in_(product_ids)).count(),
        "rules": db.query(ReviewRule).filter(ReviewRule.product_id.in_(product_ids)).count(),
        "specs": db.query(PackagingSpec).filter(PackagingSpec.product_id.in_(product_ids)).count(),
        "products": len(product_ids),
    }
