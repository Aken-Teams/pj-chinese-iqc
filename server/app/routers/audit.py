# -*- coding: utf-8 -*-
"""Read the audit trail.

Read-only by design. There is no endpoint here that edits or deletes a row,
because a record someone can tidy afterwards answers no question worth asking.

Site scoping follows the rest of the system: a site user sees what happened to
their own site, an admin sees everything and can narrow to one site. Rows with
no domain are system-wide actions and only an admin sees those.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.dependencies import get_db, get_current_user, can_see_all_domains
from app.models.audit import AuditLog
from app.models.user import User

router = APIRouter(prefix="/api/audit", tags=["audit"])


class AuditRow(BaseModel):
    id: int
    at: str
    user: Optional[str] = None
    domain: Optional[str] = None
    action: str
    entity: str
    entityId: Optional[str] = None
    summary: Optional[str] = None
    detail: Optional[dict | list] = None


class AuditPage(BaseModel):
    items: list[AuditRow]
    total: int
    page: int
    pageSize: int
    totalPages: int
    # Only the values actually present, so a filter can never empty the table.
    entities: list[str]
    actions: list[str]


@router.get("", response_model=AuditPage)
def list_audit(
    entity: str = Query("", description="upload / review / rule / spec / …"),
    action: str = Query(""),
    entity_id: str = Query("", description="Everything that touched one row"),
    site: str = Query("", description="Admin-only 廠區 narrowing"),
    search: str = Query("", description="Free text over the summary"),
    from_date: Optional[str] = Query(None, description="YYYY-MM-DD"),
    to_date: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    q = db.query(AuditLog)
    if not can_see_all_domains(user):
        q = q.filter(AuditLog.domain == user.domain)
    elif site:
        q = q.filter(AuditLog.domain == site)

    if entity:
        q = q.filter(AuditLog.entity == entity)
    if action:
        q = q.filter(AuditLog.action == action)
    if entity_id:
        q = q.filter(AuditLog.entity_id == entity_id)
    if search:
        like = f"%{search.strip()}%"
        q = q.filter(or_(AuditLog.summary.ilike(like),
                         AuditLog.user_name.ilike(like),
                         AuditLog.entity_id.ilike(like)))
    if from_date:
        q = q.filter(AuditLog.at >= datetime.strptime(from_date, "%Y-%m-%d"))
    if to_date:
        # Inclusive of the end day, which is what a person picking a date means.
        end = datetime.strptime(to_date, "%Y-%m-%d").replace(hour=23, minute=59, second=59)
        q = q.filter(AuditLog.at <= end)

    total = q.count()
    rows = (q.order_by(AuditLog.at.desc(), AuditLog.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())

    # Taken from the same scope as the rows, so the dropdowns only ever offer
    # values that exist for this user.
    scoped = db.query(AuditLog)
    if not can_see_all_domains(user):
        scoped = scoped.filter(AuditLog.domain == user.domain)
    elif site:
        scoped = scoped.filter(AuditLog.domain == site)
    entities = sorted({r[0] for r in scoped.with_entities(AuditLog.entity).distinct()})
    actions = sorted({r[0] for r in scoped.with_entities(AuditLog.action).distinct()})

    return AuditPage(
        items=[AuditRow(
            id=r.id,
            at=r.at.isoformat() if r.at else "",
            user=r.user_name,
            domain=r.domain,
            action=r.action,
            entity=r.entity,
            entityId=r.entity_id,
            summary=r.summary,
            detail=r.detail,
        ) for r in rows],
        total=total, page=page, pageSize=page_size,
        totalPages=max(1, (total + page_size - 1) // page_size),
        entities=entities, actions=actions,
    )
