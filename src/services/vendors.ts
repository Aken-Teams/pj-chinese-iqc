import { apiFetch } from './api'

export interface Vendor {
  id: number
  name: string
  code: string
  /** AD sites (廠區) this vendor is visible to; empty = visible to all.
   *  Recorded from whoever created the vendor, so it describes history rather
   *  than contents — not shown in the UI. */
  domains?: string[]
  /** Set on create when the code was another site's vendor and this site was
   *  linked to it instead of a new vendor made. */
  linkedExisting?: boolean
  /** How many format templates exist. Zero means uploads for this vendor fail. */
  formatCount?: number
  /** Every site that has a template; '' is an unassigned one usable by all. */
  formatDomains?: string[]
  /** Sites with a template THIS caller can use; '' = unassigned. What the list
   *  badges show, so they describe what is inside the vendor rather than who
   *  created it. A site user only ever sees their own here. */
  templateSites?: string[]
  /** With a search: the caller's templates whose name or sample file matched;
   *  `via` is the sample file name when that is what matched. */
  matchedTemplates?: { id: number; name: string; domain: string | null; via: string | null }[]
  /** Every 廠區 the vendor is shared with. */
  linkedSites?: string[]
  /** 廠區 where it is switched off: no new uploads there, all data kept.
   *  A site account sees only its own. */
  disabledSites?: string[]
}

/**
 * True when the signed-in user has no template they can use for this vendor,
 * so picking it would fail at upload time.
 *
 * The check used to compare the vendor's declared sites against the sites that
 * have templates. Declared sites come from whoever created the vendor, so it
 * warned about a site that may not even buy from this supplier, and stayed
 * silent for a vendor that declares nothing while the viewer still could not
 * upload — which is how WMP sat visible to 徐州 with no usable template and no
 * warning. Asking about the viewer is simpler and is the question they have.
 */
export function cannotUpload(vendor: Vendor): boolean {
  return (vendor.templateSites ?? []).length === 0
}

/** Where a file's wafer id comes from. Only two of the six real vendor formats
 *  surveyed in 2026-08 carry a per-row wafer id column. */
export type WaferIdSource = 'column' | 'cell' | 'label' | 'filename' | 'single' | 'sheet'

export interface VendorFormat {
  id: number
  format_name: string | null
  header_row: number
  data_start_row: number
  lower_limit_row: number
  upper_limit_row: number
  electrical_start_col: number
  /** Null unless wafer_id_source is 'column'. */
  wafer_id_col: number | null
  bin_col: number
  /** How this tester says a die passed, when it does not say "bin 1":
   *  null (the default) | 'prefix' | 'equals'. */
  pass_rule?: string | null
  pass_col?: number | null
  pass_value?: string | null
  x_coord_col: number | null
  y_coord_col: number | null
  product_id_col: number | null
  lot_id_col: number | null
  fixed_die_count: number | null
  product_id_cell: string | null
  lot_id_cell: string | null

  // Flexible layout descriptors. All optional, so a template written against
  // the original column-only model keeps working unchanged.
  wafer_id_source?: WaferIdSource
  wafer_id_cell?: string | null
  /** Label to anchor on when the wafer-id row drifts between files. */
  wafer_id_label?: string | null
  /** Regex refining an extracted id; group 1 wins, e.g. `-(\d+)$`. */
  wafer_id_pattern?: string | null
  product_id_label?: string | null
  lot_id_label?: string | null
  /** Refine the extracted value, same convention as wafer_id_pattern.
   *  世界先进 writes its lot as "H2XR46.1-01"; without stripping the suffix
   *  every wafer becomes its own single-wafer lot. */
  product_id_pattern?: string | null
  lot_id_pattern?: string | null
  /** Last resort: read from the FILE NAME, tried only when the file's own
   *  contents yield nothing — so only those files need a naming convention. */
  product_id_filename_pattern?: string | null
  lot_id_filename_pattern?: string | null
  /** Second header row naming the id columns, when split from the param row. */
  id_header_row?: number | null
  unit_row?: number | null
  /** Worksheet name, or `#n` for a 1-indexed position. */
  sheet_selector?: string | null
  /** Explicit electrical columns; null = contiguous scan from the start col. */
  param_cols?: number[] | null
  /** 'tab' | 'comma', or null to sniff. */
  text_delimiter?: string | null
  /** Read every worksheet whose header row matches as one block (广闳: PASS + FAIL sheets). */
  merge_sheets?: boolean
  /** The 型號 is chosen at upload, not read from the file (广闳). */
  product_at_upload?: boolean

