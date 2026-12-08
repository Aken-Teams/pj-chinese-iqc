"""PAT / SYL / SBL (migration 037). See app/services/pat.py for the method."""
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.mysql import DOUBLE

from app.database import Base


class PatSetting(Base):
    """One site's PAT switch and when to recalculate."""
    __tablename__ = "pat_settings"

    domain = Column(String(20), primary_key=True)
    enabled = Column(Boolean, nullable=False, default=False)
    min_lots = Column(Integer, nullable=False, default=10)
    min_wafers = Column(Integer, nullable=False, default=240)
    pat_sigma = Column(DOUBLE(asdecimal=False), nullable=False, default=6)
    limit_sigma = Column(DOUBLE(asdecimal=False), nullable=False, default=4)
    updated_by = Column(Integer)
    updated_at = Column(DateTime, server_default=func.now())


class PatVersion(Base):
    """One calculation of a 型號's control values. Added, never changed."""
    __tablename__ = "pat_versions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    version = Column(Integer, nullable=False)
    calculated_at = Column(DateTime, server_default=func.now())
    trigger = Column(String(10))
    lot_ids = Column(Text)
    lots = Column(Integer)
    wafers = Column(Integer)
    limits = Column(Text)
    syl = Column(DOUBLE(asdecimal=False))
    sbl = Column(Text)
    settings = Column(Text)
    created_by = Column(Integer)


class PjTypeSpec(Base):
    """One section of a PJ Type 測規 PDF (migration 038). A new revision is a
    new row; the latest per (doc_no, section) is the one in force."""
    __tablename__ = "pj_type_specs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    domain = Column(String(20), index=True)
    doc_no = Column(String(40), nullable=False, index=True)
    revision = Column(String(10))
    pj_type = Column(String(100))
    family = Column(String(60))
    package = Column(String(40))
    section = Column(String(10), nullable=False, default="")
    items = Column(Text)
    file_name = Column(String(255))
    uploaded_by = Column(Integer)
    uploaded_at = Column(DateTime, server_default=func.now())
