from pydantic import BaseModel


class HistoryRow(BaseModel):
    id: int
    productId: int
    date: str
    vendor: str
    product: str
    lotId: str
    wafers: int
    avgYield: str
    status: str
    # True once 執行審核 has been run for this lot (Lot.status == "reviewed").
    # Distinct from `status`, which is the yield-based PASS/WARN/FAIL display.
    reviewed: bool
    # The ruleset version this lot was last judged against. None for a lot
    # judged before the history table existed, or never judged at all.
    ruleVersion: int | None = None
    # Whether this 型號's rules have changed since that verdict. None when it
    # cannot be told. A reminder only — nothing is re-judged.
    rulesChanged: bool | None = None
    # Set when a person has signed this lot off. Batch review skips those, and
    # the list has to say why rather than silently dropping them.
    confirmed: str | None = None
    # AD site (廠區) the lot belongs to; null for legacy/unassigned lots. Surfaced
    # so admins (who see all sites) can tell which site a lot came from.
    domain: str | None = None
    # Re-uploaded with "keep the old version": this lot's version, and whether
    # a newer one has replaced it.
    version: int | None = None
    replaced: bool = False


class HistoryResponse(BaseModel):
    items: list[HistoryRow]
    total: int
    page: int
    pageSize: int
    totalPages: int
