from pydantic import BaseModel


class ReviewExecuteRequest(BaseModel):
    lot_id: int
    params: list[str] | None = None
    # Re-judging a lot someone already signed off withdraws that signature, so
    # it is not something to do by mis-clicking a button. Without this the
    # endpoint refuses with 409 and says what would be undone.
    force: bool = False
    # Why the limits changed. Carried into the judgement history, which is the
    # only place the reason survives.
    reason: str | None = None


class BatchReviewRequest(BaseModel):
    lot_ids: list[int]


class BatchReviewItem(BaseModel):
    lotId: int
    success: bool
    resultCount: int = 0
    error: str | None = None


class BatchReviewResponse(BaseModel):
    reviewed: int
    failed: int
    results: list[BatchReviewItem]


class WaferReviewRow(BaseModel):
    dbId: int
    waferId: str
    dieCount: int
    bin1Yield: float
    # Per-wafer Q yields = the true combined (die-intersection) yield: fraction
    # of dies passing EVERY parameter's limit at that Q level. Not a
    # cross-parameter average (which produced the impossible "Q2 > Q1"). Null
    # until the lot has been (re-)reviewed.
    q1Yield: float | None = None
    q2Yield: float | None = None
    q3Yield: float | None = None
    status: str


class GateOutcome(BaseModel):
    """One vendor acceptance bar and how this lot did against it.

    Reported because the verdict and the number beside it can come from
    different measurements: 祥瑞微's lot reads 100% on the site basis and is
    still held, because its 特規 yield is 40% against a bar of 90%. Without
    this the bar said "異常 · 100.00%" and nothing on the page explained it.
    """
    vendorCode: str | None = None
    level: str
    # None when the product has no limits at that grade, which is why the
    # gate was skipped rather than failed.
    value: float | None = None
    passMin: float
    warnMin: float
    verdict: str | None = None


class LotReviewSummary(BaseModel):
    lotId: str
    vendor: str
    product: str
    # AD site (廠區) the lot belongs to; null for legacy/unassigned lots.
    domain: str | None = None
    waferCount: int
    avgYield: float
    totalDies: int
    q1Compliance: str
    q2Compliance: str
    # 徐州 judges on 特規 (Q3) alongside CP and TMTT. The yield behind it has
    # been computed and stored all along; it just had nowhere to surface.
    q3Compliance: str = "N/A"
    wafers: list[WaferReviewRow]

    # What the system worked out from the site's thresholds, and the yield it
    # judged on. Advisory — a person has the last word.
    judgement: str | None = None
    judgedYield: float | None = None
    # True once 執行審核 has run. Until then the judgement above is computed on
    # the fly and the Q columns have nothing to show.
    reviewed: bool = False
    # How many review rules this product has. Zero is the ordinary state for a
    # vendor still being brought in — 徐州's XSW / JXW / JSX were imported as
    # training samples before anyone wrote limits for them — and it is why the
    # Q columns read N/A. Said once and plainly, because three N/A cards each
    # carrying an "if you have set rules, press…" sentence reads as a fault.
    ruleCount: int = 0
    # The ruleset version this lot stands judged on, and whether this 型號's
    # rules have changed since. A judgement is stored, not recomputed, so new
    # rules reach it only on the next review — and nothing used to say so.
    # None when it cannot be told; the screen then says nothing.
    ruleVersion: int | None = None
    rulesChanged: bool | None = None
    # Vendor bars in force for this lot, each with the yield it was measured
    # on. Empty when the site has none.
    gates: list[GateOutcome] = []
    passMin: float | None = None
    warnMin: float | None = None
    # The grade the verdict was read at. Not always the one the site
    # configured: a lot with no limits at that grade falls back to CP, and the
    # page has to say so rather than label a CP figure as 特規.
    basis: str | None = None
    basisFellBack: bool = False
    # The CP-level yield, always, whatever grade the verdict was read at. It is
    # the figure everyone knows a lot by, so a lot judged on 特規 still has to
    # show it — without it the page would answer "how did this lot do on CP?"
    # only by making the reader average the per-wafer column themselves.
    cpYield: float | None = None
    # The decision a person recorded, kept apart so a re-review never
    # overwrites it.
    confirmedJudgement: str | None = None
    confirmedBy: str | None = None
    confirmedAt: str | None = None
    confirmNote: str | None = None


