import { apiFetch } from './api'
import { downloadBlob } from '@/utils/downloadBlob'

export interface ReviewRule {
  id: number
  product_id: number
  param_name: string
  q1_lower: number | null
  q1_upper: number | null
  q2_lower: number | null
  q2_upper: number | null
  q3_lower: number | null
  q3_upper: number | null
  /** 成品群組 (one chip, several finished products); null = the product's own rules. */
  group_id?: number | null
  group_name?: string | null
  /** Multiply the reading by this before judging (VBA 需乘上數值); null = 1. */
  scale?: number | null
  // Enriched fields populated when listing across products
  product_code?: string | null
  vendor_code?: string | null
  /** AD site (廠區) of the owning product; null for legacy/unassigned. */
  domain?: string | null
  /** False when no CP file for this product has ever reported this parameter:
   *  the limit is stored but nothing has been measured against it. */
  measured?: boolean
  /** The correctly-named rule that already carries limits for this same test.
   *  Set means this row is a leftover to remove, not a name to correct. */
  duplicate_of?: string | null
  /** The CP test this rule most likely means, when no twin exists and the
   *  name is simply wrong. */
  suggested_name?: string | null
  /** Why it is unmeasured: 'heading' | 'duplicate' | 'mismatch'. */
  pending_kind?: string | null
}

export async function getRules(productId?: number): Promise<ReviewRule[]> {
  const qs = productId != null ? `?product_id=${productId}` : ''
  return apiFetch(`/rules${qs}`)
}

export interface DeleteProductRulesResult {
  success: boolean
  deleted_rules: number
  deleted_product: boolean
  kept_reason: 'has_lots' | 'has_specs' | null
}

export async function deleteProductRules(productId: number): Promise<DeleteProductRulesResult> {
  return apiFetch(`/rules/product/${productId}`, { method: 'DELETE' })
}

export async function createRule(data: Omit<ReviewRule, 'id'>): Promise<ReviewRule> {
  return apiFetch('/rules', { method: 'POST', body: JSON.stringify(data) })
}

export async function updateRule(id: number, data: Partial<ReviewRule>): Promise<ReviewRule> {
  return apiFetch(`/rules/${id}`, { method: 'PUT', body: JSON.stringify(data) })
}

export async function deleteRule(id: number): Promise<void> {
  return apiFetch(`/rules/${id}`, { method: 'DELETE' })
}

/* ------------------------------------------------------------------ */
/* Import                                                              */
/* ------------------------------------------------------------------ */

export interface RulePreviewRow {
  product_code: string
  /** 強茂型號 and 晶片型號 as the sheet carries them; sent back on confirm so
   *  the product records both and a later sheet keyed on either resolves. */
  product_code_pjxz: string
  /** Every package code the chip carries on the sheet, including those of the
   *  variant rows merged beneath this one. */
  package_codes?: string[]
  external_code: string
  product_id: number | null
  vendor_code: string
  param_name_excel: string
  param_name_matched: string | null
  match_confidence: number
  /** An existing rule under a name no CP file reports that means this same
   *  column; it is renamed rather than duplicated. */
  rename_from: string | null
  q1_lower: number | null
  q1_upper: number | null
  q2_lower: number | null
  q2_upper: number | null
  q3_lower: number | null
  q3_upper: number | null
  status: string
  /** The rule this row lands on, as it stands; null when there is none. */
  current?: Record<string, number | null> | null
  /** The limits this row would change. A blank cell changes nothing. */
  changed_fields?: string[]
  /** new | update | same — "same" has nothing to change. */
  change?: 'new' | 'update' | 'same'
}

export interface RulesImportPreview {
  file_path: string
  sheets_parsed: string[]
  total_rules: number
  ready_count: number
  warning_count: number
  rules: RulePreviewRow[]
}

export interface RulesImportResult {
  success: boolean
  created: number
  updated: number
  skipped: number
  products_created: number
}

/** The tests a product's CP files actually report — the only names worth
 *  choosing when a sheet's column heading matches none of them. */
