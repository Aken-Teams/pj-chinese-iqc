# -*- coding: utf-8 -*-
"""Teach the system the other names a product goes by, from a control standard.

徐州 identify one part three ways and every file uses a different one:

    PJA3401A_R1_005A1   封裝型號     their own code for the packaged part
    J006A               Product ID   what the CP files report — what we key on
    JMT3401AJ           對外型號     the vendor's datasheet model number

Their 電性管控表 — the sheet they actually maintain and would naturally send —
carries the first and third, and none of that appears anywhere in a CP file:
not in the header, not in the test program name, not in the filename. So the
mapping cannot be derived. Someone has to state it once.

The control standard states it: all three on one row. This reads that file and
records the two missing names on each product, after which their working sheet
imports on its own.

Only fills blanks. A product that already carries a name keeps it — this is a
one-time seeding, not a sync, and silently rewriting an identifier someone had
corrected by hand would be the wrong kind of helpful.

    python scripts/seed_identifier_map.py "../data/徐州/PJXZ晶片CP data审核管控标准.xlsx" PJXZ
    python scripts/seed_identifier_map.py <file> <site> --apply
"""
from __future__ import annotations

import argparse
import os
import sys

import openpyxl

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.services import audit  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")

# Column A 封裝型號, B Product ID, C 對外型號; data starts at row 5. This is the
# shape of the control standard, which is also what the exporter writes.
PACKAGE_COL, PRODUCT_COL, EXTERNAL_COL, FIRST_ROW = 1, 2, 3, 5


def cell(ws, row, col) -> str:
    v = ws.cell(row, col).value
    return "" if v is None else str(v).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file", help="管控標準 .xlsx")
    ap.add_argument("site", help="廠區代碼，例如 PJXZ")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    wb = openpyxl.load_workbook(args.file, data_only=True)
    db = SessionLocal()
    try:
        products = {
            code: (pkg, ext)
            for code, pkg, ext in db.execute(text(
                "SELECT product_code, package_code, external_code FROM products "
                "WHERE domain = :d"), {"d": args.site})
        }

        plan, missing, kept = [], [], []
        for ws in wb.worksheets:
            for r in range(FIRST_ROW, ws.max_row + 1):
                pkg = cell(ws, r, PACKAGE_COL)
                pid = cell(ws, r, PRODUCT_COL)
                ext = cell(ws, r, EXTERNAL_COL)
                if not pid:
                    # A package the standard lists without a Product ID. Common
                    # and not an error: it is a variant with no CP data of its
                    # own. Reported so the gap is visible rather than assumed.
                    if pkg:
                        missing.append((ws.title, pkg))
                    continue
                if pid not in products:
                    missing.append((ws.title, "%s（系統無此型號）" % pid))
                    continue
                have_pkg, have_ext = products[pid]
                write = {}
                if pkg and not have_pkg:
                    write["package_code"] = pkg
                if ext and not have_ext:
                    write["external_code"] = ext
                if write:
                    plan.append((ws.title, pid, pkg, ext, write))
                else:
                    kept.append((pid, have_pkg, have_ext))

        print("%-6s %-10s %-22s %-14s" % ("廠商", "Product ID", "封裝型號", "對外型號"))
        print("─" * 60)
        for vendor, pid, pkg, ext, _w in plan:
            print("%-6s %-10s %-22s %-14s" % (vendor, pid, pkg, ext))
        print("\n可寫入 %d 筆" % len(plan))
        if kept:
            print("已有值、不覆蓋 %d 筆：%s"
                  % (len(kept), "、".join(k[0] for k in kept)))
        if missing:
            print("\n沒有 Product ID 或系統查無此型號，跳過 %d 筆：" % len(missing))
            for vendor, what in missing:
                print("    %-6s %s" % (vendor, what))
            print("  ← 這些要請對方在管控標準補上 Product ID，否則他們的"
                  "電性管控表裡這幾個封裝永遠對不到。")

        if not args.apply:
            print("\n這是預覽，未寫入任何東西。確認後加上 --apply。")
            return 0

        for _vendor, pid, _pkg, _ext, write in plan:
            db.execute(
                text("UPDATE products SET %s WHERE product_code = :c AND domain = :d"
                     % ", ".join("%s = :%s" % (k, k) for k in write)),
                {**write, "c": pid, "d": args.site},
            )
        audit.record(
            db, None, "seed_identifier_map", audit.PRODUCT, args.site,
            domain=args.site,
            summary="自 %s 建立型號對照：%d 筆"
                    % (os.path.basename(args.file), len(plan)),
            detail={"file": os.path.basename(args.file),
                    "written": [{"productCode": p, "package": k, "external": e}
                                for _v, p, k, e, _w in plan]},
        )
        db.commit()
        print("\n已寫入 %d 筆。該廠區現在可以直接匯入自己的電性管控表。" % len(plan))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
