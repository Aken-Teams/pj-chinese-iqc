# -*- coding: utf-8 -*-
"""End every session at once.

Tokens carry no expiry, which is how 無錫 stayed signed in as the shared ADMIN
account for months after the password was changed — and why their uploads kept
landing under the admin's site instead of their own. A password change cannot
reach a token already issued; this can.

Every token is stamped with the epoch in force when it was issued. Raising the
epoch invalidates every token stamped with a lower one, so everyone lands back
on the login screen and has to say who they are. Call it from the deploy:

    python scripts/logout_all.py --apply --note "2026-10 部署"
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.models.app_setting import AppSetting

KEY = "auth_epoch"


def current(db: Session) -> int:
    """The epoch a token must carry to be accepted.

    1 when the row is missing, which is what a database predating migration 023
    looks like — it must not mean "accept anything".
    """
    row = db.query(AppSetting).filter(AppSetting.key == KEY).first()
    try:
        return int(row.value) if row and row.value else 1
    except (TypeError, ValueError):
        return 1


def bump(db: Session, actor_id: Optional[int] = None, note: str = "") -> int:
    """Raise the epoch. Returns the new value. Does not commit."""
    row = db.query(AppSetting).filter(AppSetting.key == KEY).first()
    if row is None:
        row = AppSetting(key=KEY, value="1")
        db.add(row)
    nxt = current(db) + 1
    row.value = str(nxt)
    row.updated_at = datetime.utcnow()
    row.updated_by = actor_id
    row.note = note[:255] or None
    return nxt
