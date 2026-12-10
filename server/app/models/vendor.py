from sqlalchemy import Boolean, Column, Integer, String, DateTime, ForeignKey, UniqueConstraint, JSON, func
from sqlalchemy import false as sa_false
from sqlalchemy.orm import relationship

from app.database import Base


class Vendor(Base):
    __tablename__ = "vendors"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False)
    code = Column(String(20), unique=True, nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    formats = relationship("VendorFormat", back_populates="vendor")
    products = relationship("Product", back_populates="vendor")
    site_links = relationship("VendorDomain", cascade="all, delete-orphan", back_populates="vendor")


class VendorSiteDisabled(Base):
    """A vendor switched off at one 廠區 (2026-12-10).

    Deleting a vendor took its specs with it - 璟茂's 2,787 VBA rules hung on
    one click - and was refused anyway once any lot existed. Switching off
    keeps everything (templates, specs, the lots already uploaded) and only
    stops new uploads from that site; switching back on restores it. Per site,
    because a vendor is shared: 無錫 switching off JJW must not stop 徐州.
    """
    __tablename__ = "vendor_site_disabled"

    id = Column(Integer, primary_key=True, autoincrement=True)
    vendor_id = Column(Integer, ForeignKey("vendors.id"), nullable=False, index=True)
    domain = Column(String(20), nullable=False)
    disabled_by = Column(String(50))
    disabled_at = Column(DateTime, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("vendor_id", "domain", name="uq_vendor_site_disabled"),
    )


class VendorDomain(Base):
    """Which AD sites (廠區) a vendor is visible to. A vendor is a shared
    supplier (unique code) that can serve multiple sites — e.g. JJW serves both
    徐州 and 無錫 — so this is a many-to-many. A vendor with NO rows is
    unassigned and visible to everyone (backward-compatible default)."""
    __tablename__ = "vendor_domains"

    id = Column(Integer, primary_key=True, autoincrement=True)
    vendor_id = Column(Integer, ForeignKey("vendors.id"), nullable=False)
    domain = Column(String(20), nullable=False, index=True)

    vendor = relationship("Vendor", back_populates="site_links")

    __table_args__ = (
        UniqueConstraint("vendor_id", "domain", name="uq_vendor_domain"),
    )


class VendorFormat(Base):
    __tablename__ = "vendor_formats"

    id = Column(Integer, primary_key=True, autoincrement=True)
    vendor_id = Column(Integer, ForeignKey("vendors.id"), nullable=False)
    format_name = Column(String(100))
    header_row = Column(Integer, nullable=False)
    data_start_row = Column(Integer, nullable=False)
    # Optional: a format may genuinely have no spec-limit rows, and a template
    # under construction has not chosen them yet.
    lower_limit_row = Column(Integer, nullable=True)
    upper_limit_row = Column(Integer, nullable=True)
    electrical_start_col = Column(Integer, nullable=False)
    # Nullable since the 2026-08 site survey: of six real vendor formats only two
    # carry a per-row wafer id column. See `wafer_id_source` below.
    wafer_id_col = Column(Integer, nullable=True)
    # How this tester says a die passed, when it does not say "bin 1":
    # null/"bin1" (the default everyone else uses), "prefix" (a column whose
    # value starts with pass_value), or "equals" (a column equal to it). The
    # parser normalises a passing die to bin 1 so nothing downstream needs to
    # know. See migration 026.
    pass_rule = Column(String(10))
    pass_col = Column(Integer)
    pass_value = Column(String(40))
    bin_col = Column(Integer, nullable=False)
    x_coord_col = Column(Integer)
    y_coord_col = Column(Integer)
    product_id_col = Column(Integer)
    lot_id_col = Column(Integer)
    fixed_die_count = Column(Integer, nullable=True)
    # Read product/lot from a fixed metadata cell instead of data rows.
    # Format: "row,col" (1-indexed), e.g. "2,2" = row 2 col B.
    # 120, not 20: a reference may name its own sheet, "Summary information!A5".
    product_id_cell = Column(String(120), nullable=True)
    lot_id_cell = Column(String(120), nullable=True)

    # --- Where the wafer id comes from -------------------------------------
    # Real CP files disagree wildly, so the source is explicit rather than
    # inferred (silently guessing a column is what produced wafer ids like
    # "1.4728" — an electrical value read as an id):
    #   column   -> one wafer id per data row      (东部高科, 祥微)
    #   cell     -> fixed metadata cell            (天狼芯 r7)
    #   label    -> find a label, take the neighbour cell; survives the row
    #               drifting between files         (禾纳 "wafer number")
    #   filename -> extract from the file name via regex (世界先进, 新洁能 —
    #               files whose contents carry no wafer id at all)
    #   single   -> whole file is one wafer, id supplied by the user
    wafer_id_source = Column(String(20), nullable=False, server_default="column")
    wafer_id_cell = Column(String(120), nullable=True)     # "row,col" or "B4"
    wafer_id_label = Column(String(100), nullable=True)    # label text to anchor on
    wafer_id_pattern = Column(String(200), nullable=True)  # regex, group 1 = id

    # Label-anchored variants of the product/lot metadata cells, for files where
    # the metadata block shifts (variable-length Bias sections, etc).
    product_id_label = Column(String(100), nullable=True)
    lot_id_label = Column(String(100), nullable=True)
    # Where the file stamps its test date. Same three ways as the ids above,
    # because every fab puts it somewhere different.
    test_date_label = Column(String(100), nullable=True)
    test_date_cell = Column(String(120), nullable=True)
    test_date_col = Column(Integer, nullable=True)
    # Regexes refining the extracted metadata, same convention as
    # wafer_id_pattern (group 1 wins). 世界先进 writes its LOT ID as
    # "H2XR46.1-01" — the lot plus the wafer suffix — so without stripping the
    # suffix every wafer becomes its own single-wafer lot and lot-level review,
    # Cpk and yield trends all break apart.
    product_id_pattern = Column(String(200), nullable=True)
    lot_id_pattern = Column(String(200), nullable=True)
    # Last-resort extraction from the FILE NAME, tried only when the file's own
    # contents yield nothing. Three 無錫 vendors (天狼芯, 禾纳, 新洁能) record a
    # tester program name inside the file but never the model — that appears
    # only in the file name. Because it is a fallback, vendors whose files do
    # carry the model are under no naming obligation at all.
    product_id_filename_pattern = Column(String(200), nullable=True)
    lot_id_filename_pattern = Column(String(200), nullable=True)

    # Some formats split the header across two rows: one naming the electrical
    # parameters, another naming the id columns (东部高科: r10 ITEM NAME +
    # r14 WAFER ID/BIN/XCORD/YCORD). `header_row` stays the parameter-name row;
    # this is the optional second one. Null when the format uses a single row.
    id_header_row = Column(Integer, nullable=True)
    unit_row = Column(Integer, nullable=True)

    # Worksheet to read: name, or "#n" for a 1-indexed position. Null keeps the
    # legacy behaviour (a sheet called "data", else the first one).
    sheet_selector = Column(String(100), nullable=True)

    # Explicit list of electrical columns. Null = the legacy contiguous scan
    # from `electrical_start_col`. Needed where limit-less columns sit in the
    # middle of the block (东部高科's two PSCAN columns).
    param_cols = Column(JSON, nullable=True)

    # Delimiter for text dumps: "tab", "comma", or null to sniff.
    text_delimiter = Column(String(10), nullable=True)

    # Read every worksheet whose header row matches the chosen one, as one
    # block. 广闳 (無錫, 2026-12) splits its dies into DUT_DATA_PASS and
    # DUT_DATA_FAIL; reading one sheet dropped every failing die and over-stated
    # the yield. Off by default: no existing template reads differently.
    merge_sheets = Column(Boolean, nullable=False, default=False, server_default=sa_false())

    # The 型號 is not in the file at all and is chosen when uploading. 广闳's
    # files name lot and wafer, never the product; 無錫 reads it off the
    # shipping list. Set, an upload through this template must name one — or
    # its lots would all land in "<vendor>_default".
    product_at_upload = Column(Boolean, nullable=False, default=False, server_default=sa_false())
    # AD site (廠區) this template belongs to. The SAME supplier can ship a
    # different CP file format to different sites, so templates are per-site;
    # upload detection only tries the uploader's own templates (no cross-site
    # pollution). Null = unassigned (usable by everyone).
    domain = Column(String(20), index=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    vendor = relationship("Vendor", back_populates="formats")
    shares = relationship("VendorFormatDomain", cascade="all, delete-orphan",
                          back_populates="vendor_format")

    @property
    def shared_domains(self) -> list[str]:
        return sorted(s.domain for s in self.shares)


class VendorFormatDomain(Base):
    """Other 廠區 that may use a template besides its own (`domain`).

    岡山, 徐州 and 無錫 buy from many of the same suppliers, who send all three
    the same file. 徐州 asked that their 新順微 and 晶新微 templates be the
    ones 岡山 uses, and 無錫 that all theirs but 祥瑞微 and 天狼芯 be shared:
    one template kept in one place, rather than three copies that drift. The
    owning site stays in `domain`; these rows only widen who may read, use
    and edit it. See migration 034.
    """
    __tablename__ = "vendor_format_domains"

    id = Column(Integer, primary_key=True, autoincrement=True)
    vendor_format_id = Column(Integer, ForeignKey("vendor_formats.id", ondelete="CASCADE"),
                              nullable=False, index=True)
    domain = Column(String(20), nullable=False, index=True)

    vendor_format = relationship("VendorFormat", back_populates="shares")

    __table_args__ = (
        UniqueConstraint("vendor_format_id", "domain", name="uq_vendor_format_domain"),
    )


class VendorFormatSample(Base):
    """A sample CP file kept alongside the template it was built from.

    Without this the wizard is write-only: after saving, the only way back into
    the preview is to find and upload the same file again — and for the 無錫
    files, whose names arrive mojibake, users cannot reliably find them.
    """
    __tablename__ = "vendor_format_samples"

    id = Column(Integer, primary_key=True, autoincrement=True)
    vendor_format_id = Column(Integer, ForeignKey("vendor_formats.id"),
                              nullable=False, index=True)
    # Name as uploaded, for display; and the sanitised name on disk.
    file_name = Column(String(255), nullable=False)
    stored_name = Column(String(255), nullable=False)
    sheet_selector = Column(String(100))
    uploaded_by = Column(Integer, ForeignKey("users.id"))
    uploaded_at = Column(DateTime, server_default=func.now())


class VendorFormatRevision(Base):
    """One saved version of a template, for history and diffing.

    A template is the thing that decides whether an upload parses at all, so a
    wrong edit is expensive and needs to be traceable and reversible.
    """
    __tablename__ = "vendor_format_revisions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    vendor_format_id = Column(Integer, ForeignKey("vendor_formats.id"),
                              nullable=False, index=True)
    # Full field snapshot after the change; diffs are computed between rows.
    snapshot = Column(JSON, nullable=False)
    action = Column(String(20), nullable=False, default="update")  # create|update
    changed_by = Column(Integer, ForeignKey("users.id"))
    changed_at = Column(DateTime, server_default=func.now())
    note = Column(String(200))
    # The sample that was on screen when the change was made. A field diff is
    # far easier to judge next to the file it came from.
    sample_id = Column(Integer, ForeignKey("vendor_format_samples.id"))
