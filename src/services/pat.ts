import { apiFetch } from './api'
import { downloadBlob } from '@/utils/downloadBlob'

/** 強茂 PAT / SYL / SBL (三廠整合 phase 4) and the yield report (phase 5). */

export interface PatSettings {
  domain: string
  enabled: boolean
  minLots: number
  minWafers: number
  patSigma: number
  limitSigma: number
}

export interface PatLimit { lower: number; upper: number; category: string; n: number }

export interface PatVersion {
  id: number
  version: number
  calculatedAt: string | null
  trigger: 'auto' | 'manual' | null
  lots: number
  wafers: number
  lotIds: number[]
  lotCodes?: string[]
  limits: Record<string, PatLimit>
  syl: number | null
  sbl: Record<string, number | null>
  settings: Partial<PatSettings>
}

export interface ProductPat {
  productCode: string
  settings: PatSettings
  pending: { lots: number; wafers: number; lotCodes: string[] }
  versions: PatVersion[]
}

export interface PatWafer {
  waferId: string
  goodDie: number
  patFail: number
  yield: number
  syl: 'PASS' | 'FAIL'
  sbl: 'PASS' | 'FAIL'
  categories: Record<string, number>
}

export type LotPat =
  | { status: 'off' | 'not_run' }
  | { status: 'waiting'; lots: number; wafers: number; needLots: number; needWafers: number }
  | { status: 'judged'; version: number; syl: 'PASS' | 'FAIL'; sbl: 'PASS' | 'FAIL'
      verdict: 'PASS' | 'FAIL'; sylLimit: number | null; sblLimit: Record<string, number | null>
      wafers: PatWafer[] }

const q = (site: string) => (site ? `?site=${encodeURIComponent(site)}` : '')

export const getPatSettings = (site = ''): Promise<PatSettings> => apiFetch(`/pat/settings${q(site)}`)

export const savePatSettings = (s: Omit<PatSettings, 'domain'> & { site?: string }): Promise<PatSettings> =>
  apiFetch('/pat/settings', { method: 'PUT', body: JSON.stringify(s) })

export const getProductPat = (productId: number): Promise<ProductPat> => apiFetch(`/pat/product/${productId}`)

export const recalculatePat = (productId: number): Promise<PatVersion> =>
  apiFetch(`/pat/product/${productId}/recalculate`, { method: 'POST' })

export const getLotPat = (lotId: number): Promise<LotPat> => apiFetch(`/pat/lot/${lotId}`)

/** Download 「<lot>批良率結果.xlsx」: CP Yield / CP ELEC Summary / Yield Result. */
export async function downloadYieldReport(lotId: number): Promise<void> {
  const token = localStorage.getItem('iqc-auth-token')
  const res = await fetch(`/api/report/lot/${lotId}`, {
    cache: 'no-store',
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) {
    const body = await res.text().catch(() => '')
    let detail = body.slice(0, 200)
    try { detail = (JSON.parse(body).detail as string) ?? detail } catch { /* not JSON */ }
    throw new Error(detail || `HTTP ${res.status}`)
  }
  const cd = res.headers.get('Content-Disposition') ?? ''
  const star = /filename\*=UTF-8''([^;]+)/i.exec(cd)
  let name = 'yield-report.xlsx'
  if (star) { try { name = decodeURIComponent(star[1]) } catch { /* keep default */ } }
  downloadBlob(await res.blob(), name)
}

// One request per site, shared by every rules card.
const settingsCache = new Map<string, Promise<PatSettings | null>>()
/** The site's PAT settings, cached; null when they cannot be read. */
export function patSettingsFor(site: string): Promise<PatSettings | null> {
  if (!settingsCache.has(site)) {
    settingsCache.set(site, getPatSettings(site).catch(() => null))
  }
  return settingsCache.get(site)!
}
export function forgetPatSettings(): void { settingsCache.clear() }
