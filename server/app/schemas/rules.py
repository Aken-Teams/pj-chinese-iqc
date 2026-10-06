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
    # Enriched fields (populated when listing across products)
    product_code: str | None = None
    vendor_code: str | None = None
    # AD site (廠區) of the owning product; null for legacy/unassigned.
    domain: str | None = None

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
    external_code: str = ""
    product_id: int | None = None
    vendor_code: str
    param_name_excel: str
    param_name_matched: str | None = None
    match_confidence: float = 0.0
    q1_lower: float | None = None
    q1_upper: float | None = None
    q2_lower: float | None = None
    q2_upper: float | None = None
    q3_lower: float | None = None
    q3_upper: float | None = None
    # Importable: ready | update_existing | auto_create | new_param |
    # no_param_match.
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
    # What the preview decided about this row. Sent back so the server can
    # refuse what the preview refused, instead of trusting the client to have
    # filtered it.
    status: str | None = None
    param_name: str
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
