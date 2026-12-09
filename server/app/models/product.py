from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Text, UniqueConstraint, func
from sqlalchemy.orm import relationship
from sqlalchemy.dialects.mysql import DOUBLE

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
    # What people call it on screen. 徐州 asked for 型號 names they can change
    # — "4845" means nothing to an operator — but product_code cannot be the
    # one that changes: each upload finds its product by the Product ID in the
    # CP file, so a renamed code would leave the next 4845 file creating a new,
    # rule-less 4845 beside it. This is the name; product_code stays the key.
    # Null shows the code. See migration 031.
    display_name = Column(String(100))
    # 強茂's own part number for the chip (WAF007958), the key their ERP 用料表
    # and VBA files use. Stored canonical: purchasing orders the same chip as a
    # "k" number (WAF9…) or a "pcs" number (WAF0…), and both mean this product.
    # See app/services/wafer_part.py and migration 035.
    wafer_part_no = Column(String(30), index=True)
    # 強茂's VBA settings (migration 036). CP Yield = good dies /
    # (total_die - dies in an edge bin). All null: yields as before, over the
    # dies the file holds.
    total_die = Column(Integer)
    edge_bins = Column(String(60))           # "2,3" - bin numbers of edge dies
    accept_yield = Column(DOUBLE)            # 晶片允收良率, e.g. 0.95
    # 封裝阻抗 per PJ Type, mΩ (migration 038): {"PJA3412": 10, ...}. Taken
    # off the RDS limits when a finished product's 測規 becomes a chip rule.
    package_impedance = Column(Text)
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
    package_codes = relationship("ProductPackageCode", back_populates="product",
                                 cascade="all, delete-orphan")
    groups = relationship("ProductGroup", back_populates="product",
                          cascade="all, delete-orphan", order_by="ProductGroup.sort_order")


class ProductGroup(Base):
    """One set of finished products judged by the same limits.

    岡山 puts one chip into several finished products (PJ Types), each with
    its own 成品測規. Those whose 測規 are the same form one group, and each
    group has its own rules - so one wafer gets one 內規 / QC yield per group.
    A product with no groups keeps the single set of rules it always had
    (徐州, 無錫, and most of 岡山's vendors). See migration 035.
    """
    __tablename__ = "product_groups"

    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    name = Column(String(200), nullable=False)
    # The PJ Types / finished part numbers in the group, as a JSON list.
    pj_types = Column(Text)
    # This finished product's 允收良率 (migration 039); empty: the chip's.
    accept_yield = Column(DOUBLE)
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, server_default=func.now())

    product = relationship("Product", back_populates="groups")


class ProductPackageCode(Base):
    """Every 封裝型號 a product is sold under.

    One chip is packaged several ways: J007A ships as PJA3405, PJA3407 and
    PJA3407E, with the same limits. `Product.package_code` holds one name, so
    the first one imported was kept and the rest dropped — and a sheet keyed on
    one of the dropped names could not find its chip. This holds them all.

    `Product.package_code` stays as it was (the first one seen); this table is
    what lookups read. See migration 030.
    """
    __tablename__ = "product_package_codes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    package_code = Column(String(100), nullable=False, index=True)
    created_at = Column(DateTime, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("product_id", "package_code", name="uq_product_package_code"),
    )

    product = relationship("Product", back_populates="package_codes")
