# -*- coding: utf-8 -*-
"""Find everything whose 廠區 is missing or inconsistent, in one pass.

The site column was added after both plants had been working under shared
admin accounts, so rows predating it — and rows written by an account with no
site of its own — carry NULL. That is not "shared": every scope_*_by_domain
helper matches on equality, so a NULL product, lot or revision is invisible to
every site user and only an administrator can see it at all.

Read-only. Nothing here changes anything; it exists so the damage can be seen
whole rather than one surprised user at a time.

    python scripts/audit_sites.py
    python scripts/audit_sites.py --verbose     # list every row, not a summary
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import text  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.services.ad_auth import AD_DOMAINS  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")

SITES = {d["code"]: d["name"] for d in AD_DOMAINS}


def site(code):
    if not code:
        return "（未分廠區）"
    return SITES.get(code, code)


def rule(title):
    print("\n" + title)
    print("─" * 76)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verbose", action="store_true", help="list every row")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        rule("廠區欄位的整體狀況")
        for tbl, label in (("products", "產品"), ("lots", "批次"),
                           ("rule_revisions", "匯入履歷"), ("vendor_formats", "格式模板"),
                           ("review_thresholds", "判定門檻")):
            n = db.execute(text(f"SELECT COUNT(*) FROM {tbl} WHERE domain IS NULL")).scalar()
            total = db.execute(text(f"SELECT COUNT(*) FROM {tbl}")).scalar()
            note = ""
            if tbl == "vendor_formats":
                note = "   ← 模板的 NULL 代表「不分廠區」，是合法設定"
            elif tbl == "review_thresholds":
                note = "   ← 門檻的 NULL 代表「全部（預設）」，是合法設定"
            elif n:
                note = "   ← 這些對每個廠區使用者都是隱形的"
            print("  %-10s %4d / %-5d%s" % (label, n or 0, total, note))

        rule("沒有廠區的產品，以及它底下有多少東西")
        rows = db.execute(text("""
            SELECT p.id, COALESCE(v.code,'?') vendor, p.product_code,
                   (SELECT COUNT(*) FROM review_rules    WHERE product_id = p.id),
                   (SELECT COUNT(*) FROM lots            WHERE product_id = p.id),
                   (SELECT COUNT(*) FROM packaging_specs WHERE product_id = p.id)
            FROM products p LEFT JOIN vendors v ON v.id = p.vendor_id
            WHERE p.domain IS NULL
            ORDER BY vendor, p.product_code
        """)).all()
        if not rows:
            print("  （無）")
        for r in rows:
            print("  id=%-4s %-6s %-18s 規則 %-3s 批次 %-3s 測規 %s"
                  % (r[0], r[1], r[2], r[3], r[4], r[5]))

        rule("其中同代碼在真實廠區已經有一筆的（重複，擇一保留）")
        dupes = db.execute(text("""
            SELECT a.id, COALESCE(v.code,'?'), a.product_code, b.id, b.domain
            FROM products a
            JOIN products b ON b.product_code = a.product_code
                           AND b.vendor_id   = a.vendor_id
                           AND b.domain IS NOT NULL
            LEFT JOIN vendors v ON v.id = a.vendor_id
            WHERE a.domain IS NULL
            ORDER BY a.product_code
        """)).all()
        if not dupes:
            print("  （無）")
        for r in dupes:
            print("  %-6s %-18s  未分廠區 id=%-4s  ←→  %s id=%s"
                  % (r[1], r[2], r[0], site(r[4]), r[3]))

        rule("沒有廠區的批次，依產品彙總")
        lots = db.execute(text("""
            SELECT COALESCE(v.code,'?'), p.product_code, COUNT(*),
                   MIN(l.upload_time), MAX(l.upload_time)
            FROM lots l
            JOIN products p ON p.id = l.product_id
            LEFT JOIN vendors v ON v.id = p.vendor_id
            WHERE l.domain IS NULL
            GROUP BY v.code, p.product_code
            ORDER BY COUNT(*) DESC
        """)).all()
        if not lots:
            print("  （無）")
        for r in lots:
            flag = "   ← 型號讀不出來的上傳" if r[1].endswith("_default") else ""
            print("  %-6s %-18s %3d 批   %s ~ %s%s"
                  % (r[0], r[1], r[2], str(r[3])[:10], str(r[4])[:10], flag))

        rule("看起來是解析錯誤留下的產品")
        junk = db.execute(text("""
            SELECT p.id, COALESCE(v.code,'?'), p.product_code, p.domain
            FROM products p LEFT JOIN vendors v ON v.id = p.vendor_id
            WHERE p.product_code LIKE '%%:%%' OR p.product_code LIKE '%% %%'
        """)).all()
        if not junk:
            print("  （無）")
        for r in junk:
            print("  id=%-4s %-6s %-20s %s   ← 標籤文字被當成型號"
                  % (r[0], r[1], r[2], site(r[3])))

        rule("匯入履歷")
        for r in db.execute(text("""
            SELECT id, domain, version, file_name, changed_at
            FROM rule_revisions ORDER BY changed_at
        """)):
            flag = ""
            if not r[1]:
                flag = "   ← 沒有廠區"
                if r[3] and ("無錫" in r[3] or "无锡" in r[3]):
                    flag += "，但檔名指向無錫"
            print("  id=%-3s %-12s v%-3s %-44s %s%s"
                  % (r[0], site(r[1]), r[2], (r[3] or "")[:42], str(r[4])[:16], flag))

        rule("建議")
        print("  · 重複的產品：確認兩邊規則一致後刪掉未分廠區那筆")
        print("  · 其餘未分廠區的產品／批次：用設定頁的廠區下拉指派，或請我寫歸位腳本")
        print("  · 解析錯誤留下的產品：確認底下沒有要留的資料後刪除")
        print("  · 這份報告只讀不寫，可以隨時重跑確認進度")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
