from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Text, UniqueConstraint, func
from sqlalchemy.orm import relationship

from app.database import Base


class Product(Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # product_code is unique PER SITE (廠區), not globally: each site keeps its
    # own product + specs/rules copy, so 無錫 and 徐州 can both have "A033A"
    # independently. Null domain = legacy (pre-separation), treated as 徐州.
    product_code = Column(String(50), nullable=False)
    # The vendor's public model number (JJW 對外型號 JMT3401LJ for Product ID
    # J001A). Products are keyed on product_code — that is what the CP files
    # carry — but 徐州's 電性管控表 identifies its rows by this instead, so the
    # mapping has to be recorded to read that sheet at all. Null until a sheet
    # that carries both has been imported. See migration 020.
    external_code = Column(String(50))
    # 徐州's own code for the packaged part (PJA3401A_R1_005A1 for J006A). The
    # third name the same product goes by, and the one their 電性管控表 is keyed
    # on — so a customer uploading their own working sheet can be understood
    # without hand-translating it first. See migration 024.
    package_code = Column(String(100), index=True)
    vendor_id = Column(Integer, ForeignKey("vendors.id"))
    description = Column(Text)
    domain = Column(String(20), index=True)
    created_at = Column(DateTime, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("product_code", "domain", name="uq_product_code_domain"),
    )

    vendor = relationship("Vendor", back_populates="products")
    lots = relationship("Lot", back_populates="product")
    review_rules = relationship("ReviewRule", back_populates="product")
    packaging_specs = relationship("PackagingSpec", back_populates="product")
