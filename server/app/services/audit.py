# -*- coding: utf-8 -*-
"""The system's record of who did what.

Every write goes through `record`. It does not commit — the caller's own commit
carries the log row with the change it describes, so a rolled-back edit leaves
no log claiming it happened, and a logged edit is never missing its log.

Actions are verb_noun and stable; the UI translates them for display, so
renaming one here renames it in six months of history too. `entity` plus
`entity_id` is what makes a trail followable: everything that ever touched lot
42 is one query.
"""
from __future__ import annotations

import datetime
import decimal
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.user import User

# Grouped by what they touch, which is also how the 稽核紀錄 page filters.
UPLOAD = "upload"
REVIEW = "review"
RULE = "rule"
SPEC = "spec"
THRESHOLD = "threshold"
FORMAT = "format"
PRODUCT = "product"
VENDOR = "vendor"
ACCOUNT = "account"


def jsonable(value: Any) -> Any:
    """Make a detail payload safe for the JSON column.

    Values read back from the database are not plain Python: a DOUBLE comes
    back as Decimal, a DATETIME as datetime, and `json.dumps` refuses both. The
    first delete that recorded a rule's limits therefore failed at commit with
    "Object of type Decimal is not JSON serializable" — the audit row took the
    operation down with it.

    Converted here rather than at each call site so a new one cannot reintroduce
    it: the whole point of a single `record` is that nobody has to remember.
    """
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def record(
    db: Session,
    user: Optional[User],
    action: str,
    entity: str,
    entity_id: Any = None,
    summary: str = "",
    detail: Optional[dict] = None,
    domain: Optional[str] = None,
) -> AuditLog:
    """Stage one audit row. Commit is the caller's, deliberately.

    `domain` is the site of the thing touched. Pass it explicitly whenever the
    target has one: defaulting to the actor's site would file an admin's edit
    to 無錫's rules under the admin's own (usually empty) site, and 無錫 would
    never see that it happened to them.
    """
    row = AuditLog(
        user_id=user.id if user else None,
        user_name=(user.name or user.employee_id) if user else None,
        domain=domain if domain is not None else (user.domain if user else None),
        action=action,
        entity=entity,
        entity_id=None if entity_id is None else str(entity_id)[:80],
        summary=summary[:500],
        detail=jsonable(detail),
    )
    db.add(row)
    return row


def diff(before: dict, after: dict, fields: list[str]) -> dict:
    """The subset of `fields` that actually changed, as {field: [old, new]}.

    Logging the whole row on every edit buries the one number that moved. A
    limit going from 0.44 to 8.95 is the finding; the other twelve unchanged
    columns are noise.
    """
    out: dict[str, list[Any]] = {}
    for f in fields:
        old, new = before.get(f), after.get(f)
        if old != new:
            out[f] = [old, new]
    return out


def describe(changes: dict) -> str:
    """A one-line reading of a `diff` result, for the summary column."""
    if not changes:
        return "沒有變更"
    return "、".join(
        "%s %s → %s" % (f, _fmt(v[0]), _fmt(v[1])) for f, v in list(changes.items())[:6]
    )


def _fmt(v: Any) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return ("%.6g" % v)
    return str(v)
