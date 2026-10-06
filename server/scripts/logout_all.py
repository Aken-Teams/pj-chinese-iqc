# -*- coding: utf-8 -*-
"""End every logged-in session. Run this from the deploy.

Tokens carry no expiry, so a browser that signed in once stays signed in. That
is how 無錫 spent months working under the shared ADMIN account — the password
had been changed, but their tab never asked again, and every file they uploaded
went in under the admin's site instead of 無錫's. Hence "why does my upload not
match" and "why am I seeing 徐州's data".

Raising the auth epoch invalidates every token issued before it. Nobody loses
anything: they land on the login screen and sign in as themselves, which is the
point.

    python scripts/logout_all.py                       # show, change nothing
    python scripts/logout_all.py --apply               # do it
    python scripts/logout_all.py --apply -n "v2.4 部署"

Add the --apply line to the deploy script, after the migration step.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import SessionLocal  # noqa: E402
from app.services import auth_epoch  # noqa: E402
from app.services import audit  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("-n", "--note", default="", help="為什麼（會寫進稽核紀錄）")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        now = auth_epoch.current(db)
        print("目前的 auth epoch：%d" % now)
        if not args.apply:
            print("加上 --apply 會升到 %d，所有人都要重新登入。" % (now + 1))
            return 0

        nxt = auth_epoch.bump(db, actor_id=None, note=args.note or "部署")
        audit.record(db, None, "logout_all", audit.ACCOUNT, nxt,
                     summary="強制全員重新登入（epoch %d → %d）%s"
                             % (now, nxt, ("：" + args.note) if args.note else ""),
                     detail={"from": now, "to": nxt, "note": args.note or None})
        db.commit()
        print("已升到 %d。所有既有的登入都失效了。" % nxt)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
