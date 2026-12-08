from sqlalchemy import Column, DateTime, Integer, String, func

from app.database import Base


class ErpBomItem(Base):
    """One line of 強茂's ERP 用料表 (report PJBMR011): which chip goes into
    which finished product.

    岡山's chip is identified by its WAF part number; one chip goes into many
    finished parts (成品料號), each with a PJ Type and a 測規 document number.
    The report runs to ~64,000 lines; only the chip lines are kept, once per
    (chip, finished part). Re-importing replaces the site's lines. Migration 035.
    """
    __tablename__ = "erp_bom_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    domain = Column(String(20), index=True)
    # Canonical WAF number (k / pcs folded together).
    wafer_part_no = Column(String(30), nullable=False, index=True)
    # The supplier's model for the chip ("Wafer Type" in the report: MMP9435M-K).
    wafer_type = Column(String(100), index=True)
    wafer_vendor = Column(String(100))
    product_part_no = Column(String(100), nullable=False)   # 成品料號
    pj_type = Column(String(100), index=True)
    pj_package = Column(String(100))
    pj_function = Column(String(100))
    doc_no = Column(String(100))                              # 測規文件編號
    imported_at = Column(DateTime, server_default=func.now())
