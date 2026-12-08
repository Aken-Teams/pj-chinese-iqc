from sqlalchemy import UniqueConstraint, Column, Integer, String, DateTime, ForeignKey, Numeric, func, JSON, Text
from sqlalchemy.orm import relationship

from sqlalchemy.dialects.mysql import DOUBLE

from app.database import Base

# DOUBLE, not NUMERIC: CP data spans volts down to picoamps, and a
# fixed-point scale wide enough for both is impractical. NUMERIC(15,6)
# rounded every nanoamp reading and limit to exactly zero. See
# migration 016.



class ReviewRule(Base):
    __tablename__ = "review_rules"

    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    param_name = Column(String(50), nullable=False)
    q1_lower = Column(DOUBLE)
    q1_upper = Column(DOUBLE)
    q2_lower = Column(DOUBLE)
    q2_upper = Column(DOUBLE)
    q3_lower = Column(DOUBLE)
    q3_upper = Column(DOUBLE)
    # The 成品群組 this rule belongs to; null = the product's own rules, which
    # is every rule written before migration 035.
    group_id = Column(Integer, ForeignKey("product_groups.id", ondelete="CASCADE"),
                      nullable=True, index=True)
    # Multiply the CP reading by this before comparing with the limits: unit
    # conversion and sign (VBA's 需乘上數值 - 1000 for A to mA, -1 for P-channel).
    # Null = 1.
    scale = Column(DOUBLE)
    created_by = Column(Integer)
    created_at = Column(DateTime, server_default=func.now())

    product = relationship("Product", back_populates="review_rules")


class ReviewResult(Base):
    __tablename__ = "review_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    wafer_id = Column(Integer, ForeignKey("wafers.id"), nullable=False)
    param_name = Column(String(50), nullable=False)
    average = Column(DOUBLE)
    stdev = Column(DOUBLE)
    max_val = Column(DOUBLE)
    min_val = Column(DOUBLE)
    bin1_yield = Column(Numeric(6, 4))
    q1_yield = Column(Numeric(6, 4))
    q2_yield = Column(Numeric(6, 4))
    q3_yield = Column(Numeric(6, 4))
    # 5% / 95% percentiles (強茂's 5%_Tile / 95%_Tile). Null until re-reviewed.
    p05 = Column(DOUBLE)
    p95 = Column(DOUBLE)
    reviewed_at = Column(DateTime, server_default=func.now())

    wafer = relationship("Wafer", back_populates="review_results")


class ReviewGroupResult(Base):
    """內規 / QC yield of one 成品群組 on one wafer (migration 036).

    param_name null is the group's combined yield: dies passing every one of
    the group's parameters. Rows go when the wafer or the group does.
    """
    __tablename__ = "review_group_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    wafer_id = Column(Integer, ForeignKey("wafers.id", ondelete="CASCADE"), nullable=False, index=True)
    group_id = Column(Integer, ForeignKey("product_groups.id", ondelete="CASCADE"),
                      nullable=False, index=True)
    param_name = Column(String(50))
    q2_yield = Column(Numeric(6, 4))
    q3_yield = Column(Numeric(6, 4))


class ReviewThreshold(Base):
    """PASS / WARN / HOLD cut-offs for one site (廠區).

    Replaces the 95/98 that was hardcoded in two routers and matched neither
    site. A row with `domain = None` is the fallback for any site without one.
    """
    __tablename__ = "review_thresholds"

    id = Column(Integer, primary_key=True, autoincrement=True)
    domain = Column(String(20))
    # Null/null is the site's own row. A row naming a vendor and a level is an
    # extra gate on top of it — 徐州 judge 捷捷微 on 特規 ≥ 97% and 祥瑞微 on
    # ≥ 95%, over and above the site bands. See migration 021.
    vendor_id = Column(Integer, ForeignKey("vendors.id"))
    level = Column(String(4))                      # "q1" / "q2" / "q3", or null
    pass_min = Column(DOUBLE, nullable=False)      # >= this -> PASS
    warn_min = Column(DOUBLE, nullable=False)      # >= this -> WARN, below -> HOLD
    # Which yield the cut-offs read: "q1" (against the limits) or "bin1".
    # 徐州's Q1 limits are the vendor's own CP limits, so Q1 yield reproduces the
    # bin yield exactly -- one basis serves both sites.
    basis = Column(String(10), nullable=False, default="q1")
    updated_by = Column(Integer)
    updated_at = Column(DateTime, server_default=func.now())

    # All three columns, so a site can hold its own row plus a gate per vendor
    # and grade. Declared here as well as in the migrations because a fresh
    # install builds the table from the model, and the two had drifted: the
    # live table kept a unique key on `domain` alone that 021 failed to drop,
    # and saving 徐州's 捷捷微 特規 gate came back 1062 Duplicate entry.
    __table_args__ = (
        UniqueConstraint("domain", "vendor_id", "level",
                         name="uq_threshold_domain_vendor_level"),
    )


class RuleRevision(Base):
    """One change to a site's review rules.

    `version` is per site and 1-based, so an exported sheet can name the
    ruleset it was taken from and a returned file can be traced back to it.
    """
    __tablename__ = "rule_revisions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    domain = Column(String(20), index=True)
    version = Column(Integer, nullable=False)
    action = Column(String(20), nullable=False)      # import | clear | edit
    file_name = Column(String(255))
    changed_by = Column(Integer)
    changed_at = Column(DateTime, server_default=func.now())
    note = Column(Text)
    rules_before = Column(Integer)
    rules_after = Column(Integer)
    changes = Column(JSON)
    # The site's complete ruleset as it stood AFTER this revision, so a later
    # "restore to v12" is a copy rather than a replay.
    #
    # `changes` cannot do that job: it is a diff for a human to read, and the
    # import branch records only the values it wrote, never the ones it
    # overwrote. Replaying backwards through an import is therefore impossible
    # — the old limits are simply not in there. A snapshot is a few KB per
    # revision and makes restore exact regardless of what happened in between.
    #
    # Null on every revision written before migration 029; those cannot be
    # restored to, and the UI says so rather than pretending.
    snapshot = Column(JSON)
