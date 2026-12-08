import { apiFetch } from './api'
import { downloadBlob } from '@/utils/downloadBlob'

/** A lot offered for comparison. */
export interface CandidateLot {
  lotId: number
  lot: string
  product: string
  vendor: string | null
  date: string | null
  /** False when the date is the upload time because the file carried no stamp. */
  dateIsTestDate: boolean
  waferCount: number
  judgement: string | null
}

export interface TrendPoint {
  lotId: number
  lot: string
  vendor: string | null
  product: string | null
  date: string | null
  dateIsTestDate: boolean
  waferCount: number
  bin1Yield: number | null
  q1Yield: number | null
  /** 強茂: 內規 / QC / PAT (SYL) yields, % — null where the lot has none. */
  q2Yield?: number | null
  q3Yield?: number | null
  patYield?: number | null
  judgement: string | null
}

/** One wafer of the chosen lots: 單片 bin yield trend. */
export interface WaferTrendPoint {
  lotId: number
  lot: string
  wafer: string
  date: string | null
  cpYield: number | null
  bin1Yield: number | null
  q2Yield: number | null
  q3Yield: number | null
  patYield: number | null
  patSyl: 'PASS' | 'FAIL' | null
  patSbl: 'PASS' | 'FAIL' | null
}

export interface BoxPlot {
  lotId: number
  lot: string
  vendor: string | null
  product: string | null
  date: string | null
  n: number
  min: number
  max: number
  q1: number
  median: number
  q3: number
  whiskerLow: number
  whiskerHigh: number
  mean: number
  stdev: number
  outliers: number[]
  outlierCount: number
  lower: number | null
  upper: number | null
  unit: string | null
  /** CP PAT, 內規 and QC lines for this test, in the file's units. */
  patLower?: number | null
  patUpper?: number | null
  inLower?: number | null
  inUpper?: number | null
  qcLower?: number | null
  qcUpper?: number | null
}

export interface SpcPoint {
  waferId: string
  value: number
  isOoc: boolean
  oocReason: string | null
}

/** X-bar control chart over the chosen lots, in test order. */
export interface SpcSeries {
  dataPoints: SpcPoint[]
  labels: { key: string; lot: string; wafer: string; date: string | null }[]
  grandMean: number
  ucl: number
  lcl: number
  sigma2Upper: number
  sigma2Lower: number
}

export interface CrossLotResponse {
  paramName: string
  params: string[]
  /** Distinct products among the chosen lots — more than one means the yields
   *  on the trend are not on the same footing. */
  products: string[]
  trend: TrendPoint[]
  waferTrend?: WaferTrendPoint[]
  boxes: BoxPlot[]
  /** Null until a parameter is chosen, or when fewer than two wafers carry it. */
  spc: SpcSeries | null
}

export async function getCandidateLots(opts: {
  vendor?: string
  product?: string
  fromDate?: string
  toDate?: string
  site?: string
} = {}): Promise<CandidateLot[]> {
  const qs = new URLSearchParams()
  if (opts.vendor) qs.set('vendor', opts.vendor)
  if (opts.product) qs.set('product', opts.product)
  if (opts.fromDate) qs.set('from_date', opts.fromDate)
  if (opts.toDate) qs.set('to_date', opts.toDate)
  if (opts.site) qs.set('site', opts.site)
  const q = qs.toString()
  return apiFetch(`/analytics/cross-lot/lots${q ? `?${q}` : ''}`)
}

export async function getCrossLot(
  lotIds: number[], paramName?: string, boxBy: 'lot' | 'wafer' = 'lot',
): Promise<CrossLotResponse> {
  const qs = new URLSearchParams({ lot_ids: lotIds.join(','), box_by: boxBy })
  if (paramName) qs.set('param_name', paramName)
  return apiFetch(`/analytics/cross-lot?${qs.toString()}`)
}

/** Every die of the chosen lots as CSV, for analysis outside the system. */
export async function downloadRawData(lotIds: number[]): Promise<void> {
  const token = localStorage.getItem('iqc-auth-token')
  const res = await fetch(`/api/analytics/cross-lot/raw?lot_ids=${lotIds.join(',')}`, {
    cache: 'no-store', headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) throw new Error((await res.text().catch(() => '')).slice(0, 200) || `HTTP ${res.status}`)
  const cd = res.headers.get('Content-Disposition') ?? ''
  const star = /filename\*=UTF-8''([^;]+)/i.exec(cd)
  downloadBlob(await res.blob(), star ? decodeURIComponent(star[1]) : 'raw.csv')
}

export interface CrossLotSummary {
  summary: string
  model: string
  lotCount: number
  paramName: string
}

/**
 * Ask the on-premise model to read the comparison currently on screen.
 *
 * Built server-side from the same query the charts use, so the words can never
 * describe a different set of lots than the pictures beside them.
 */
export async function getCrossLotSummary(
  lotIds: number[], paramName: string, lang: string,
): Promise<CrossLotSummary> {
  const qs = new URLSearchParams({
    lot_ids: lotIds.join(','), param_name: paramName, lang,
  })
  return apiFetch(`/analytics/cross-lot/summary?${qs.toString()}`, { method: 'POST' })
}
