# -*- coding: utf-8 -*-
"""Copy a format template or a product's rules into another 廠區.

An administrator's tool. The settings page lets a site move its own template or
product between "mine" and "unassigned"; giving one to a *different* site has
no undo — the wrong target means a site judging material against limits that
were never theirs — so it is done here, by whoever runs the server.

    # look around first
    python scripts/copy_to_site.py list formats --vendor DBH
    python scripts/copy_to_site.py list products --code PJ0074N600F1R3

    # then copy (nothing is written without --apply)
    python scripts/copy_to_site.py format 12 --to WXPJ
    python scripts/copy_to_site.py format 12 --to WXPJ --apply
    python scripts/copy_to_site.py product 34 --to WXPJ --apply

The source is never modified. A copy is made so the two sites can diverge
without one surprising the other.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import SessionLocal  # noqa: E402
from app.models.product import Product  # noqa: E402
from app.models.review import ReviewRule  # noqa: E402
from app.models.vendor import Vendor, VendorFormat  # noqa: E402
from app.services.ad_auth import AD_DOMAINS  # noqa: E402
from app.services.site_copy import (  # noqa: E402
    CopyError, copy_format_to_site, copy_product_to_site,
)

sys.stdout.reconfigure(encoding="utf-8")

SITES = {d["code"]: d["name"] for d in AD_DOMAINS}


def _site(code):
    if code is None:
        return "不分廠區"
    return "%s（%s）" % (SITES.get(code, code), code)


def _list_formats(db, vendor_code):
    q = db.query(VendorFormat, Vendor).join(Vendor, VendorFormat.vendor_id == Vendor.id)
    if vendor_code:
        q = q.filter(Vendor.code == vendor_code.upper())
    rows = q.order_by(Vendor.code, VendorFormat.id).all()
    print("%-6s %-8s %-38s %s" % ("id", "廠商", "模板名稱", "廠區"))
    for fmt, vendor in rows:
        print("%-6s %-8s %-38s %s" % (
            fmt.id, vendor.code, (fmt.format_name or "—")[:36], _site(fmt.domain)))
    print("\n共 %d 筆" % len(rows))


def _list_products(db, code):
    q = db.query(Product)
    if code:
        q = q.filter(Product.product_code.like("%%%s%%" % code))
    rows = q.order_by(Product.product_code).all()
    print("%-6s %-22s %-10s %-8s %s" % ("id", "產品代碼", "廠區", "規則數", "對外型號"))
    for p in rows:
        n = db.query(ReviewRule).filter(ReviewRule.product_id == p.id).count()
        print("%-6s %-22s %-10s %-8s %s" % (
            p.id, p.product_code, _site(p.domain), n, p.external_code or "—"))
    print("\n共 %d 筆" % len(rows))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    ls = sub.add_parser("list", help="列出模板或產品")
    ls.add_argument("what", choices=["formats", "products"])
    ls.add_argument("--vendor", default="", help="只看某廠商（模板）")
    ls.add_argument("--code", default="", help="產品代碼關鍵字（產品）")

    for name, helptext in (("format", "複製模板"), ("product", "複製產品與其規則")):
        c = sub.add_parser(name, help=helptext)
        c.add_argument("id", type=int)
        c.add_argument("--to", required=True,
                       help="目標廠區代碼，或 none 代表不分廠區")
        c.add_argument("--apply", action="store_true", help="實際寫入")

    args = ap.parse_args()
    db = SessionLocal()
    try:
        if args.cmd == "list":
            if args.what == "formats":
                _list_formats(db, args.vendor)
            else:
                _list_products(db, args.code)
            return 0

        target = None if args.to.lower() in ("none", "null", "") else args.to.upper()
        if target is not None and target not in SITES:
            print("未知的廠區代碼 %s。可用：%s" % (target, "、".join(SITES)))
            return 2

        try:
            if args.cmd == "format":
                r = copy_format_to_site(db, args.id, target)
                print("模板「%s」（%s）" % (r.format_name or "—", r.vendor_code))
                print("  %s  →  %s" % (_site(r.from_domain), _site(r.to_domain)))
                print("  樣本檔：%s" % ("一併複製" if r.sample_copied else "原模板沒有留樣本"))
            else:
                r = copy_product_to_site(db, args.id, target)
                print("產品 %s" % r.product_code)
                print("  %s  →  %s" % (_site(r.from_domain), _site(r.to_domain)))
                print("  一併複製 %d 條審核規則" % r.rules_copied)
        except CopyError as e:
            db.rollback()
            print("不執行：%s" % e)
            return 1

        if args.apply:
            db.commit()
            print("\n已寫入，新 id = %d。原本那筆未更動。" % r.new_id)
        else:
            db.rollback()
            print("\n這是預覽，未寫入。確認無誤後加上 --apply 再跑一次。")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
