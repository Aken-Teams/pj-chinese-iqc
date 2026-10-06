# -*- coding: utf-8 -*-
"""Give the rows that lost their 廠區 one back.

Products and lots written before sites existed — or by an account with none of
its own — carry NULL, which is not "shared": every scope_*_by_domain helper
matches on equality, so those rows are invisible to every site user. The bugs
that produced them are fixed; this is the data left behind.

Nothing is guessed silently. Each orphan gets one of three verdicts:

  MERGE    the same product code already exists in exactly one real site, so
           this is a duplicate — its lots move across and the duplicate goes
  ASSIGN   every other product of this vendor lives in one site, so that is
           where this belongs
  ASK      the vendor spans sites, or has no other products; stated and left
           alone unless you name a site with --assign

    python scripts/fix_orphan_sites.py                      # what it would do
    python scripts/fix_orphan_sites.py --apply              # do it
    python scripts/fix_orphan_sites.py --assign 54=WXPJ --assign 87=PJXZ --apply
    python scripts/fix_orphan_sites.py --delete 86 --apply  # drop a junk product

Lots follow their product. A lot whose product is already in a real site but
which is itself NULL is simply given its product's site.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.services.ad_auth import AD_DOMAINS  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")

SITES = {d["code"]: d["name"] for d in AD_DOMAINS}


def site(code):
    return SITES.get(code, code) if code else "（未分廠區）"


def plan(db, assign: dict[int, str], delete: set[int]):
    """Work out a verdict per orphan product, with the evidence behind it."""
    # Where each vendor's other products live.
    spread: dict[int, dict[str, int]] = defaultdict(dict)
    for vid, dom, n in db.execute(text("""
        SELECT vendor_id, domain, COUNT(*) FROM products
        WHERE domain IS NOT NULL GROUP BY vendor_id, domain""")):
        spread[vid][dom] = n

    orphans = db.execute(text("""
        SELECT p.id, p.vendor_id, COALESCE(v.code,'?'), p.product_code,
               (SELECT COUNT(*) FROM lots WHERE product_id=p.id),
               (SELECT COUNT(*) FROM review_rules WHERE product_id=p.id),
               (SELECT COUNT(*) FROM packaging_specs WHERE product_id=p.id)
        FROM products p LEFT JOIN vendors v ON v.id=p.vendor_id
        WHERE p.domain IS NULL ORDER BY v.code, p.product_code""")).all()

    out = []
    for pid, vid, vcode, code, lots, rules, specs in orphans:
        if pid in delete:
            out.append(("DELETE", pid, vcode, code, None, lots, rules, specs,
                        "指定刪除"))
            continue
        if pid in assign:
            out.append(("ASSIGN", pid, vcode, code, assign[pid], lots, rules, specs,
                        "指定廠區"))
            continue

        twins = db.execute(text("""
            SELECT id, domain FROM products
            WHERE product_code=:c AND vendor_id=:v AND domain IS NOT NULL
        """), {"c": code, "v": vid}).all()
        if len(twins) == 1:
            keep_id, keep_dom = twins[0]
            why = "同代碼已在 %s（id=%s）" % (site(keep_dom), keep_id)
            # Say up front which limits would move and which are already there,
            # so "merge" is not a word that hides a decision about data.
            for tbl, label in (("review_rules", "規則"), ("packaging_specs", "測規")):
                mine = {r[0] for r in db.execute(
                    text(f"SELECT param_name FROM {tbl} WHERE product_id=:p"), {"p": pid})}
                theirs = {r[0] for r in db.execute(
                    text(f"SELECT param_name FROM {tbl} WHERE product_id=:k"), {"k": keep_id})}
                if mine & theirs:
                    why += "；%s 重複 %d 筆將丟棄" % (label, len(mine & theirs))
                if mine - theirs:
                    why += "；%s 新增 %d 筆將搬移" % (label, len(mine - theirs))
            out.append(("MERGE", pid, vcode, code, keep_dom, lots, rules, specs, why))
            continue

        where = spread.get(vid, {})
        if len(where) == 1:
            only = next(iter(where))
            out.append(("ASSIGN", pid, vcode, code, only, lots, rules, specs,
                        "此廠商其他 %d 個產品全在 %s" % (where[only], site(only))))
            continue

        why = ("此廠商產品跨 %s" % "、".join(site(d) for d in where)) if where \
            else "此廠商沒有其他產品"
        out.append(("ASK", pid, vcode, code, None, lots, rules, specs, why))
    return out, {p[0]: p for p in orphans}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--assign", action="append", default=[],
                    metavar="ID=SITE", help="決定一筆 ASK 的廠區，可重複")
    ap.add_argument("--delete", action="append", type=int, default=[],
                    metavar="ID", help="刪除一筆產品（連同其批次），可重複")
    args = ap.parse_args()

    assign = {}
    for a in args.assign:
        pid, _, code = a.partition("=")
        code = code.upper()
        if code not in SITES:
            print("未知的廠區代碼 %s。可用：%s" % (code, "、".join(SITES)))
            return 2
        assign[int(pid)] = code

    db = SessionLocal()
    try:
        rows, _ = plan(db, assign, set(args.delete))
        print("%-7s %-5s %-6s %-18s %-10s %s" % ("處置", "id", "廠商", "產品代碼", "→ 廠區", "依據"))
        print("─" * 100)
        counts = defaultdict(int)
        for verdict, pid, vcode, code, target, lots, rules, specs, why in rows:
            counts[verdict] += 1
            carries = "批次%d" % lots + (" 規則%d" % rules if rules else "") \
                + (" 測規%d" % specs if specs else "")
            print("%-7s %-5s %-6s %-18s %-10s %s  (%s)"
                  % (verdict, pid, vcode, code, site(target) if target else "—", why, carries))
        print("\n" + "  ".join("%s %d" % (k, v) for k, v in counts.items()))

        stray = db.execute(text("""
            SELECT COUNT(*) FROM lots l JOIN products p ON p.id=l.product_id
            WHERE l.domain IS NULL AND p.domain IS NOT NULL""")).scalar()
        if stray:
            print("另有 %d 批批次的產品已有廠區、批次本身卻沒有，會一併補上。" % stray)

        if counts.get("ASK"):
            print("\nASK 的那幾筆不會動。決定後用 --assign ID=廠區 指定，例如：")
            for verdict, pid, _vc, code, *_ in rows:
                if verdict == "ASK":
                    print("    --assign %d=WXPJ   # %s" % (pid, code))

        if not args.apply:
            print("\n這是預覽，未寫入任何東西。確認後加上 --apply。")
            return 0

        moved = deleted = assigned = 0
        for verdict, pid, _vc, code, target, *_ in rows:
            if verdict == "MERGE":
                keep = db.execute(text("""
                    SELECT id FROM products
                    WHERE product_code=:c AND domain=:d
                      AND vendor_id=(SELECT vendor_id FROM products WHERE id=:p)
                """), {"c": code, "d": target, "p": pid}).scalar()
                db.execute(text("UPDATE lots SET product_id=:k, domain=:d WHERE product_id=:p"),
                           {"k": keep, "d": target, "p": pid})
                # Limits are matched by name, one table at a time. A name the
                # keeper already has is left behind rather than moved — moving
                # it would put two rows for one parameter under one product,
                # and nothing downstream says which of them applies. An earlier
                # draft deleted the orphan's rules outright, which would have
                # thrown away limits the keeper did not have.
                for tbl in ("review_rules", "packaging_specs"):
                    held = {r[0] for r in db.execute(
                        text(f"SELECT param_name FROM {tbl} WHERE product_id=:k"), {"k": keep})}
                    for (rid, pname) in db.execute(
                            text(f"SELECT id, param_name FROM {tbl} WHERE product_id=:p"),
                            {"p": pid}).all():
                        if pname in held:
                            db.execute(text(f"DELETE FROM {tbl} WHERE id=:i"), {"i": rid})
                        else:
                            db.execute(text(f"UPDATE {tbl} SET product_id=:k WHERE id=:i"),
                                       {"k": keep, "i": rid})
                db.execute(text("DELETE FROM products WHERE id=:p"), {"p": pid})
                moved += 1
            elif verdict == "ASSIGN":
                db.execute(text("UPDATE products SET domain=:d WHERE id=:p"),
                           {"d": target, "p": pid})
                db.execute(text("UPDATE lots SET domain=:d WHERE product_id=:p"),
                           {"d": target, "p": pid})
                assigned += 1
            elif verdict == "DELETE":
                db.execute(text("DELETE FROM die_data WHERE wafer_id IN "
                                "(SELECT id FROM wafers WHERE lot_id IN "
                                "(SELECT id FROM lots WHERE product_id=:p))"), {"p": pid})
                db.execute(text("DELETE FROM wafers WHERE lot_id IN "
                                "(SELECT id FROM lots WHERE product_id=:p)"), {"p": pid})
                db.execute(text("DELETE FROM cp_specs WHERE lot_id IN "
                                "(SELECT id FROM lots WHERE product_id=:p)"), {"p": pid})
                db.execute(text("DELETE FROM lots WHERE product_id=:p"), {"p": pid})
                db.execute(text("DELETE FROM review_rules WHERE product_id=:p"), {"p": pid})
                db.execute(text("DELETE FROM packaging_specs WHERE product_id=:p"), {"p": pid})
                db.execute(text("DELETE FROM products WHERE id=:p"), {"p": pid})
                deleted += 1

        # A lot can be NULL while its product is not — give it its product's site.
        db.execute(text("""
            UPDATE lots l JOIN products p ON p.id = l.product_id
            SET l.domain = p.domain
            WHERE l.domain IS NULL AND p.domain IS NOT NULL"""))
        db.commit()
        print("\n已寫入：合併 %d、指派 %d、刪除 %d。" % (moved, assigned, deleted))
        print("請重跑 scripts/audit_sites.py 確認。")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
