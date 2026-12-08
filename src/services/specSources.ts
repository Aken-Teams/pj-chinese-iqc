import { apiFetch } from './api'

/** ERP 用料表 PJBMR011 */
export interface ErpImportResult {
  linesRead: number
  chips: number
  lines: number
  linked: { product_code: string; wafer_part_no: string }[]
  missingColumns: string[]
}
export interface ErpSummary { lines: number; chips: number; importedAt: string | null }

export async function importErpBom(file: File, site = ''): Promise<ErpImportResult> {
  const form = new FormData()
  form.append('file', file)
  return apiFetch(`/erp-bom/import${site ? `?site=${encodeURIComponent(site)}` : ''}`, { method: 'POST', body: form })
}
export async function getErpSummary(site = ''): Promise<ErpSummary> {
  return apiFetch(`/erp-bom/summary${site ? `?site=${encodeURIComponent(site)}` : ''}`)
}

/** VBA 規格轉入 */
export interface VbaItemMatch { item: string; column: number | null; param: string | null; sure: boolean; scale: number | null }
export interface VbaRulePlan {
  group: string | null
  param: string
  q2: [number | null, number | null]
  q3: [number | null, number | null]
  scale: number | null
  status: 'new' | 'changed' | 'same'
  before: { q2: (number | null)[]; q3: (number | null)[]; scale: number | null } | null
}
export interface VbaPreviewFile {
  token?: string
  file_name: string
  wafer_part_no?: string | null
  product_label?: string | null
  product_code?: string | null
  product_exists?: boolean
  vendor_code?: string | null
  vendor_guessed?: boolean
  template?: string | null
  groups?: string[]
  items: VbaItemMatch[]
  rules: VbaRulePlan[]
  problems: string[]
  ready: boolean
  /** Already imported, nothing changed. */
  up_to_date?: boolean
  /** Die settings the import would set: total_die, edge_bins, accept_yield. */
  settings?: Record<string, { before: string | number | null; after: string | number }>
}
export async function previewVba(files: File[], site = ''): Promise<VbaPreviewFile[]> {
  const form = new FormData()
  files.forEach((f) => form.append('files', f))
  if (site) form.append('site', site)
  return apiFetch('/vba-import/preview', { method: 'POST', body: form })
}
export async function confirmVba(files: { token: string; file_name: string; product_code?: string | null }[], site = '') {
  return apiFetch<{ version: number; results: { file_name: string; skipped: boolean; reason?: string; created?: number; updated?: number; product_code?: string }[] }>(
    '/vba-import/confirm', { method: 'POST', body: JSON.stringify({ site, files }) })
}

/** CP 規格庫 */
export interface CpVariant { lower: number | null; upper: number | null; unit: string | null; lots: number; latest_lot: string | null; latest_at: string | null }
export interface CpLibraryParam { param: string; variants: CpVariant[]; conflict: boolean; current: (number | null)[] | null; adopted: boolean }
export async function getCpLibrary(productId: number): Promise<{ product_code: string; params: CpLibraryParam[] }> {
  return apiFetch(`/cp-library/${productId}`)
}
export async function adoptCpSpecs(productId: number, items: { param: string; lower: number | null; upper: number | null }[]) {
  return apiFetch<{ version: number; adopted: number }>(`/cp-library/${productId}/adopt`, {
    method: 'POST', body: JSON.stringify({ items }) })
}

/** A chip in the ERP 用料表, for the upload picker. */
export interface ErpChip {
  wafer_part_no: string
  wafer_type: string | null
  chip_model: string | null
  /** The 型號 a pick files the lot under. */
  product_code: string | null
  wafer_vendor: string | null
  finished_products: number
}
export async function searchErpChips(q: string, site = ''): Promise<ErpChip[]> {
  const p = new URLSearchParams({ q })
  if (site) p.set('site', site)
  return apiFetch(`/erp-bom/search?${p}`)
}
