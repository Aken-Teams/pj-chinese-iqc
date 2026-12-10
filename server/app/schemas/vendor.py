from typing import Literal

from pydantic import BaseModel, field_validator


class VendorCreate(BaseModel):
    code: str
    name: str


class VendorUpdate(BaseModel):
    """A vendor's display name, and nothing else.

    The code is the key everything else is filed under — products, templates,
    the sheets that arrive named after it — so it is not editable here. The
    name is what people read, and XSW / JXW / JSX arrived with their codes
    standing in for it while 徐州 confirmed the Chinese ones.
    """
    name: str


class VendorResponse(BaseModel):
    id: int
    name: str
    code: str
    # AD sites (廠區) this vendor is visible to; empty = unassigned (all sites).
    domains: list[str] = []
    # Set on create when the code already existed in another site and this site
    # was linked to that vendor rather than a new one made.
    linkedExisting: bool = False
    # Template coverage, so the vendor list can show a vendor that cannot
    # actually receive an upload. Three vendors sat in that state unnoticed
    # because the gap only surfaced as a failed upload.
    formatCount: int = 0
    # Sites that have at least one template. "" stands for an unassigned
    # template, which every site may use.
    formatDomains: list[str] = []
    # With a search: the caller's templates whose name or sample file matched.
    matchedTemplates: list[dict] = []
    # Every 廠區 the vendor is shared with (vendor_domains).
    linkedSites: list[str] = []
    # Sites with a template THIS caller can actually use — formatDomains
    # filtered the same way the upload path filters templates. This is what the
    # list badges show: the old badges came from `domains`, which records who
    # created the vendor rather than what is inside it, so a vendor could be
    # badged 台灣 while holding nothing, and badged nothing while holding
    # templates for two sites. A site user sees only their own sites here, so
    # the badges reveal no more than the templates already do.
    templateSites: list[str] = []
    # 廠區 where the vendor is switched off (no new uploads; all data kept).
    disabledSites: list[str] = []

    class Config:
        from_attributes = True


WaferIdSource = Literal["column", "cell", "label", "filename", "single", "sheet"]


class _LayoutExtras(BaseModel):
    """Layout descriptors added after the 2026-08 vendor-file survey.

    All optional, so a template written against the original column-only model
    keeps working unchanged. See app/models/vendor.py for what each one means
    and which real vendor format forced it.
    """
    id_header_row: int | None = None
    unit_row: int | None = None
    sheet_selector: str | None = None
    param_cols: list[int] | None = None
    text_delimiter: str | None = None
    merge_sheets: bool = False
    product_at_upload: bool = False

    wafer_id_source: WaferIdSource = "column"
    wafer_id_cell: str | None = None
    wafer_id_label: str | None = None
    wafer_id_pattern: str | None = None

    product_id_label: str | None = None
    lot_id_label: str | None = None
    product_id_pattern: str | None = None
    lot_id_pattern: str | None = None
    product_id_filename_pattern: str | None = None
    lot_id_filename_pattern: str | None = None

    @field_validator("wafer_id_pattern", "product_id_pattern", "lot_id_pattern",
                     "product_id_filename_pattern", "lot_id_filename_pattern")
    @classmethod
    def _pattern_must_compile(cls, v: str | None) -> str | None:
        """Reject a bad regex here rather than at parse time, where it would
        silently fall back to the raw value for every wafer in the lot."""
        if v:
            import re
            try:
                re.compile(v)
            except re.error as exc:
                raise ValueError(f"invalid regular expression: {exc}") from exc
        return v


class VendorFormatCreate(_LayoutExtras):
    format_name: str
    header_row: int
    data_start_row: int
    # Null when the file has no limit rows at all (广闳: header, then dies).
    # The parser already reads such a file; only these schemas refused it, and
    # the response schema refusing one row emptied the whole template list.
    lower_limit_row: int | None = None
    upper_limit_row: int | None = None
    electrical_start_col: int
    bin_col: int
    pass_rule: str | None = None
    pass_col: int | None = None
    pass_value: str | None = None
    # Optional since the survey: only two of six real formats carry a per-row
    # wafer id column. Required when wafer_id_source is "column".
    wafer_id_col: int | None = None
    x_coord_col: int | None = None
    y_coord_col: int | None = None
    product_id_col: int | None = None
    lot_id_col: int | None = None
    fixed_die_count: int | None = None
    product_id_cell: str | None = None
    lot_id_cell: str | None = None