  /** AD site (廠區) this template belongs to; null = unassigned (all sites). */
  domain?: string | null
  /** Other 廠區 it is shared with; they may use and edit it too (migration 034). */
  shared_domains?: string[]
  /** Write-only: send to move the template to another vendor. */
  vendor_id?: number
  /** Saved versions. 0 means the template predates history tracking. */
  version?: number
  /** Newest kept sample, for the download action on the template row. */
  sampleToken?: string | null
  sampleName?: string | null
  /** Re-reading this template's own sample: ok / suspect / broken / unchecked. */
  health?: string
  healthReason?: string | null
  /** What its settings leave unanswered: lot, 型號, wafer source ... */
  gaps?: { key: string; label: string; hint: string }[]
  healthDetail?: {
    params?: number; wafers?: number; rows?: number
    productId?: string | null; lotId?: string | null; sampleName?: string | null
  } | null
}

export interface Product {
  id: number
  /** The Product ID the CP files carry. The key: uploads, imports and rules
   *  all match on it, so it never changes. */
  product_code: string
  /** The name shown in its place, when someone has given one. */
  display_name?: string | null
  vendor_id: number
  vendor_code: string
  vendor_name: string
  /** AD site (廠區) the product belongs to; null for legacy/unassigned. */
  domain?: string | null
}

/** Name a product on screen. Empty goes back to showing the code. */
/** Move a 型號 (with its rules and lots) to the vendor it really belongs to. */
export async function updateProductVendor(productId: number, vendorId: number): Promise<Product> {
  return apiFetch(`/vendors/products/${productId}/vendor`, {
    method: 'PUT',
    body: JSON.stringify({ vendor_id: vendorId }),
  })
}

export async function updateProductDisplayName(
  productId: number, displayName: string | null,
): Promise<Product> {
  return apiFetch(`/vendors/products/${productId}/display-name`, {
    method: 'PUT',
    body: JSON.stringify({ display_name: displayName }),
  })
}

export interface LotInfo {
  id: number
  lotId: string
  productCode: string
  status: string
}

/** Move a product between 廠區. Null means every site.
 *  A product's site was fixed at creation with no way to change it, and a
 *  product created without one is invisible to every site user — not shared. */
export async function updateProductDomain(
  productId: number, domain: string | null,
): Promise<Product> {
  return apiFetch(`/vendors/products/${productId}/domain`, {
    method: 'PUT',
    body: JSON.stringify({ domain }),
  })
}

/** Copy a template into another 廠區. Administrators only — see the backend.
 *  The original is untouched; the two sites get independent rows. */
export async function copyVendorFormat(
  vendorId: number, fmtId: number, domain: string | null,
): Promise<VendorFormat> {
  return apiFetch(`/vendors/${vendorId}/formats/${fmtId}/copy`, {
    method: 'POST',
    body: JSON.stringify({ domain }),
  })
}

export async function getVendors(site?: string, q?: string): Promise<Vendor[]> {
  const params = new URLSearchParams()
  if (site) params.set('site', site)
  if (q && q.trim()) params.set('q', q.trim())
  const qs = params.toString()
  return apiFetch(`/vendors${qs ? `?${qs}` : ''}`)
}

export async function createVendor(data: { code: string; name: string }): Promise<Vendor> {
  return apiFetch('/vendors', { method: 'POST', body: JSON.stringify(data) })
}

/** Rename a vendor. The code is the key everything is filed under and does
 *  not change; this is the name people read. */
export async function renameVendor(vendorId: number, name: string): Promise<Vendor> {
  return apiFetch(`/vendors/${vendorId}`, {
    method: 'PUT',
    body: JSON.stringify({ name }),
  })
}

/**
 * Remove a vendor together with its site links and format templates.
 * Refused by the server while any lot exists for it — CP data is the record of
 * what shipped, so the vendor cannot be removed out from under it.
 */
/** Switch a vendor off (or back on) at one 廠區. Nothing is deleted: its
 *  templates, specs and uploaded lots stay; only new uploads stop. An
 *  administrator names the site; a site account always switches its own. */
export async function setVendorEnabled(vendorId: number, enabled: boolean, site = ''): Promise<{ success: boolean; site: string }> {
  return apiFetch(`/vendors/${vendorId}/${enabled ? 'enable' : 'disable'}`, {
    method: 'POST', body: JSON.stringify({ site }),
  })
}

export async function deleteVendor(vendorId: number): Promise<{
  success: boolean; deletedFormats: number; deletedProducts: number
}> {
  return apiFetch(`/vendors/${vendorId}`, { method: 'DELETE' })
}

export async function getVendorFormats(vendorId: number, site?: string): Promise<VendorFormat[]> {
  const qs = site ? `?site=${encodeURIComponent(site)}` : ''
  return apiFetch(`/vendors/${vendorId}/formats${qs}`)
}

// `site` (admins only) tags a newly created template with a target 廠區; a site
// user's template is always tagged with their own site server-side.
export async function createVendorFormat(vendorId: number, data: Omit<VendorFormat, 'id'>, site?: string): Promise<VendorFormat> {
  const qs = site ? `?site=${encodeURIComponent(site)}` : ''
  return apiFetch(`/vendors/${vendorId}/formats${qs}`, { method: 'POST', body: JSON.stringify(data) })
}