export async function getProductParams(productId: number): Promise<string[]> {
  return apiFetch(`/rules/products/${productId}/params`)
}

/** The same thing for every visible product at once, keyed by product id.
 *
 *  One request for the page rather than one per card: the "N 項未設" badge has
 *  to be readable without opening anything, which is the whole reason it is a
 *  badge and not a line inside the card. */
export async function getAllProductParams(): Promise<Record<string, string[]>> {
  return apiFetch('/rules/products/params')
}

/** The electrical tests a vendor's CP template says its files contain.
 *
 *  The only source that exists before anything has been uploaded — which is
 *  exactly when the rules for a new 型號 are written. Read from the template's
 *  stored sample, so it follows the template rather than going stale. */
export async function getVendorTemplateParams(
  vendorId: number, site?: string,
): Promise<string[]> {
  const qs = site ? `?vendor_id=${vendorId}&site=${encodeURIComponent(site)}`
                  : `?vendor_id=${vendorId}`
  return apiFetch(`/rules/vendor-params${qs}`)
}

export interface RuleImportItem {
  product_id: number | null
  vendor_code: string | null
  product_code: string | null
  /** 徐州's own code for the packaged part, recorded on the product so a later
   *  sheet keyed only on it resolves. */
  product_code_pjxz: string | null
  package_codes?: string[] | null
  /** The vendor's public model number, recorded for the same reason. */
  external_code: string | null
  /** What the preview decided. Sent back so the server refuses what the
   *  preview refused rather than trusting this list to have been filtered. */
  status: string
  param_name: string
  /** The column heading as the sheet wrote it; differs from param_name when a
   *  person said which test the heading means. */
  param_name_excel: string
  /** The stale name to rename, if the preview found one. */
  rename_from: string | null
  q1_lower: number | null
  q1_upper: number | null
  q2_lower: number | null
  q2_upper: number | null
  q3_lower: number | null
  q3_upper: number | null
}

/** `site` is the 廠區 the sheet is being read for — products are keyed per
 *  site, so the preview must look in the same one the confirm step writes to. */
export async function importRulesPreview(
  file: File, lang = 'zh-TW', site = '',
): Promise<RulesImportPreview> {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('lang', lang)
  formData.append('site', site)

  const token = localStorage.getItem('iqc-auth-token')
  const headers: Record<string, string> = {}
  if (token) headers['Authorization'] = `Bearer ${token}`

  const res = await fetch('/api/rules/import-preview', {
    method: 'POST',
    headers,
    body: formData,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || `Import failed: ${res.status}`)
  }
  return res.json()
}

/** Copy a product and its review rules into another 廠區. Administrators only.
 *  Rules travel; lots, wafers and CP specs stay with the site that measured them. */
export async function copyProductToSite(
  productId: number, domain: string | null,
): Promise<{ productId: number; productCode: string; domain: string | null; rulesCopied: number }> {
  return apiFetch(`/rules/products/${productId}/copy`, {
    method: 'POST',
    body: JSON.stringify({ domain }),
  })
}

/** Re-read a sheet already uploaded, by its original file name. The rows that
 *  were never identified only ever existed as page state; this is how they are
 *  reached again after a refresh. */
export async function importRulesPreviewSaved(
  fileName: string, lang = 'zh-TW', site = '',
): Promise<RulesImportPreview> {
  const form = new FormData()
  form.append('file_name', fileName)
  form.append('lang', lang)
  if (site) form.append('site', site)
  return apiFetch('/rules/import-preview-saved', { method: 'POST', body: form })
}

/** The sheet this site still has unanswered rows in, if any.
 *
 *  Server-side on purpose: the list belongs to the site, not to the browser
 *  that happened to do the import, so whoever logs in next can finish it. It
 *  is rebuilt from the sheet against the database each time it is asked for,
 *  so it shrinks by itself as the missing products get created. */
