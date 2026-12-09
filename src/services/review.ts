import { apiFetch } from './api'

export interface WaferRow {
  dbId: number
  waferId: string
  dieCount: number
  bin1Yield: number
  // Q yields are null when the product has no rule for that Q level
  // (distinct from 0 which means "rule exists but no dies pass").
  q1Yield: number | null
  q2Yield: number | null
  q3Yield: number | null
  status: 'PASS' | 'WARN' | 'FAIL'
}

/** One vendor bar and how the lot did against it. The verdict and the number
 *  beside it can come from different measurements — a lot at 100% on the site
 *  basis is still held when its 特規 yield is 57% against a bar of 90% — so
 *  the page needs the gate's own reading to explain itself. */
export interface GateOutcome {
  vendorCode?: string | null
  level: string
  /** null when the product has no limits at that grade, so the bar was skipped. */
  value?: number | null
  passMin: number
  warnMin: number
  verdict?: string | null
}

export interface LotReviewSummary {
  lotId: string
  vendor: string
  product: string
  /** AD site (廠區) the lot belongs to; null for legacy/unassigned lots. */
  domain?: string | null
  waferCount: number
  avgYield: number
  totalDies: number
  q1Compliance: string
  q2Compliance: string
  /** 特規. 徐州 judges on this alongside CP and TMTT. */
  q3Compliance: string
  wafers: WaferRow[]

  /** What the system worked out from the site's thresholds — advisory. */
  judgement?: string | null
  judgedYield?: number | null
  /** True once 執行審核 has run; until then the verdict is a live reading. */
  reviewed?: boolean
  /** Review rules on this product. Zero means there is nothing to judge against. */
  ruleCount?: number
  /** The ruleset version this lot stands judged on. */
  ruleVersion?: number | null
  /** Whether this 型號's rules changed since that verdict. A reminder only:
   *  nothing is re-judged until someone presses 重新審核. */
  rulesChanged?: boolean | null
  /** Vendor acceptance bars in force for this lot, each with what it read. */
  gates?: GateOutcome[]
  passMin?: number | null
  warnMin?: number | null
  /** The grade the figure beside the verdict was read at. */
  basis?: string | null
  /** True when the site's chosen grade had nothing to read for this lot. */
  basisFellBack?: boolean
  /** The CP-level yield, whatever grade the verdict was read at. */
  cpYield?: number | null
  /** What a person decided. Separate, so a re-review never overwrites it. */
  confirmedJudgement?: string | null
  confirmedBy?: string | null
  confirmedAt?: string | null
  confirmNote?: string | null
}

export interface ReviewThreshold {
  domain: string | null
  passMin: number
  warnMin: number
  basis: string
  /** Set together on a per-vendor gate; both null on a site's own row. */
  vendorCode?: string | null
  level?: string | null
}

export async function getThresholds(): Promise<ReviewThreshold[]> {
  return apiFetch('/review/thresholds')
}

export async function updateThreshold(t: ReviewThreshold): Promise<ReviewThreshold> {
  return apiFetch('/review/thresholds', {
    method: 'PUT',
    body: JSON.stringify(t),
  })
}

/** Remove a per-vendor gate. A site's own row cannot be deleted. */
export async function deleteThreshold(
  t: Pick<ReviewThreshold, 'domain' | 'vendorCode' | 'level'>,
): Promise<void> {
  return apiFetch('/review/thresholds', {
    method: 'DELETE',
    body: JSON.stringify(t),
  })
}

/** Record a person's decision on a lot. `judgement: null` withdraws it. */
export async function confirmJudgement(
  lotId: number, judgement: string | null, note?: string,
): Promise<{ confirmedJudgement: string | null; confirmedBy: string; confirmedAt: string | null }> {
  return apiFetch('/review/confirm', {
    method: 'POST',
    body: JSON.stringify({ lot_id: lotId, judgement, note: note ?? null }),
  })
}

export interface ElectricalParam {
  param: string
  avg: string
  stdev: string
  min: string
  max: string
  maxWarning: boolean
  // Per-electrical-item yields (%). null when no rule for that Q level.
  q1Yield: number | null
  q2Yield: number | null
  q3Yield: number | null
  /** 5% / 95% percentiles; null until the lot is reviewed again. */
  p05?: string | null
  p95?: string | null
}

export interface WaferDetail {
  waferId: string
  lotId: string
  totalDies: number
  bin1Pass: number
  bin1Yield: number
  failCount: number
  /** Dies in the product's edge bins, and the count yields are taken over. */
  edgeDie?: number | null
  yieldBase?: number | null
  electricalParams: ElectricalParam[]
}

