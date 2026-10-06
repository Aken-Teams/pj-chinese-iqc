from sqlalchemy import Column, Integer, String, DateTime, func

from app.database import Base


class AppSetting(Base):
    """One system-wide value, by name.

    Deliberately small. Everything configurable per site lives in its own
    table with its own columns; this is for the handful of things that are
    true for the whole installation and have to survive a restart.
    """
    __tablename__ = "app_settings"

    key = Column(String(60), primary_key=True)
    value = Column(String(255))
    updated_at = Column(DateTime, server_default=func.now())
    updated_by = Column(Integer)
    note = Column(String(255))