export async function updateVendorFormat(vendorId: number, fmtId: number, data: Partial<VendorFormat>): Promise<VendorFormat> {
  return apiFetch(`/vendors/${vendorId}/formats/${fmtId}`, { method: 'PUT', body: JSON.stringify(data) })
}

export async function deleteVendorFormat(vendorId: number, fmtId: number): Promise<void> {
  return apiFetch(`/vendors/${vendorId}/formats/${fmtId}`, { method: 'DELETE' })
}

/**
 * Create a 型號 by hand.
 *
 * Idempotent on (code, 廠區): a code that already exists under the same vendor
 * comes back as that product, because a form where someone types a code means
 * "this one" when the code is already taken, not "make a second".
 *
 * `site` is required of an administrator — the server rejects the call without
 * it. A product with no 廠區 is invisible to every site user, so letting it
 * default would quietly strand the rules that follow.
 */
export async function createProduct(data: {
  product_code: string
  vendor_id: number
  domain?: string | null
}): Promise<Product> {
  return apiFetch('/vendors/products', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function getProducts(site?: string): Promise<Product[]> {
  const qs = site ? `?site=${encodeURIComponent(site)}` : ''
  return apiFetch(`/vendors/products${qs}`)
}

export async function getLots(vendorCode?: string): Promise<LotInfo[]> {
  const params = vendorCode ? `?vendor=${vendorCode}` : ''
  return apiFetch(`/lots${params}`)
}

export interface VendorScore {
  vendorId: number
  vendorName: string
  vendorCode: string
  period: string
  avgYield: number | null
  lotCount: number
  anomalyCount: number
  cpkAvg: number | null
  score: number | null
  rank: number
}

// `site` is an AD domain code to scope scores to one site (admins only);
// '' = group-wide (all sites). Site users are always locked to their own site.
function scoreQuery(period?: string, site?: string): string {
  const p = new URLSearchParams()
  if (period) p.set('period', period)
  if (site) p.set('site', site)
  const qs = p.toString()
  return qs ? `?${qs}` : ''
}

export async function getVendorScores(period?: string, site?: string): Promise<VendorScore[]> {
  return apiFetch(`/vendors/scores${scoreQuery(period, site)}`)
}

export async function calculateVendorScores(period?: string, site?: string): Promise<VendorScore[]> {
  return apiFetch(`/vendors/scores/calculate${scoreQuery(period, site)}`, { method: 'POST' })
}

export interface VendorSiteUse {
  site: string
  name: string
  linked: boolean
  templates: number
  lots: number
  /** Linked, keeps nothing, and the caller may take it off (own site, or admin). */
  removable: boolean
  mine: boolean
}

/** The 廠區 a vendor is shared with. The vendor is shared; templates are each site's. */
export async function getVendorSites(vendorId: number): Promise<{ sites: VendorSiteUse[] }> {
  return apiFetch(`/vendors/${vendorId}/sites`)
}

export async function setVendorSites(vendorId: number, sites: string[]): Promise<{ sites: VendorSiteUse[] }> {
  return apiFetch(`/vendors/${vendorId}/sites`, { method: 'PUT', body: JSON.stringify({ sites }) })
}

export interface OtherSiteTemplate {
  id: number
  format_name: string
  domain: string
  site_name: string
  sample: string | null
}

/** This vendor's templates other 廠區 keep and have not shared with mine. */
export async function getOtherSiteTemplates(vendorId: number): Promise<OtherSiteTemplate[]> {
  return apiFetch(`/vendors/${vendorId}/other-templates`)
}

/** Copy one of them into my own 廠區; the original stays as it is. */
export async function copyTemplateToMine(vendorId: number, fmtId: number): Promise<VendorFormat> {
  return apiFetch(`/vendors/${vendorId}/formats/${fmtId}/copy-to-mine`, { method: 'POST' })
}

export interface OtherTemplatePreview {
  format: VendorFormat
  site_name: string
  /** Newest sample's file name; null when its file is not on this server. */
  sample: string | null
  grid: { rows: (string | null)[][]; nRows: number; nCols: number; sheetUsed: string } | null
  reads: { wafers: number | null; waferIds: string[]; rows: number | null; lot: string | null
           product: string | null; params: string[] } | null
  error?: string
}

/** Look inside another 廠區' template before copying it. View only, no download. */
export async function previewOtherSiteTemplate(vendorId: number, fmtId: number): Promise<OtherTemplatePreview> {
  return apiFetch(`/vendors/${vendorId}/other-templates/${fmtId}/preview`)
}

/** Whether one template still reads its sample. Asked after the template list
 *  arrives - re-reading a large sample took the list 38 s for 漢磊. */
export async function getFormatHealth(vendorId: number, fmtId: number): Promise<
  Pick<VendorFormat, 'health' | 'healthReason' | 'healthDetail'>> {
  return apiFetch(`/vendors/${vendorId}/formats/${fmtId}/health`)
}
