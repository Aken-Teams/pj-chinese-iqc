# -*- coding: utf-8 -*-
"""Fold a rule that answers nothing into the one that does.

徐州 keep one measurement under two names: the control standard writes the test
name the CP files report (VTH1_250uA&Bin6), the handling note writes the
datasheet heading (VTH  @250uA). Import matched on the stored name only, so the
later document filed a second rule instead of correcting the first — the
test-named one kept answering, the heading-named one sat inert with the newer
limits on it. Importing the handling note five times changed no limit at all.

The import path is fixed (param_resolve.same_measurement). This is the rows
already on file. For each pair it copies the limits from the inert rule onto
the one the CP files match, then deletes the inert one — so 徐州's intent, that
the handling note is authoritative, is what ends up being judged against.

    python scripts/merge_duplicate_rules.py            # list, change nothing
    python scripts/merge_duplicate_rules.py --apply    # do it

Pairs are only acted on where the two names carry the same family and bias and
there is exactly one candidate. RDSON @2.5V and RDSON @4.5V are different tests
and are left alone.
"""
import argparse
import collections
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))
sys.stdout.reconfigure(encoding='utf-8')

from sqlalchemy import text                                   # noqa: E402

from app.database import SessionLocal                         # noqa: E402
from app.services.param_resolve import family_and_bias        # noqa: E402

LIMITS = ('q1_lower', 'q1_upper', 'q2_lower', 'q2_upper', 'q3_lower', 'q3_upper')


def band(r, i):
    lo, hi = r[i], r[i + 1]
    return '%s~%s' % ('—' if lo is None else lo, '—' if hi is None else hi)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--domain', default='PJXZ')
    args = ap.parse_args()

    db = SessionLocal()
    rows = list(db.execute(text("""
        SELECT rr.id, p.product_code, rr.param_name,
               rr.q1_lower, rr.q1_upper, rr.q2_lower, rr.q2_upper,
               rr.q3_lower, rr.q3_upper
        FROM review_rules rr JOIN products p ON p.id = rr.product_id
        WHERE p.domain = :d ORDER BY p.product_code, rr.id
    """), {'d': args.domain}))

    # Names the CP files report, so the rule that answers is the one kept.
    reported = {}
    for code, joined in db.execute(text("""
        SELECT p.product_code,
               GROUP_CONCAT(DISTINCT ev.param_name SEPARATOR '|')
        FROM electrical_values ev
        JOIN die_data d ON ev.die_id = d.id
        JOIN wafers w ON d.wafer_id = w.id
        JOIN lots l ON w.lot_id = l.id
        JOIN products p ON p.id = l.product_id
        WHERE p.domain = :d GROUP BY 1
    """), {'d': args.domain}):
        reported[code] = set((joined or '').split('|'))

    by_product = collections.defaultdict(list)
    for r in rows:
        by_product[r[1]].append(r)

    plan = []
    for code, rs in sorted(by_product.items()):
        seen = {}
        for r in rs:
            fb = family_and_bias(r[2])
            if fb is None:
                continue
            if fb not in seen:
                seen[fb] = r
                continue
            keep, drop = seen[fb], r
            # The name the CP files report is the one worth keeping; where
            # neither is reported, the earlier row stands.
            names = reported.get(code, set())
            if drop[2] in names and keep[2] not in names:
                keep, drop = drop, keep
            plan.append((code, fb, keep, drop))

    if not plan:
        print('沒有重複的規則。')
        return

    print('%-10s %-16s %-22s %-22s' % ('產品', '測項', '保留（CP 檔案報的名字）', '併入後刪除'))
    print('-' * 96)
    for code, fb, keep, drop in plan:
        print('%-10s %-16s %-22s %-22s' % (code, '%s %s' % fb, keep[2], drop[2]))
        print('%-10s %-16s CP %-14s TMTT %-14s 特規 %s'
              % ('', '原值', band(keep, 3), band(keep, 5), band(keep, 7)))
        print('%-10s %-16s CP %-14s TMTT %-14s 特規 %s'
              % ('', '改為', band(drop, 3), band(drop, 5), band(drop, 7)))
    print('-' * 96)
    print('共 %d 組：更新 %d 條、刪除 %d 條。' % (len(plan), len(plan), len(plan)))

    if not args.apply:
        print('\n這是試算，沒有更動任何資料。確認後加 --apply 執行。')
        return

    for _code, _fb, keep, drop in plan:
        db.execute(text("""
            UPDATE review_rules SET
              q1_lower = :a, q1_upper = :b, q2_lower = :c,
              q2_upper = :d, q3_lower = :e, q3_upper = :f
            WHERE id = :id
        """), dict(zip('abcdef', drop[3:9]), id=keep[0]))
        db.execute(text('DELETE FROM review_rules WHERE id = :id'), {'id': drop[0]})
    db.commit()
    print('\n已完成。')


if __name__ == '__main__':
    main()
