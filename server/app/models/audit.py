from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, JSON, func
from sqlalchemy.dialects.mysql import DOUBLE

from app.database import Base


class AuditLog(Base):
    """One write, by one person, to one thing.

    Written by `app.services.audit.record`, never constructed directly, so
    every call site goes through the same shape. The log is append-only: there
    is no endpoint that edits or deletes a row, because a trail someone can
    tidy is not a trail.
    """
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    at = Column(DateTime, server_default=func.now(), index=True)
    user_id = Column(Integer, index=True)
    # Snapshot, not a join: an account can be renamed or deleted and the log
    # still has to name who acted.
    user_name = Column(String(100))
    # The site the touched row belongs to, not the actor's. An admin editing
    # 無錫's rules files under 無錫 so 無錫 can see what happened to them.
    domain = Column(String(20), index=True)
    action = Column(String(40), nullable=False, index=True)
    entity = Column(String(30), nullable=False, index=True)
    entity_id = Column(String(80), index=True)
    summary = Column(String(500))
    detail = Column(JSON)


class LotJudgement(Base):
    """Every verdict a lot has ever carried, and what it was judged against.

    Widening a limit and re-judging is legitimate — IQC limits do change. What
    was wrong before is that doing so erased the previous verdict, so from the
    outside it looked as though the lot had always passed. Each row names the
    rule revision in force when it was written, so "V1 判 HOLD，V2 判 PASS" is
    something the page can state rather than something a person has to
    reconstruct from the files.
    """
    __tablename__ = "lot_judgements"

    id = Column(Integer, primary_key=True, autoincrement=True)
    lot_id = Column(Integer, ForeignKey("lots.id", ondelete="CASCADE"),
                    nullable=False, index=True)
    at = Column(DateTime, server_default=func.now())
    judged_by = Column(Integer)
    judged_by_name = Column(String(100))
    judgement = Column(String(10))
    judged_yield = Column(DOUBLE)
    rule_version = Column(Integer)
    pass_min = Column(DOUBLE)
    warn_min = Column(DOUBLE)
    basis = Column(String(10))
    # Set when this re-judge withdrew a confirmation, naming what it undid.
    note = Column(String(255))