class VendorFormatUpdate(_LayoutExtras):
    format_name: str | None = None
    # Which 廠區 may use this template. Settable here because it was previously
    # fixed at creation with no way to change it: 東部高科 supply both 徐州 and
    # 無錫, their shared template was filed under 徐州, and 無錫's only recourse
    # was to delete and rebuild it. Send null for "every site".
    domain: str | None = None
    # Other 廠區 that may also use it (migration 034). The full list each time:
    # sending ["PJXZ"] shares with 徐州 and stops sharing with anyone else.
    shared_domains: list[str] | None = None
    # Move the template to another vendor: one built under the wrong supplier
    # (same tester format, picked from the wrong row) reads that supplier's
    # files as someone else's.
    vendor_id: int | None = None
    header_row: int | None = None
    data_start_row: int | None = None
    lower_limit_row: int | None = None
    upper_limit_row: int | None = None
    electrical_start_col: int | None = None
    wafer_id_col: int | None = None
    bin_col: int | None = None
    pass_rule: str | None = None
    pass_col: int | None = None
    pass_value: str | None = None
    x_coord_col: int | None = None
    y_coord_col: int | None = None
    product_id_col: int | None = None
    lot_id_col: int | None = None
    fixed_die_count: int | None = None
    product_id_cell: str | None = None
    lot_id_cell: str | None = None


class VendorFormatResponse(_LayoutExtras):
    id: int
    format_name: str | None
    header_row: int
    data_start_row: int
    lower_limit_row: int | None = None      # see VendorFormatCreate
    upper_limit_row: int | None = None
    electrical_start_col: int
    wafer_id_col: int | None
    bin_col: int
    pass_rule: str | None = None
    pass_col: int | None = None
    pass_value: str | None = None
    x_coord_col: int | None
    y_coord_col: int | None
    product_id_col: int | None
    lot_id_col: int | None
    fixed_die_count: int | None
    product_id_cell: str | None
    lot_id_cell: str | None
    # AD site (廠區) this template belongs to; null = unassigned (all sites).
    domain: str | None = None
    # Other 廠區 it is shared with; they may use and edit it too.
    shared_domains: list[str] = []
    # How many saved versions exist. 0 means the template predates history.
    version: int = 0
    # Newest sample kept for this template, for the download action.
    sampleToken: str | None = None
    sampleName: str | None = None
    # Re-reading that sample with this template: ok / suspect / broken /
    # unchecked, plus a short reason key and the numbers behind it. A template
    # is otherwise only exercised at upload time, by which point a bad reading
    # looks like a problem with the file.
    health: str = "unchecked"
    # What the template's settings leave unanswered (lot, 型號, wafer ...).
    gaps: list[dict] = []
    healthReason: str | None = None
    healthDetail: dict | None = None

    class Config:
        from_attributes = True


class ProductDisplayNameUpdate(BaseModel):
    """Rename a product on screen. Empty or null goes back to the code."""
    display_name: str | None = None


class ProductVendorUpdate(BaseModel):
    """Move a 型號 to the vendor it really comes from.

    A file read with the wrong vendor's template files its 型號 under that
    vendor (無錫's LV-WMP0007A, a 大中 part, landed under 世界先进 on
    2026-11-25). Until now nothing could move it, the product could not be
    deleted while it had lots, and the right vendor's uploads were refused
    with "this 型號 belongs to another vendor"."""
    vendor_id: int


class ProductDomainUpdate(BaseModel):
    """Move a product between 廠區. Null means every site.

    Products get their 廠區 at creation — from the uploader's site, or from
    whoever ran the rules import — and until now nothing could change it. A
    product created by an admin with no site of their own came out NULL, which
    is not "shared": scope_products_by_domain matches on equality, so a NULL
    product is invisible to every site user and only an admin can see it. 無錫's
    PJ0074N600F1R3 and its 16 rules were sitting in exactly that state.
    """
    domain: str | None = None


class ProductCreate(BaseModel):
    """A 型號 created by hand, rather than by a CP upload or a rules import.

    Until now the only ways to get a product into the system were to upload a
    CP file for it or to import a rules sheet that names it. So a 型號 whose
    limits are known before its first delivery could not be entered at all —
    which is what 徐州 ran into, and why they asked for the limits screen to
    stop depending on Excel.

    `domain` is the 廠區 the product belongs to. It is deliberately not
    optional for an administrator: a product created with no site is invisible
    to every site user (scope_products_by_domain matches on equality), which is
    how 無錫's PJ0074N600F1R3 and its 16 rules ended up stranded. See
    ProductDomainUpdate for the clean-up that cost.
    """
    product_code: str
    vendor_id: int
    domain: str | None = None


class ProductResponse(BaseModel):
    id: int
    product_code: str
    # The name to show, when someone has given one. The code stays the key.
    display_name: str | None = None
    vendor_id: int
    vendor_code: str
    vendor_name: str
    # AD site (廠區) the product belongs to; null for legacy/unassigned.
    domain: str | None = None
