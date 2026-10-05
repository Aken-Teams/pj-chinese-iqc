# -*- coding: utf-8 -*-
"""Build 世界先進's CP format template, verified against a real file first.

無錫 reported (CP coding test. 9.21(1).pptx p8) that choosing 世界先進 by hand
read their H2XN15.1-01.csv as 669 wafers with a variable die count. The
template配置 in production is wrong: the file is one wafer of 2,559 rows
carrying 23 parameters, which is what their own 智能模板識別 screen on p6 shows.

The descriptor below is the one verified in the 2026-08 site survey and pinned
in tests/test_real_formats.py. Rather than ask 無錫 to rebuild the template by
hand, this writes it — but only after re-reading their file and confirming the
numbers, because a template that is merely plausible is how the broken one got
there in the first place.

    python scripts/seed_vis_format.py                      # check only
    python scripts/seed_vis_format.py --apply              # write it
    python scripts/seed_vis_format.py --apply --site WXPJ  # tie it to one 廠區

Nothing is deleted. The existing template stays; this adds a correct one
alongside it, and the upload ranking will prefer whichever actually reads the
file. Remove the bad one by hand once you have confirmed the new one works.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import SessionLocal  # noqa: E402
from app.models.vendor import Vendor, VendorFormat  # noqa: E402
from app.services.parser.dynamic_parser import DynamicParser  # noqa: E402

VENDOR_CODE = "VIS"
FORMAT_NAME = "世界先進 CP (verified 2026-08)"

# Verified descriptor. 世界先進's files carry no wafer id anywhere in the sheet,
# only a suffix on the LOT ID, so the whole file is one wafer and the id is cut
# off the end of it.
DESCRIPTOR = dict(
    header_row=19,
    lower_limit_row=23,
    upper_limit_row=22,
    data_start_row=30,
    electrical_start_col=6,
    bin_col=3,
    x_coord_col=4,
    y_coord_col=5,
    wafer_id_source="cell",
    wafer_id_cell="4,2",
    wafer_id_pattern=r"-(\d+)$",
    product_id_cell="2,2",
    lot_id_cell="4,2",
    text_delimiter="comma",
    product_id_col=None,
    lot_id_col=None,
    wafer_id_col=None,
    fixed_die_count=None,
)

# What the file must read as for the descriptor to be trusted. Taken from
# 無錫's own wizard screen, not invented here.
EXPECTED = {"wafers": 1, "rows": 2559, "params": 23,
            "product": "RDWF0DAS5", "lot": "H2XN15.1-01"}

SAMPLES = [
    os.path.join(os.path.dirname(__file__), "..", "..", "test_uploads", "H2XN15.1-01.csv"),
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "無錫", "H2XN15.1-01.csv"),
]


def _sample() -> str | None:
    for p in SAMPLES:
        if os.path.exists(p):
            return p
    return None


def verify(path: str) -> bool:
    pv = DynamicParser(vendor_code=VENDOR_CODE, **DESCRIPTOR).preview(path)
    got = {
        "wafers": pv.get("wafersDetected"),
        "rows": pv.get("dataRows"),
        "params": len(pv.get("paramNames") or []),
        "product": pv.get("productId"),
        "lot": pv.get("lotId"),
    }
    ok = True
    print("  比對 %s" % os.path.basename(path))
    for k, want in EXPECTED.items():
        mark = "OK " if got[k] == want else "NG "
        if got[k] != want:
            ok = False
        print("    %s %-8s 期望 %-14s 實際 %s" % (mark, k, want, got[k]))
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the template")
    ap.add_argument("--site", default="", help="AD domain code; blank = all sites")
    args = ap.parse_args()

    sample = _sample()
    if not sample:
        print("找不到樣本檔 H2XN15.1-01.csv，無法驗證。放到 test_uploads/ 後再執行。")
        return 2

    print("驗證描述子…")
    if not verify(sample):
        print("\n數字對不上，不寫入。描述子或樣本檔有一方不是預期的版本。")
        return 1
    print("  全部相符。\n")

    if not args.apply:
        print("這是檢查模式，未寫入任何東西。確認無誤後加上 --apply 再跑一次。")
        return 0

    db = SessionLocal()
    try:
        vendor = db.query(Vendor).filter(Vendor.code == VENDOR_CODE).first()
        if not vendor:
            print("資料庫裡沒有廠商 %s，請先在廠商管理建立。" % VENDOR_CODE)
            return 1

        existing = (db.query(VendorFormat)
                    .filter(VendorFormat.vendor_id == vendor.id,
                            VendorFormat.format_name == FORMAT_NAME).first())
        if existing:
            print("模板「%s」已存在 (id=%d)，不重複建立。" % (FORMAT_NAME, existing.id))
            return 0

        fmt = VendorFormat(vendor_id=vendor.id, format_name=FORMAT_NAME,
                           domain=args.site or None, **DESCRIPTOR)
        db.add(fmt)
        db.commit()
        db.refresh(fmt)
        print("已建立模板 id=%d，廠區=%s" % (fmt.id, args.site or "不分廠區"))
        print("請上傳 H2XN15.1-01.csv 確認，確認無誤後再手動刪除舊的那張。")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
