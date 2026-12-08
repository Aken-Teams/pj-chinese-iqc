from __future__ import annotations

from pydantic import BaseModel


# ---------------------------------------------------------------------------
# CRUD schemas
# ---------------------------------------------------------------------------

class ReviewRuleCreate(BaseModel):
    product_id: int
    param_name: str
    q1_lower: float | None = None
    q1_upper: float | None = None
    q2_lower: float | None = None
    q2_upper: float | None = None
    q3_lower: float | None = None
    q3_upper: float | None = None


class ReviewRuleUpdate(BaseModel):
    param_name: str | None = None
    q1_lower: float | None = None
    q1_upper: float | None = None
    q2_lower: float | None = None
    q2_upper: float | None = None
    q3_lower: float | None = None
    q3_upper: float | None = None


class ReviewRuleResponse(BaseModel):
    id: int
    product_id: int
    param_name: str
    q1_lower: float | None
    q1_upper: float | None
    q2_lower: float | None
    q2_upper: float | None
    q3_lower: float | None
    q3_upper: float | None
    # 成品群組 (migration 035): null = the product's own rules.
    group_id: int | None = None
    group_name: str | None = None
    # Multiply the reading by this before judging; null = 1.
    scale: float | None = None
    # Enriched fields (populated when listing across products)
    product_code: str | None = None
    vendor_code: str | None = None
    # AD site (廠區) of the owning product; null for legacy/unassigned.
    domain: str | None = None
    # False when no CP file for this product has ever reported this parameter,
    # so the limit is stored but has never been — and cannot yet be — checked.
    # Normal while a spec arrives before the first delivery; a standing problem
    # if the data is already here and the name is simply wrong.
    measured: bool = True
    # When unmeasured, what to do about it. A rule whose correct-named twin
    # already carries limits is a leftover to remove; one with no twin holds
    # the only copy and has to be renamed instead. Opposite fixes, so the list
    # has to say which.
    duplicate_of: str | None = None
    suggested_name: str | None = None
    # Why it is unmeasured: "heading" (the name is a datasheet column heading
    # no CP file reports), "duplicate" (a correctly-named rule already carries
    # these limits), "mismatch" (the name is simply not one of this product's
    # tests). Null when measured.
    pending_kind: str | None = None

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# Import schemas
# ---------------------------------------------------------------------------

class RulePreviewRow(BaseModel):
    product_code: str
    # 強茂型號 and 晶片型號 as the sheet carries them. Returned so the confirm
    # step can record both on the product — a sheet keyed on either resolves
    # next time without the operator supplying the mapping again.
    product_code_pjxz: str = ""
    # Every package code the chip is sold under on this sheet: this row's, and
    # those of the variant rows merged beneath it.
    package_codes: list[str] = []
    external_code: str = ""
    product_id: int | None = None
    vendor_code: str
    param_name_excel: str
    param_name_matched: str | None = None
    match_confidence: float = 0.0
    # An existing rule under a name no CP file reports that means this same
    # column. It is renamed rather than duplicated — the CP file is the
    # authority on what a test is called.
    rename_from: str | None = None
    q1_lower: float | None = None
    q1_upper: float | None = None
    q2_lower: float | None = None
    q2_upper: float | None = None
    q3_lower: float | None = None
    q3_upper: float | None = None
    # The rule this row lands on, as it stands, or null when there is none.
    current: dict[str, float | None] | None = None
    # The limits this row would change: the cells the sheet fills that differ
    # from what is on file. A blank cell changes nothing.
    changed_fields: list[str] = []
    # new | update | same — "same" is a row with nothing to change.
    change: str = "new"
    # Importable: ready | update_existing | auto_create | new_param |
    # new_param_heading (imported, but the name is a datasheet heading no CP
    # file will ever report, so it needs renaming once data arrives).
    # Blocked: no_vendor (unknown vendor), no_product_id (the sheet's model or
    # package code resolves to no product here), no_cp_param (a datasheet
    # heading the product has no test for — importing it would create a limit
    # no CP file can ever report).
    status: str


class RulesImportPreview(BaseModel):
    file_path: str
    sheets_parsed: list[str]
    total_rules: int
    ready_count: int
    warning_count: int
    rules: list[RulePreviewRow]


class RuleImportItem(BaseModel):
    # If product_id is null, the backend will look up or auto-create the
    # product using vendor_code + product_code.
    product_id: int | None = None
    vendor_code: str | None = None
    product_code: str | None = None
    # The vendor's public model number, recorded on the product so a later
    # sheet keyed only on it can be resolved.
    external_code: str | None = None
    # 徐州's own code for the packaged part, recorded for the same reason. The
    # more precise of the two: one model number can cover several packages and
    # they do not share limits.
    product_code_pjxz: str | None = None
    # All of them, so the product records every name a later sheet may use.
    package_codes: list[str] | None = None
    # What the preview decided about this row. Sent back so the server can
    # refuse what the preview refused, instead of trusting the client to have
    # filtered it.
    status: str | None = None
    param_name: str
    # The column heading as the sheet wrote it. When it differs from
    # `param_name` a person has said which test the heading means, and that
    # answer is recorded so the next import of the same sheet needs no one.
    param_name_excel: str | None = None
    # The stale name to rename, if the preview found one.
    rename_from: str | None = None
    q1_lower: float | None = None
    q1_upper: float | None = None
    q2_lower: float | None = None
    q2_upper: float | None = None
    q3_lower: float | None = None
    q3_upper: float | None = None


class RulesImportConfirmRequest(BaseModel):
    file_path: str
    rules: list[RuleImportItem]
    # Recorded on the revision so a ruleset can be traced to the sheet it came
    # from. The temp path in file_path is meaningless to a reader.
    file_name: str | None = None
    note: str | None = None
    # Which 廠區 these products belong to. Required of an admin, who has no
    # site of their own; ignored for a site user, who gets their own.
    site: str | None = None


class RulesImportResult(BaseModel):
    success: bool = True
    created: int = 0
    updated: int = 0
    skipped: int = 0
    products_created: int = 0