export async function getImportPending(
  site = '', lang = 'zh-TW',
): Promise<RulesImportPreview | null> {
  const qs = new URLSearchParams({ lang })
  if (site) qs.set('site', site)
  return apiFetch(`/rules/import-pending?${qs.toString()}`)
}

export async function confirmRulesImport(
  filePath: string,
  rules: RuleImportItem[],
  fileName?: string,
  /** Which 廠區 the imported products belong to. Required of an admin, who has
   *  no site of their own — without it the products come out with no site and
   *  are invisible to every site user. Ignored for a site user. */
  site?: string,
): Promise<RulesImportResult> {
  return apiFetch('/rules/import-confirm', {
    method: 'POST',
    body: JSON.stringify({
      file_path: filePath, rules, file_name: fileName ?? null, site: site || null,
    }),
  })
}

/** One change to a site's ruleset. */
export interface RuleRevision {
  id: number
  /** The 廠區 this import belonged to; null for one that lost its site. */
  domain?: string | null
  version: number
  action: string
  fileName: string | null
  changedBy: number | null
  /** Who made it. The list showed a time and two counts, so four manual
   *  changes in one afternoon were indistinguishable. */
  changedByName?: string | null
  changedAt: string | null
  /** One-line summary, e.g. "4746 / VTH1_250UA 新增規則". */
  note: string | null
  rulesBefore: number | null
  rulesAfter: number | null
  changeCount: number
  /** False for revisions written before snapshots existed: there is nothing
   *  to put back, so the restore button has to say so rather than fail. */
  canRestore?: boolean
  /** How many rules the snapshot holds; null when there is no snapshot. */
  ruleCount?: number | null
}

export interface RuleRestoreResult {
  success: boolean
  /** The new version the restore itself was recorded as. */
  version: number
  restoredFrom: number
  created: number
  updated: number
  deleted: number
  /** Products the snapshot names that the site no longer has. Their limits
   *  could not be put back — a product cannot be rebuilt from limits alone. */
  missingProducts: string[]
}

/**
 * Put the site's rules back to how a version left them.
 *
 * Applied from that version's stored snapshot, so it works across an import —
 * which records what it wrote and not what it replaced, and so cannot be
 * replayed backwards. The restore is itself recorded as a new version, so
 * nothing is rewritten and the restore can be undone in turn.
 */
export async function restoreRuleRevision(id: number): Promise<RuleRestoreResult> {
  return apiFetch(`/rules/revisions/${id}/restore`, { method: 'POST' })
}

type Limits = Record<'q1_lower' | 'q1_upper' | 'q2_lower' | 'q2_upper' | 'q3_lower' | 'q3_upper', number | null>

/** One rule a version touched. `written` is an old import's row: it recorded
 *  the values it wrote and not the ones they replaced. */
export interface RevisionChange {
  product: string
  param: string
  kind: 'added' | 'removed' | 'changed' | 'written'
  before: Limits | null
  after: Limits | null
}

export interface RuleRevisionDetail extends Omit<RuleRevision, 'changedBy' | 'changeCount'> {
  /** The version this one is compared against; null for a site's first. */
  previousVersion: number | null
  /** `snapshot`: exact before/after from the two versions' full rulesets.
   *  `recorded`: an older version, read from what it wrote down. */
  diffSource: 'snapshot' | 'recorded'
  changes: RevisionChange[]
}

/** One electrical test in a CP file, and what importing it would do. */
export interface TemplateImportRow {
  param_name: string
  lower: number | null
  upper: number | null
  unit: string | null
  /** The rule's current Q1, for `same` and `changed`. */
  current_lower: number | null
  current_upper: number | null
  status: 'new' | 'same' | 'changed' | 'equivalent'
  /** For `equivalent`: the rule already answering for this measurement. */
  existing: string | null
}

/** A file this template has read, and the 型號 importing it would fill. */
export interface TemplateSample {
  sample_id: number
  file_name: string
  uploaded_at: string | null
  /** The Product ID in the file; null when it cannot be read. */
  product_code: string | null
  display_name: string | null
  product_exists: boolean
  /** The file names no 型號 (template takes it at upload): chosen next. */
  needs_product?: boolean
}