export interface MatrixCell {
  /** What was measured, so a yield can be checked rather than only read. */
  avg?: number | null
  minVal?: number | null
  maxVal?: number | null
  stdev?: number | null
  q1: number | null
  q2: number | null
  q3: number | null
}

export interface MatrixWaferRow {
  waferId: string
  bin1Yield: number
  cells: MatrixCell[] // aligned index-for-index with ReviewMatrix.params
}

/** The limits one column was judged against, and where they came from. */
export interface ParamLimits {
  param: string
  q1Lower?: number | null
  q1Upper?: number | null
  q2Lower?: number | null
  q2Upper?: number | null
  q3Lower?: number | null
  q3Upper?: number | null
  /** 'rule' — the site's own 審核規則; 'file' — the CP file's own limits. */
  q1Source?: string | null
  /** What the CP file states, whichever was used, so a rule that differs from
   *  it can be seen to differ. */
  fileLower?: number | null
  fileUpper?: number | null
  unit?: string | null
}

export interface ReviewMatrix {
  params: string[]
  wafers: MatrixWaferRow[]
  /** Aligned index-for-index with `params`. */
  limits?: ParamLimits[]
}

export interface ExecuteReviewResult {
  success: boolean
  resultCount: number
  judgement?: string | null
  judgedYield?: number | null
  /** The verdict this run withdrew, when it re-judged a confirmed lot. */
  withdrewConfirmation?: string | null
}

/** The 409 body when a confirmed lot would be re-judged without `force`. */
export interface ConfirmedRejudge {
  code: 'confirmed_lot_rejudge'
  confirmedJudgement: string
  confirmedAt: string | null
  message: string
}

/**
 * Run the review. `force` is required for a lot someone has already confirmed —
 * without it the server refuses with 409 and says whose sign-off would go, so
 * the page can ask before undoing it rather than after.
 */
export async function executeReview(
  lotId: number,
  opts: { params?: string[]; force?: boolean; reason?: string } = {},
): Promise<ExecuteReviewResult> {
  return apiFetch('/review/execute', {
    method: 'POST',
    body: JSON.stringify({
      lot_id: lotId,
      params: opts.params || null,
      force: opts.force ?? false,
      reason: opts.reason || null,
    }),
  })
}

/** One entry in a lot's judgement history, newest first. */
export interface JudgementHistoryRow {
  at: string
  judgement: string | null
  judgedYield: number | null
  /** The site's ruleset version this verdict was measured against. */
  ruleVersion: number | null
  passMin: number | null
  warnMin: number | null
  basis: string | null
  by: string | null
  note: string | null
}

export async function getJudgementHistory(lotId: number): Promise<JudgementHistoryRow[]> {
  return apiFetch(`/review/history/${lotId}`)
}

export interface BatchReviewResult {
  reviewed: number
  failed: number
  results: { lotId: number; success: boolean; resultCount: number; error: string | null }[]
}

export async function executeBatchReview(lotIds: number[]): Promise<BatchReviewResult> {
  return apiFetch('/review/execute-batch', {
    method: 'POST',
    body: JSON.stringify({ lot_ids: lotIds }),
  })
}

export async function getLotResults(lotId: number): Promise<LotReviewSummary> {
  return apiFetch(`/review/results/${lotId}`)
}

export async function getWaferDetail(lotId: number, waferId: string): Promise<WaferDetail> {
  return apiFetch(`/review/results/${lotId}/wafer/${waferId}`)
}

export async function getReviewMatrix(lotId: number): Promise<ReviewMatrix> {
  return apiFetch(`/review/matrix/${lotId}`)
}

export interface GroupYield { param: string; q2Yield: number | null; q3Yield: number | null }
export interface GroupResult {
  groupId: number
  name: string
  q2Yield: number | null
  q3Yield: number | null
  /** This finished product's own 允收良率 (VBA); else the chip's. */
  acceptYield?: number | null
  verdict: 'PASS' | 'FAIL' | null
  params: GroupYield[]
  wafers: { waferId: string; q2Yield: number | null; q3Yield: number | null }[]
}
export interface GroupResults { groups: GroupResult[]; acceptYield: number | null }

/** 內規 / QC yield per 成品群組 (empty for products without groups). */
export async function getGroupResults(lotId: number): Promise<GroupResults> {
  return apiFetch(`/review/groups/${lotId}`)
}
