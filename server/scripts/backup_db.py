# -*- coding: utf-8 -*-
"""Dump the database to a .sql file, without needing mysqldump installed.

Written because testing a rules import has no undo: `import_confirm` replaces
all six limits on an existing rule, and the revision it records holds the new
values, not the old ones. A backup is the only way back.

Skips `electrical_values` and `die_data` by default — 2.3 GB of raw die
measurements that no rules import, review or threshold change ever writes. They
are only ever appended to by a CP file upload, so if a test upload adds rows,
deleting that lot undoes it. Pass --all to include them anyway.

    python scripts/backup_db.py                       # to backups/<timestamp>.sql
    python scripts/backup_db.py -o d:/tmp/before.sql
    python scripts/backup_db.py --all                 # everything, slow and large

Restore:

    mysql -h <host> -P <port> -u <user> -p <db> < file.sql

or, with no mysql client:

    python scripts/backup_db.py --restore file.sql
"""
from __future__ import annotations

import argparse
import datetime
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")

# Raw measurements. Huge, and untouched by anything a configuration test does.
BULK = ("electrical_values", "die_data")
ROWS_PER_INSERT = 500


def literal(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (bytes, bytearray)):
        return "0x" + v.hex()
    if isinstance(v, (datetime.datetime, datetime.date)):
        return "'%s'" % v
    s = str(v)
    for a, b in (("\\", "\\\\"), ("'", "\\'"), ("\n", "\\n"), ("\r", "\\r"),
                 ("\x00", "\\0"), ("\x1a", "\\Z")):
        s = s.replace(a, b)
    return "'%s'" % s


def dump(out_path: str, include_bulk: bool) -> int:
    db = SessionLocal()
    try:
        tables = [r[0] for r in db.execute(text("SHOW TABLES"))]
        if not include_bulk:
            tables = [t for t in tables if t not in BULK]

        os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
        total = 0
        with open(out_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("-- backup_db.py  %s\n" % datetime.datetime.now().isoformat(" ")[:19])
            if not include_bulk:
                f.write("-- 不含 %s（原始量測值，設定類操作不會動到）\n" % "、".join(BULK))
            # Order is not resolved against foreign keys; switching the checks
            # off for the restore is simpler and is what mysqldump does too.
            f.write("SET FOREIGN_KEY_CHECKS=0;\nSET NAMES utf8mb4;\n\n")

            for table in tables:
                create = db.execute(text("SHOW CREATE TABLE `%s`" % table)).first()[1]
                f.write("DROP TABLE IF EXISTS `%s`;\n%s;\n" % (table, create))

                cols = [r[0] for r in db.execute(text("SHOW COLUMNS FROM `%s`" % table))]
                collist = ", ".join("`%s`" % c for c in cols)
                n, batch = 0, []
                result = db.execute(text("SELECT %s FROM `%s`" % (collist, table)))
                for row in result:
                    batch.append("(%s)" % ", ".join(literal(v) for v in row))
                    if len(batch) >= ROWS_PER_INSERT:
                        f.write("INSERT INTO `%s` (%s) VALUES\n%s;\n"
                                % (table, collist, ",\n".join(batch)))
                        n += len(batch)
                        batch = []
                if batch:
                    f.write("INSERT INTO `%s` (%s) VALUES\n%s;\n"
                            % (table, collist, ",\n".join(batch)))
                    n += len(batch)
                f.write("\n")
                total += n
                print("  %-26s %8d 列" % (table, n))

            f.write("SET FOREIGN_KEY_CHECKS=1;\n")

        size = os.path.getsize(out_path) / 1024 / 1024
        print("\n已寫入 %s（%d 列，%.1f MB）" % (out_path, total, size))
        if not include_bulk:
            print("未包含 %s。還原後既有的晶圓量測資料仍在原處。" % "、".join(BULK))
        return 0
    finally:
        db.close()


def restore(path: str) -> int:
    """Replay a dump. Statement-at-a-time, which is slow but needs no client."""
    db = SessionLocal()
    try:
        sql = open(path, encoding="utf-8").read()
        # Split on ";\n" rather than ";" so semicolons inside values survive.
        statements = [s.strip() for s in sql.split(";\n") if s.strip()
                      and not s.strip().startswith("--")]
        for i, stmt in enumerate(statements, 1):
            db.execute(text(stmt))
            if i % 50 == 0:
                print("  %d / %d" % (i, len(statements)))
        db.commit()
        print("已還原 %d 個敘述。" % len(statements))
        return 0
    finally:
        db.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out", default="")
    ap.add_argument("--all", action="store_true", help="含原始量測值（很大）")
    ap.add_argument("--restore", metavar="FILE", default="")
    args = ap.parse_args()

    if args.restore:
        print("即將以 %s 覆蓋資料庫。" % args.restore)
        return restore(args.restore)

    out = args.out or os.path.join(
        os.path.dirname(__file__), "..", "backups",
        "backup_%s.sql" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    return dump(out, args.all)


if __name__ == "__main__":
    raise SystemExit(main())