export interface TemplateImportPreview {
  format_id: number
  format_name: string | null
  sample_id: number
  file_name: string
  vendor_code: string | null
  product_id: number | null
  /** Null while needs_product: nothing to import to yet. */
  product_code: string | null
  display_name: string | null
  domain: string | null
  product_exists: boolean
  /** The file names no 型號; choose one and preview again. rows is empty. */
  needs_product?: boolean
  /** False when product_code is the one chosen, not the file's. */
  product_from_file?: boolean
  rows: TemplateImportRow[]
}

export interface TemplateImportResult {
  product_code: string
  product_id: number
  display_name: string | null
  vendor_code: string | null
  domain: string | null
  created: number
  updated: number
  version: number
}

/** The template's own samples. CP files come in through the template wizard
 *  only, where a file is checked against the layout; this import reads them. */
export async function listTemplateSamples(formatId: number): Promise<TemplateSample[]> {
  return apiFetch(`/rules/template-import/samples?format_id=${formatId}`)
}

/** Read one of the template's samples and say what importing would do.
 *  Writes nothing. */
export async function previewTemplateImport(
  formatId: number, sampleId: number, productCode?: string | null,
): Promise<TemplateImportPreview> {
  return apiFetch('/rules/template-import/preview', {
    method: 'POST',
    body: JSON.stringify({ format_id: formatId, sample_id: sampleId,
                           product_code: productCode || null }),
  })
}

export async function confirmTemplateImport(req: {
  format_id: number
  sample_id: number
  /** For a file that names no 型號: the one chosen. */
  product_code?: string | null
  create: string[]
  update: string[]
}): Promise<TemplateImportResult> {
  return apiFetch('/rules/template-import/confirm', {
    method: 'POST',
    body: JSON.stringify(req),
  })
}

export async function getRuleRevisionDetail(id: number): Promise<RuleRevisionDetail> {
  return apiFetch(`/rules/revisions/${id}`)
}

export async function getRuleRevisions(site?: string): Promise<RuleRevision[]> {
  const qs = site ? `?site=${encodeURIComponent(site)}` : ''
  return apiFetch(`/rules/revisions${qs}`)
}

/**
 * Download the site's rule sheet. Goes through fetch so the auth header is
 * sent, and reports failure rather than throwing: callers fire this from a
 * button, and an unhandled rejection would leave it looking dead.
 */
export async function exportRules(
  site?: string, lang = 'zh-TW',
): Promise<{ ok: true } | { ok: false; error: string }> {
  const token = localStorage.getItem('iqc-auth-token')
  const qs = new URLSearchParams()
  if (site) qs.set('site', site)
  qs.set('lang', lang)
  qs.set('_', String(Date.now()))
  let res: Response
  try {
    res = await fetch(`/api/rules/export?${qs.toString()}`, {
      cache: 'no-store',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : String(e) }
  }
  if (!res.ok) {
    const body = await res.text().catch(() => '')
    let detail = body.slice(0, 200)
    try { detail = (JSON.parse(body).detail as string) ?? detail } catch { /* not JSON */ }
    return { ok: false, error: `HTTP ${res.status}${detail ? ` — ${detail}` : ''}` }
  }
  const blob = await res.blob()
  if (blob.size === 0) return { ok: false, error: 'Empty response' }
  downloadBlob(blob, filenameFromDisposition(res) ?? 'review-rules.xlsx')
  return { ok: true }
}

/** Prefer the server's UTF-8 name; the ASCII fallback loses the site label. */
function filenameFromDisposition(res: Response): string | null {
  const cd = res.headers.get('Content-Disposition') ?? ''
  const star = /filename\*=UTF-8''([^;]+)/i.exec(cd)
  if (star) {
    try { return decodeURIComponent(star[1]) } catch { /* fall through */ }
  }
  const plain = /filename="?([^";]+)"?/i.exec(cd)
  return plain ? plain[1] : null
}
