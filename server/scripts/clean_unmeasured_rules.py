# -*- coding: utf-8 -*-
"""Remove rules whose parameter no CP file reports and whose real twin exists.

How they got there: a spec sheet usually arrives before the first delivery, so
the first import has no parameter names to correct itself against and stores
whatever the sheet called the column. When the data finally arrives under the
real name, a later import matches it properly and creates the rule — beside the
first one, which stays, unmeasured, looking exactly like a working limit.

Only the duplicates. A rule with no correctly-named twin holds the only copy of
its limits and must be renamed, not deleted; those are listed and left alone.

Nothing is guessed: a twin counts only when the CP files actually report its
name and it matches this one at 0.95 or better.

    python scripts/clean_unmeasured_rules.py PJXZ            # what it would do
    python scripts/clean_unmeasured_rules.py PJXZ --apply
    python scripts/clean_unmeasured_rules.py PJXZ --apply --only 123 --only 124
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.services import audit  # noqa: E402
from app.services.rules_import_parser import fuzzy_match_param  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")

# (label, lower index, upper index) into the SELECT above. Not a half-open
# range: `show` reads both positions directly, and treating them as one
# printed q1_lower next to q2_lower as if they were a pair.
LEVELS = (("CP", 3, 4), ("TMTT", 5, 6), ("特規", 7, 8))


def show(row, a, b):
    lo, hi = row[a], row[b]
    if lo is None and hi is None:
        return "—"
    return "[%s, %s]" % ("—" if lo is None else ("%g" % float(lo)),
                         "—" if hi is None else ("%g" % float(hi)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("site")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only", action="append", type=int, default=[],
                    metavar="RULE_ID", help="只處理這幾筆，可重複")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        reported = defaultdict(set)
        for pid, name in db.execute(text("""
            SELECT DISTINCT l.product_id, ev.param_name
            FROM electrical_values ev
            JOIN die_data dd ON ev.die_id = dd.id
            JOIN wafers w ON dd.wafer_id = w.id
            JOIN lots l ON w.lot_id = l.id""")):
            reported[pid].add(name)

        rows = db.execute(text("""
            SELECT r.id, p.product_code, r.param_name,
                   r.q1_lower, r.q1_upper, r.q2_lower, r.q2_upper,
                   r.q3_lower, r.q3_upper, r.product_id, p.id
            FROM review_rules r JOIN products p ON p.id = r.product_id
            WHERE p.domain = :d ORDER BY p.product_code, r.param_name"""),
            {"d": args.site}).all()
        by_product = defaultdict(dict)
        for r in rows:
            by_product[r[9]][r[2]] = r

        doomed, orphans = [], []
        for r in rows:
            pid, name = r[9], r[2]
            names = reported.get(pid)
            if not names or name in names:
                continue
            hit, score = fuzzy_match_param(name, sorted(names))
            if hit and score >= 0.95 and hit in by_product[pid]:
                doomed.append((r, by_product[pid][hit]))
            else:
                orphans.append((r, hit if score >= 0.95 else None))

        if args.only:
            doomed = [d for d in doomed if d[0][0] in args.only]

        print("廠區 %s：%d 條規則\n" % (args.site, len(rows)))
        print("【會刪除】正確名稱的規則已經存在，這些從來沒檢查過任何資料")
        print("─" * 94)
        lossy = 0
        for bad, good in doomed:
            print("  id=%-5s %-10s %s" % (bad[0], bad[1], bad[2]))
            for label, a, b in LEVELS:
                old, new = show(bad, a, b), show(good, a, b)
                mark = "" if old == new else "   ← 不同"
                print("          %-5s 刪除的 %-16s 留下的 %-16s%s" % (label, old, new, mark))
            if any(bad[i] != good[i] for i in range(3, 9)):
                lossy += 1
                print("          ⚠ 兩者限值不同；刪除等於採用「留下的」那一組")
            print("          留下 %s" % good[2])
            print()
        print("共 %d 筆，其中 %d 筆限值與留下的不同。" % (len(doomed), lossy))

        if orphans:
            print("\n【不會動】限值只有這一份，要改名不是刪除：")
            for bad, hint in orphans:
                print("  id=%-5s %-10s %-22s %s"
                      % (bad[0], bad[1], bad[2],
                         ("建議改名為 " + hint) if hint else "找不到對應的 CP 測項"))

        if not args.apply:
            print("\n這是預覽，未刪除任何東西。確認後加上 --apply。")
            return 0

        for bad, good in doomed:
            audit.record(
                db, None, "delete_rule", audit.RULE, bad[0], domain=args.site,
                summary="%s / %s 刪除未量測的重複規則（保留 %s）"
                        % (bad[1], bad[2], good[2]),
                detail={"deleted": {"param": bad[2],
                                    "limits": [None if v is None else float(v)
                                               for v in bad[3:9]]},
                        "kept": {"param": good[2],
                                 "limits": [None if v is None else float(v)
                                            for v in good[3:9]]}},
            )
            db.execute(text("DELETE FROM review_rules WHERE id = :i"), {"i": bad[0]})
        db.commit()
        print("\n已刪除 %d 筆。限值都記在稽核紀錄裡，查得回來。" % len(doomed))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
