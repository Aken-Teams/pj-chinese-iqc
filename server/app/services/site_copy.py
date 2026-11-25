"""Copy a format template or a product's rules from one 廠區 to another.

An administrator's tool, deliberately not exposed on the web. A site can move
its own template or product between "mine" and "unassigned" from the settings
page; handing one to a *different* site is a decision with no undo — pick the
wrong target and a site is suddenly judging material against limits that were
never theirs — so it stays with whoever runs the server.

Copy rather than share. 東部高科 supply both 徐州 and 無錫 off one template, and
pointing both sites at a single row ties them together: the next person to tune
the layout for one silently changes how the other's files parse. Two rows let
each site own and diverge from theirs.

What travels, and what does not:

    template   every layout field, plus the kept sample so the copy can be
               verified and reopened in the wizard. Revisions do not — the
               copy's history starts at the copy.
    product    the product row and its review rules. Lots, wafers and CP specs
               do not: those are the other site's measurements, not their
               configuration.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from app.models.product import Product, ProductPackageCode
from app.models.review import ReviewRule
from app.models.vendor import Vendor, VendorFormat, VendorFormatSample


class CopyError(Exception):
    """The copy cannot proceed, with a reason meant for a person."""


# Identity and bookkeeping, as opposed to the template's actual configuration.
_FORMAT_NOT_COPIED = {"id", "vendor_id", "domain", "created_at", "updated_at"}


@dataclass
class FormatCopy:
    source_id: int
    new_id: int
    vendor_code: str
    format_name: Optional[str]
    from_domain: Optional[str]
    to_domain: Optional[str]
    sample_copied: bool


@dataclass
class ProductCopy:
    source_id: int
    new_id: int
    product_code: str
    from_domain: Optional[str]
    to_domain: Optional[str]
    rules_copied: int


def copy_format_to_site(db: Session, fmt_id: int, to_domain: Optional[str],
                        actor_id: Optional[int] = None) -> FormatCopy:
    source = db.query(VendorFormat).filter(VendorFormat.id == fmt_id).first()
    if source is None:
        raise CopyError(f"找不到模板 id={fmt_id}")
    if source.domain == to_domain:
        raise CopyError("該模板已經屬於這個廠區，不需要複製")

    vendor = db.query(Vendor).filter(Vendor.id == source.vendor_id).first()
    columns = [c.key for c in sa_inspect(VendorFormat).mapper.column_attrs]
    copy = VendorFormat(
        vendor_id=source.vendor_id,
        domain=to_domain,
        **{k: getattr(source, k) for k in columns if k not in _FORMAT_NOT_COPIED},
    )
    db.add(copy)
    db.flush()

    newest = (db.query(VendorFormatSample)
              .filter(VendorFormatSample.vendor_format_id == source.id)
              .order_by(VendorFormatSample.uploaded_at.desc()).first())
    if newest is not None:
        # The same file on disk referenced again, not a second copy of it.
        db.add(VendorFormatSample(
            vendor_format_id=copy.id, file_name=newest.file_name,
            stored_name=newest.stored_name, sheet_selector=newest.sheet_selector,
            uploaded_by=actor_id,
        ))

    return FormatCopy(
        source_id=source.id, new_id=copy.id,
        vendor_code=vendor.code if vendor else "",
        format_name=source.format_name,
        from_domain=source.domain, to_domain=to_domain,
        sample_copied=newest is not None,
    )


def copy_product_to_site(db: Session, product_id: int, to_domain: Optional[str],
                         actor_id: Optional[int] = None) -> ProductCopy:
    source = db.query(Product).filter(Product.id == product_id).first()
    if source is None:
        raise CopyError(f"找不到產品 id={product_id}")
    if source.domain == to_domain:
        raise CopyError("該產品已經屬於這個廠區，不需要複製")

    clash = (db.query(Product)
             .filter(Product.product_code == source.product_code,
                     Product.domain == to_domain)
             .first())
    if clash is not None:
        raise CopyError(
            f"該廠區已有產品 {source.product_code}（id={clash.id}），不複製。"
            "請先確認是否重複。"
        )

    copy = Product(product_code=source.product_code, vendor_id=source.vendor_id,
                   external_code=source.external_code,
                   package_code=source.package_code,
                   description=source.description, domain=to_domain)
    db.add(copy)
    db.flush()
    # The names it goes by travel with it: the receiving site's sheets name
    # the chip by package code too, and without these could not find it.
    for pc in source.package_codes:
        db.add(ProductPackageCode(product_id=copy.id, package_code=pc.package_code))

    rules = db.query(ReviewRule).filter(ReviewRule.product_id == source.id).all()
    for r in rules:
        db.add(ReviewRule(
            product_id=copy.id, param_name=r.param_name,
            q1_lower=r.q1_lower, q1_upper=r.q1_upper,
            q2_lower=r.q2_lower, q2_upper=r.q2_upper,
            q3_lower=r.q3_lower, q3_upper=r.q3_upper,
            created_by=actor_id,
        ))

    return ProductCopy(
        source_id=source.id, new_id=copy.id,
        product_code=source.product_code,
        from_domain=source.domain, to_domain=to_domain,
        rules_copied=len(rules),
    )