class JudgementHistoryRow(BaseModel):
    at: str
    judgement: str | None = None
    judgedYield: float | None = None
    ruleVersion: int | None = None
    passMin: float | None = None
    warnMin: float | None = None
    basis: str | None = None
    by: str | None = None
    note: str | None = None


class ConfirmJudgementRequest(BaseModel):
    lot_id: int
    # PASS / WARN / HOLD, or null to withdraw a confirmation.
    judgement: str | None = None
    note: str | None = None


class ThresholdResponse(BaseModel):
    domain: str | None = None
    passMin: float
    warnMin: float
    basis: str
    # Set together on a per-vendor gate (徐州 hold 捷捷微 to 特規 ≥ 97%); both
    # null on a site's own PASS/WARN/HOLD row.
    vendorCode: str | None = None
    level: str | None = None


class ThresholdUpdate(BaseModel):
    domain: str | None = None
    passMin: float
    warnMin: float
    basis: str = "q1"
    vendorCode: str | None = None
    level: str | None = None


class ThresholdDelete(BaseModel):
    domain: str | None = None
    vendorCode: str | None = None
    level: str | None = None


class ElectricalParam(BaseModel):
    param: str
    avg: str
    stdev: str
    min: str
    max: str
    maxWarning: bool = False
    # Per-electrical-item yields (%). None when no rule is defined for that Q
    # level. Shown per-item so a drifting parameter can be pinpointed instead of
    # hidden inside a cross-parameter combined yield.
    q1Yield: float | None = None
    q2Yield: float | None = None
    q3Yield: float | None = None
    # 5% / 95% percentiles; null on a review run before migration 036.
    p05: str | None = None
    p95: str | None = None


class WaferDetail(BaseModel):
    waferId: str
    lotId: str
    totalDies: int
    bin1Pass: int
    bin1Yield: float
    failCount: int
    # Dies in the product's edge bins, and the die count yields are taken over
    # (CP 總Die數 - edge). Null when the product sets neither.
    edgeDie: int | None = None
    yieldBase: int | None = None
    electricalParams: list[ElectricalParam]


class MatrixCell(BaseModel):
    # One electrical item's yields for one wafer. None = no rule for that Q level.
    q1: float | None = None
    q2: float | None = None
    q3: float | None = None
    # What was actually measured. A yield without the readings behind it can be
    # read but not checked: 99.43% against a limit says nothing about whether
    # the parts sit comfortably inside it or hard against one edge.
    avg: float | None = None
    minVal: float | None = None
    maxVal: float | None = None
    stdev: float | None = None
    p05: float | None = None
    p95: float | None = None


class MatrixWaferRow(BaseModel):
    waferId: str
    bin1Yield: float
    cells: list[MatrixCell]  # aligned index-for-index with ReviewMatrix.params


class ParamLimits(BaseModel):
    """The limits one parameter was judged against, and where they came from.

    A column reading 39% tells nobody whether the parts drifted or the limit is
    wrong. 無錫's IDSS_Post_H is the case in point: the rule on file says ±400,
    the CP file says ±800, and over half the parts sit between the two. The
    number alone cannot distinguish "these are bad" from "this limit is not the
    one the supplier tests to".
    """
    param: str
    q1Lower: float | None = None
    q1Upper: float | None = None
    q2Lower: float | None = None
    q2Upper: float | None = None
    q3Lower: float | None = None
    q3Upper: float | None = None
    # "rule" — the site's own 審核規則; "file" — the limits the CP file prints
    # for itself, used for CP when no rule exists.
    q1Source: str | None = None
    # What the CP file states, always, so a rule that differs from it is
    # visible as a difference rather than having to be looked up elsewhere.
    fileLower: float | None = None
    fileUpper: float | None = None
    unit: str | None = None


class ReviewMatrix(BaseModel):
    # Per-electrical-item yield matrix (每片 × 每參數 × Q1/Q2/Q3), no combined
    # yield — the layout the 徐州 spec asks for, so a drifting item is pinpointed.
    params: list[str]
    wafers: list[MatrixWaferRow]
    # Aligned index-for-index with `params`.
    limits: list[ParamLimits] = []
