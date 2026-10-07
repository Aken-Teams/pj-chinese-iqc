from sqlalchemy import (Column, DateTime, ForeignKey, Integer, String,
                        UniqueConstraint, func)

from app.database import Base


class ParamAlias(Base):
    """One plant's name for a test, against the name its tester reports.

    無錫 head their columns by bias ("VTH  @250uA") and their CP program reports
    VTH1 / VTH2 / VTH3. The heading fits all three equally, so the importer
    cannot choose — and choosing wrong hangs a limit on a test nobody meant,
    which still reads as configured. The person who knows answers once, here.

    Per product, not global: the same heading means a different test on a
    different part.
    """
    __tablename__ = "param_aliases"

    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    sheet_name = Column(String(100), nullable=False)
    param_name = Column(String(50), nullable=False)
    created_by = Column(Integer)
    created_at = Column(DateTime, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("product_id", "sheet_name", name="uq_alias_product_sheet"),
    )
