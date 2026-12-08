import { apiFetch } from './api'

export interface HistoryRow {
  id: number
  productId: number
  date: string
  vendor: string
  product: string
  lotId: string
  wafers: number
  avgYield: string
  status: string
  /** True once 執行審核 has been run for this lot. */
  reviewed: boolean
  /** The ruleset version this lot's current verdict was measured against. */
  ruleVersion?: number | null
  /** This 型號's rules changed since that verdict. */
  rulesChanged?: boolean | null
  /** The verdict a person signed off, if any. Batch review skips these. */
  confirmed?: string | null
  /** AD site (廠區) the lot belongs to; null for legacy/unassigned lots. */
  domain?: string | null
  /** Re-uploaded keeping the old data: this lot's version, and whether a newer one replaced it. */
  version?: number | null
  replaced?: boolean
}

/** "H2XR47", "H2XR47 v2", "H2XR47 v1 (舊版)" — the lot number plus its version, when it has one. */
export function lotCode(row: Pick<HistoryRow, 'lotId' | 'version' | 'replaced'>, oldLabel = '舊版'): string {
  const v = row.version && row.version > 1 ? ` v${row.version}` : row.replaced ? ' v1' : ''
  return `${row.lotId}${v}${row.replaced ? ` (${oldLabel})` : ''}`
}

export interface HistoryResponse {
  items: HistoryRow[]
  total: number
  page: number
  pageSize: number
  totalPages: number
}

/** The 廠商 → 型號 → 批號 selection driving the cascading filters. */
export interface LotFilter {
  vendor: string
  product: string
  lot: string
  /** PASS / WARN / HOLD, or NONE for lots not judged yet. */
  judgement: string
}

export interface LotFilterOptions {
  vendors: { code: string; name: string }[]
  products: string[]
  /** Display names keyed by product code, for the ones that have one. */
  productLabels?: Record<string, string>
  lots: string[]
  /** Only the verdicts actually present, so the select never empties the table. */
  judgements: string[]
}

/**
 * Options for each filter level, already narrowed by the levels above and
 * scoped to the caller's site. One call rather than three: the lists are small,
 * and staggered responses made the selects refill one after another.
 */
export async function getLotFilterOptions(params: {
  vendor?: string
  product?: string
  site?: string
}): Promise<LotFilterOptions> {
  const qs = new URLSearchParams()
  if (params.vendor) qs.set('vendor', params.vendor)
  if (params.product) qs.set('product', params.product)
  if (params.site) qs.set('site', params.site)
  const q = qs.toString()
  return apiFetch(`/lots/filter-options${q ? `?${q}` : ''}`)
}

export async function getHistory(params?: {
  vendor?: string
  product?: string
  lot?: string
  judgement?: string
  status?: string
  search?: string
  site?: string
  fromDate?: string
  toDate?: string
  page?: number
  pageSize?: number
}): Promise<HistoryResponse> {
  const searchParams = new URLSearchParams()
  if (params?.vendor) searchParams.set('vendor', params.vendor)
  if (params?.product) searchParams.set('product', params.product)
  if (params?.lot) searchParams.set('lot', params.lot)
  if (params?.judgement) searchParams.set('judgement', params.judgement)
  if (params?.status) searchParams.set('status', params.status)
  if (params?.search) searchParams.set('search', params.search)
  if (params?.site) searchParams.set('site', params.site)
  if (params?.fromDate) searchParams.set('from_date', params.fromDate)
  if (params?.toDate) searchParams.set('to_date', params.toDate)
  if (params?.page) searchParams.set('page', String(params.page))
  if (params?.pageSize) searchParams.set('page_size', String(params.pageSize))
  const qs = searchParams.toString()
  return apiFetch(`/lots${qs ? `?${qs}` : ''}`)
}
