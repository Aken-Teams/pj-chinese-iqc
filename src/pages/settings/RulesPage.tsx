import { useState, useEffect, useMemo, useRef, Fragment, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { useLevelNames } from '@/i18n/levels'
import {
  AlertTriangle, Check, CheckCircle, ChevronDown, ChevronRight, Download, History, Loader2, PackagePlus, Pencil, Plus, RefreshCw, RotateCcw, Search, Table2, Trash2, Upload, SlidersHorizontal, X, XCircle, Library, FileSpreadsheet, Database, Activity, FileText, Wand2 } from 'lucide-react'
import PageHeader from '@/components/layout/PageHeader'
import ThresholdSettings from '@/components/settings/ThresholdSettings'
import { downloadBlob } from '@/utils/downloadBlob'
import { createProduct, getProducts, getVendorFormats, getVendors, updateProductDisplayName, updateProductVendor, type Product, type Vendor } from '@/services/vendors'
import {
  getRules, createRule, updateRule, deleteRule, deleteProductRules,
  restoreRuleRevision,
  importRulesPreview, importRulesPreviewSaved, getImportPending,
  confirmRulesImport, exportRules,
  getRuleRevisions, getRuleRevisionDetail, copyProductToSite,
  getProductParams, getAllProductParams, getVendorTemplateParams,
  type ReviewRule, type RulesImportPreview, type RulePreviewRow,
  type RuleRevision, type RuleRevisionDetail,
} from '@/services/rules'
import { getPackagingSpecs } from '@/services/packaging_specs'
import { useAuthStore } from '@/store/authStore'
import { useConfirm } from '@/components/ui/useConfirm'
import OverflowMenu from '@/components/ui/OverflowMenu'
import { CpLibraryModal, ErpImportModal, PatModal, PjSpecUploadModal, SpecProposalModal, VbaImportModal } from '@/components/settings/SpecSourceModals'
import { patSettingsFor } from '@/services/pat'
import CopyToSiteButton from '@/components/ui/CopyToSiteButton'
import { updateProductDomain } from '@/services/vendors'
import { assignableSiteOptions, siteLabel, siteOptions, siteTone } from '@/config/sites'
import Select from '@/components/ui/Select'
import SearchSelect from '@/components/ui/SearchSelect'
import HelpButton, { type HelpStep } from '@/components/ui/HelpButton'

/* ------------------------------------------------------------------ */
/* Page help                                                           */
/* ------------------------------------------------------------------ */

/** Reads one page's help steps out of the locale file.
 *
 *  Steps are numbered keys rather than an array: i18next hands back the key
 *  itself for anything missing, so the end of the list is something to detect
 *  rather than to trust a stored count about. */
function pageHelp(
  t: (k: string, o?: Record<string, unknown>) => string,
  page: string,
): HelpStep[] {
  const out: HelpStep[] = []
  for (let i = 1; i <= 12; i++) {
    const heading = t(`help.${page}.s${i}_h`)
    if (!heading || heading.startsWith(`help.${page}`)) break
    out.push({ heading, lines: t(`help.${page}.s${i}_b`).split('\n') })
  }
  return out
}

type LimitKey = 'q1_lower' | 'q1_upper' | 'q2_lower' | 'q2_upper' | 'q3_lower' | 'q3_upper'

const LIMIT_KEYS: { key: LimitKey; labelKey: string }[] = [
  { key: 'q1_lower', labelKey: 'q1Lower' },
  { key: 'q1_upper', labelKey: 'q1Upper' },
  { key: 'q2_lower', labelKey: 'q2Lower' },
  { key: 'q2_upper', labelKey: 'q2Upper' },
  { key: 'q3_lower', labelKey: 'q3Lower' },
  { key: 'q3_upper', labelKey: 'q3Upper' },
]

// Everything import-confirm can write. 'new_param' and 'no_param_match' both
// land under the Excel's own parameter name — the backend has always supported
// that, but the preview used to file them as blocked warnings, which meant a
// product with no CP data yet could never have its rules set up in advance.
// Only 'no_vendor' is genuinely un-importable.
// no_param_match is not here: the product has CP parameters and none of them is
// this one, so the rule would measure nothing. It is offered in the mapping
// panel instead, where someone can say which test the column means.
const IMPORTABLE_STATUSES = ['ready', 'update_existing', 'auto_create', 'new_param',
  'new_param_heading']

interface Unfinished {
  fileName: string
  site: string
  /** What was left after the last import on this screen. Held in state for as
   *  long as the screen is open; reopening the panel re-reads the sheet from
   *  the server rather than showing these back. */
  rows: RulePreviewRow[]
  filePath: string
  sheets: string[]
}

/** How many answers are still needed: one per unidentified model, one per
 *  column that matched no test. Rows are not questions — five parameters on one
 *  unknown model is one question about the model. */
function countQuestions(rows: RulePreviewRow[]): number {
  const models = new Set<string>()
  const params = new Set<string>()
  for (const r of rows) {
    if (r.status === 'no_product_id') {
      models.add(`${r.vendor_code}|${r.external_code}|${r.product_code_pjxz}`)
    } else if (r.status === 'no_cp_param' || r.status === 'no_param_match') {
      params.add(`${r.product_id}|${r.param_name_excel}`)
    }
  }
  return models.size + params.size
}

/** Leftovers last as long as the screen is open, and no longer.
 *
 *  They used to be written to localStorage and replayed on open. Three things
 *  were wrong with that. The rows were a snapshot, so the panel kept showing
 *  what the sheet looked like before the importer was fixed — sixty-four rows
 *  that now import cleanly were still being reported as nought importable, and
 *  there was no way out of the panel short of clearing the browser's storage.
 *  The marker belonged to one browser on one machine, so a colleague opening
 *  the same screen saw nothing to finish. And none of it needed storing: the
 *  sheet is on the server and the rows are recomputed from it against the
 *  database whenever they are asked for.
 *
 *  So nothing is persisted. Within a session the panel still narrows to what
 *  is left after an import, which is the part that was actually useful. */
/** The server's answer, in the shape this page already speaks. */
function asUnfinished(p: RulesImportPreview | null): Unfinished | null {
  if (!p) return null
  const rows = p.rules.filter((r) => NEEDS_ANSWER.includes(r.status))
  if (!rows.length) return null
  const name = p.file_path.split(/[/\\]/).pop() || p.file_path
  return {
    fileName: name.replace(/^rules_import_[^_]*__/, ''),
    site: '',
    rows,
    filePath: p.file_path,
    sheets: p.sheets_parsed,
  }
}

const NEEDS_ANSWER = ['no_product_id', 'no_vendor', 'no_cp_param', 'no_param_match']

/** The identity a row carries when nothing resolved it — the model and package
 *  codes from its sheet. Rows sharing it are the same part, so one answer
 *  settles all of them. */
/** One row of a sheet: the part, and the column it fills. */
function rowKey(row: RulePreviewRow): string {
  return `${row.product_code}|${identityOf(row)}|${row.param_name_excel}`
}

function identityOf(row: RulePreviewRow): string {
  return `${row.vendor_code}|${row.external_code}|${row.product_code_pjxz}`
}

type RuleDraft = Omit<ReviewRule, 'id'>

function RuleRow({
  rule,
  productId,
  presetParam,
  onSaved,
  onDeleted,
}: {
  rule: ReviewRule | null
  productId: number
  /** Seeds the name of a brand-new row. Filling in a limit for a test the CP
   *  files already report should not mean retyping a string like
   *  RDS2_-4.5V&Bin7 — and a typo there creates a rule nothing ever matches. */
  presetParam?: string
  onSaved: (r: ReviewRule) => void
  onDeleted?: () => void
}) {
  const { t } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const { ask, dialog } = useConfirm()
  const [editing, setEditing] = useState(rule === null)
  const [draft, setDraft] = useState<RuleDraft>(
    rule ?? {
      product_id: productId,
      param_name: presetParam ?? '',
      q1_lower: null, q1_upper: null,
      q2_lower: null, q2_upper: null,
      q3_lower: null, q3_upper: null,
    }
  )
  const [saving, setSaving] = useState(false)
  // Why a save was refused. It had no catch at all, so a refusal — now
  // including "this 型號 already has that 電性" — left the row looking as if
  // the click had done nothing.
  const [saveError, setSaveError] = useState('')

  function setLimit(key: LimitKey, val: string) {
    setDraft((d) => ({ ...d, [key]: val === '' ? null : Number(val) }))
  }

  /** Correct the name to the test the CP files actually report. One click,
   *  because the alternative is retyping a string like RDS2_-4.5V&Bin7 by hand
   *  into the row that is wrong precisely because someone typed it. */
  async function renameTo(name: string) {
    if (!rule) return
    setSaving(true)
    setSaveError('')
    try {
      onSaved(await updateRule(rule.id, { ...rule, param_name: name }))
    } catch (e) {
      setSaveError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  async function save() {
    if (!draft.param_name.trim()) return
    setSaving(true)
    setSaveError('')
    try {
      const saved = rule
        ? await updateRule(rule.id, draft)
        : await createRule(draft)
      onSaved(saved)
      setEditing(false)
    } catch (e) {
      setSaveError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  function cancel() {
    if (rule === null) onDeleted?.()
    else { setDraft(rule); setEditing(false) }
  }

  function remove() {
    if (!rule) return
    ask({ title: t('rules.confirmDelete'), subject: rule.param_name,
          confirmLabel: tc('actions.delete'), danger: true },
        async () => { await deleteRule(rule.id); onDeleted?.() })
  }

  if (!editing) {
    return (
      <tr className="border-b border-border-light hover:bg-bg-page transition-colors">
      {dialog}
        <td className="px-4 py-2.5 text-sm font-medium text-text-primary">
          {rule?.param_name}
          {/* 成品群組 and multiplier, from the VBA import (migration 035). */}
          {rule?.group_name && (
            <span className="ml-2 bg-accent/10 px-1.5 py-0.5 text-[10px] font-semibold text-accent"
                  title={t('specSrc.groupHint')}>
              {rule.group_name}
            </span>
          )}
          {rule?.scale != null && rule.scale !== 1 && (
            <span className="ml-1.5 bg-bg-page px-1.5 py-0.5 font-mono text-[10px] text-text-muted"
                  title={t('specSrc.scaleHint')}>
              ×{rule.scale}
            </span>
          )}
          {/* The limit is on record but no CP file has ever reported this
              name, so nothing has been checked against it. Normal while a
              spec arrives ahead of the first delivery; a standing problem if
              the data is already here and the name is simply wrong. */}
          {rule?.measured === false && (
            <span className="ml-2 inline-flex items-center gap-1.5">
              {/* The label names the problem. "待補充" asked for something
                  without saying what, and three unrelated states wore it. */}
              <span className={`px-1.5 py-0.5 text-[10px] font-bold ${
                rule.pending_kind === 'not_tested'
                  ? 'bg-bg-page text-text-muted'
                  : 'bg-badge-warn text-warning'}`}
                    title={t(`rules.pendingHint_${rule.pending_kind ?? 'mismatch'}`)}>
                {t(`rules.pendingKind_${rule.pending_kind ?? 'mismatch'}`)}
              </span>
              {/* The two cases need opposite fixes, so the row says which. */}
              {rule.duplicate_of && (
                <span className="text-[11.5px] text-text-muted">
                  {t('rules.pendingDuplicate', { name: rule.duplicate_of })}
                </span>
              )}
              {rule.suggested_name && (
                <button
                  onClick={() => void renameTo(rule.suggested_name as string)}
                  className="text-[11.5px] text-accent underline-offset-2 hover:underline"
                >
                  {t('rules.pendingRename', { name: rule.suggested_name })}
                </button>
              )}
              {saveError && <span className="text-[11px] text-error">{saveError}</span>}
            </span>
          )}
        </td>
        {LIMIT_KEYS.map(({ key }) => (
          <td key={key} className="px-3 py-2.5 text-sm text-text-secondary text-right">
            {rule?.[key] != null ? String(rule[key]) : '—'}
          </td>
        ))}
        <td className="px-3 py-2.5 text-right">
          <div className="flex justify-end gap-1">
            {/* A pencil, not a tick. A tick beside a row of limits reads as
                "approve these", and 徐州 read it that way — it has always
                only ever opened the row for editing. The tick on the editing
                row stays a tick: there it really does mean confirm. */}
            <button onClick={() => setEditing(true)} className="p-1 text-text-muted hover:text-accent cursor-pointer">
              <Pencil size={14} />
            </button>
            <button onClick={remove} className="p-1 text-text-muted hover:text-danger cursor-pointer">
              <Trash2 size={14} />
            </button>
          </div>
        </td>
      </tr>
    )
  }

  return (
    <tr className="border-b border-accent/30 bg-bg-page/50">
      <td className="px-4 py-2">
        <input
          className="w-full bg-bg-card border border-border-light px-2 py-1 text-sm text-text-primary outline-none focus:border-accent"
          value={draft.param_name}
          onChange={(e) => setDraft((d) => ({ ...d, param_name: e.target.value }))}
          placeholder={t('rules.paramName')}
        />
        {saveError && <p className="mt-1 text-[11px] text-error">{saveError}</p>}
      </td>
      {LIMIT_KEYS.map(({ key }) => (
        <td key={key} className="px-2 py-2">
          <input
            type="number"
            step="any"
            className="w-full bg-bg-card border border-border-light px-2 py-1 text-sm text-text-primary outline-none focus:border-accent text-right"
            value={draft[key] ?? ''}
            onChange={(e) => setLimit(key, e.target.value)}
          />
        </td>
      ))}
      <td className="px-3 py-2">
        <div className="flex justify-end gap-1">
          <button onClick={save} disabled={saving} className="p-1 text-accent hover:text-accent/80 cursor-pointer disabled:opacity-50">
            <Check size={14} />
          </button>
          <button onClick={cancel} className="p-1 text-text-muted hover:text-text-primary cursor-pointer">
            <X size={14} />
          </button>
        </div>
      </td>
    </tr>
  )
}

/* ------------------------------------------------------------------ */
/* Status badge for import preview rows                                */
/* ------------------------------------------------------------------ */

function StatusBadge({ status, t }: { status: string; t: (k: string) => string }) {
  const base = 'inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded whitespace-nowrap'
  switch (status) {
    case 'ready':
      return <span className={`${base} bg-green-100 text-green-800`}><CheckCircle size={12} className="shrink-0" />{t('rules.importStatusReady')}</span>
    case 'update_existing':
      return <span className={`${base} bg-blue-100 text-blue-800`}><RefreshCw size={12} className="shrink-0" />{t('rules.importStatusUpdate')}</span>
    case 'auto_create':
      return <span className={`${base} bg-purple-100 text-purple-800`}><PackagePlus size={12} className="shrink-0" />{t('rules.importStatusAutoCreate')}</span>
    case 'new_param':
      return <span className={`${base} bg-teal-100 text-teal-800`}><PackagePlus size={12} className="shrink-0" />{t('rules.importStatusNewParam')}</span>
    case 'new_param_heading':
      return <span className={`${base} bg-amber-100 text-amber-800`}><AlertTriangle size={12} className="shrink-0" />{t('rules.importStatusHeadingName')}</span>
    case 'no_param_match':
      return <span className={`${base} bg-amber-100 text-amber-800`}><AlertTriangle size={12} className="shrink-0" />{t('rules.importStatusNoMatch')}</span>
    case 'no_vendor':
      return <span className={`${base} bg-red-100 text-red-800`}><XCircle size={12} className="shrink-0" />{t('rules.importStatusNoVendor')}</span>
    // These two were falling through to the default, which printed the raw key
    // ("no_product_id") in the one column a customer reads to find out what
    // went wrong.
    case 'no_product_id':
      return <span className={`${base} bg-red-100 text-red-800`}><XCircle size={12} className="shrink-0" />{t('rules.importStatusNoProduct')}</span>
    case 'no_cp_param':
      return <span className={`${base} bg-red-100 text-red-800`}><XCircle size={12} className="shrink-0" />{t('rules.importStatusNoCpParam')}</span>
    default:
      return <span className="text-xs text-text-muted">{status}</span>
  }
}

/* ------------------------------------------------------------------ */
/* Import panel                                                        */
/* ------------------------------------------------------------------ */

function ImportPanel({
  site,
  onDone,
  onImported,
  unfinished,
  onUnfinishedChange,
}: {
  /** Seed for the target, taken from the page's 廠區 filter. */
  site: string
  onDone: () => void
  onImported: (productCodes: string[]) => void
  /** The page owns this; the panel only reports what it did to it. */
  unfinished: Unfinished | null
  onUnfinishedChange: (v: Unfinished | null) => void
}) {
  const { t, i18n } = useTranslation('settings')
  const userDomain = useAuthStore((s) => s.user?.domain)
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin')
  // The panel asks for its own target rather than reading the page's 廠區
  // filter. A filter narrows what you are looking at; it does not say where an
  // import lands, and borrowing it for that meant the destination of a
  // write was set by a control that reads as a view option.
  const [target, setTarget] = useState(isAdmin ? site : (userDomain ?? ''))
  const L = useLevelNames()
  const fileRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<RulesImportPreview | null>(null)
  const [uploading, setUploading] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  // How many rows the last confirm left behind, so the banner can say so.
  const [leftover, setLeftover] = useState(0)
  const [leftoverQuestions, setLeftoverQuestions] = useState(0)
  // Answers to "which product is this?", keyed by the identity a row carries.
  //
  // A sheet can name a part by a model or package code that exists nowhere in
  // any CP file — 徐州's does, and theirs is the sheet they actually maintain.
  // No amount of parsing recovers the link, so the only place it can come from
  // is the person looking at the screen. They say it once per part; the confirm
  // step records it on the product and nothing asks again.
  const [resolved, setResolved] = useState<Record<string, Product>>({})
  const [candidates, setCandidates] = useState<Product[]>([])
  // Answers to "which test is this column?", keyed product|heading. Sent back
  // on confirm, where they are recorded so the next import needs no one.
  const [paramPicks, setParamPicks] = useState<Record<string, string>>({})
  const [productParams, setProductParams] = useState<Record<number, string[]>>({})
  // Rows the person unticked. Everything with something to change starts
  // ticked: the sheet is their own, so its numbers are what they meant.
  const [skipped, setSkipped] = useState<Set<string>>(new Set())

  useEffect(() => {
    if (!preview) return
    getProducts(target).then(setCandidates).catch(() => setCandidates([]))
    const ids = Array.from(new Set(
      preview.rules.map((r) => r.product_id).filter((id): id is number => id !== null)))
    Promise.all(ids.map((id) => getProductParams(id).then((ps) => [id, ps] as const)))
      .then((pairs) => setProductParams(Object.fromEntries(pairs)))
      .catch(() => setProductParams({}))
  }, [preview, target])

  // The panel opens on the upload form, always. It used to open straight into
  // whatever was left unanswered, which made 匯入 Excel a door that led
  // somewhere else: there was no way to upload a new sheet without first
  // dealing with the old one, and uploading a fuller sheet is itself one of
  // the two ways to deal with it. The outstanding rows are reached from the
  // 需確認 badge instead, which is a choice rather than a toll.
  const [resuming, setResuming] = useState(false)

  // Whichever sheet is in play: the one just chosen, or the one being resumed.
  // Needed because a resumed session has no File object, and guarding the
  // marker on `file` meant finishing those leftovers never cleared the badge.
  const [activeFile, setActiveFile] = useState<string>('')

  /** Straight back to the rows. No upload, no round trip — they were kept. */
  /**
   * Re-read the sheet rather than replay what was left of it.
   *
   * The leftovers were stored as rows and shown back verbatim, so the panel
   * reopened on the same questions however much had changed underneath: after
   * the importer learnt to recognise 徐州's second spelling, sixty-four rows
   * that now import cleanly were still being described as nought importable
   * and six to answer, because that was the snapshot. The file is on disk and
   * the server rebuilds the preview against the database as it stands now,
   * which is both cheaper and right.
   *
   * The stored rows remain the fallback for a file the server no longer has.
   */
  async function resumeUnfinished() {
    if (!unfinished) return
    setTarget(unfinished.site)
    setActiveFile(unfinished.fileName)
    setSuccess('')
    setError('')
    setUploading(true)
    try {
      setPreview(await importRulesPreviewSaved(
        unfinished.fileName, i18n.language, unfinished.site))
      setSkipped(new Set())
    } catch {
      setPreview({
        file_path: unfinished.filePath,
        sheets_parsed: unfinished.sheets,
        total_rules: unfinished.rows.length,
        ready_count: 0,
        warning_count: unfinished.rows.length,
        rules: unfinished.rows,
      })
    } finally {
      setUploading(false)
    }
  }

  function dismissUnfinished() {
    onUnfinishedChange(null)
  }

  async function handleUpload() {
    if (!file) return
    setActiveFile(file.name)
    onUnfinishedChange(null)
    setUploading(true)
    setError('')
    setSuccess('')
    try {
      const data = await importRulesPreview(file, i18n.language, target)
      setPreview(data)
      setSkipped(new Set())
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setUploading(false)
    }
  }

  /** Whether a row could go in on this pass — identified, and mapped where it
   *  needed to be. What is not eligible is what is left over for later. */
  function eligible(r: RulePreviewRow): boolean {
    const chosen = paramPicks[`${r.product_id}|${r.param_name_excel}`]
    if (r.status === 'no_cp_param' || r.status === 'no_param_match') return !!chosen
    if (r.status === 'no_product_id') return !!resolved[identityOf(r)]
    return IMPORTABLE_STATUSES.includes(r.status) || r.product_id !== null
  }

  /** Whether it does go in: eligible, has something to change, and ticked.
   *  A row the person unticked, or one with nothing to change, is a decision,
   *  not a leftover — counting it as one kept the 需確認 reminder alive. */
  function willImport(r: RulePreviewRow): boolean {
    return eligible(r) && r.change !== 'same' && !skipped.has(rowKey(r))
  }

  async function handleConfirm() {
    if (!preview) return
    setConfirming(true)
    setError('')
    try {
      const importable = preview.rules
        .map((r) => {
          const pick = resolved[identityOf(r)]
          // id 0 is a product that does not exist yet; sending null lets the
          // server's own create-or-find path handle it, keyed on vendor + code.
          return pick
            ? { ...r, product_id: pick.id || null, product_code: pick.product_code }
            : r
        })
        .filter(willImport)
        .map((r) => ({
          product_id: r.product_id,
          vendor_code: r.vendor_code,
          product_code: r.product_code,
          product_code_pjxz: r.product_code_pjxz,
          package_codes: r.package_codes,
          external_code: r.external_code,
          status: r.status,
          param_name: paramPicks[`${r.product_id}|${r.param_name_excel}`]
            || r.param_name_matched || r.param_name_excel,
          param_name_excel: r.param_name_excel,
          rename_from: r.rename_from,
          q1_lower: r.q1_lower,
          q1_upper: r.q1_upper,
          q2_lower: r.q2_lower,
          q2_upper: r.q2_upper,
          q3_lower: r.q3_lower,
          q3_upper: r.q3_upper,
        }))
      const result = await confirmRulesImport(preview.file_path, importable, file?.name, target)
      // Assembled from the parts that happened. The fixed sentence always read
      // "新增 N 條、更新 N 條、跳過 0 條（新建產品 0 個）", and the two zeros at
      // the end are the loudest thing in it.
      const parts = [
        result.created && t('rules.importedCreated', { count: result.created }),
        result.updated && t('rules.importedUpdated', { count: result.updated }),
        result.skipped && t('rules.importedSkipped', { count: result.skipped }),
        result.products_created
          && t('rules.importedProducts', { count: result.products_created }),
      ].filter(Boolean)
      setSuccess(parts.length ? parts.join('、') : t('rules.importedNothing'))
      // Track unique product codes that were imported, for quick navigation
      const codes = Array.from(new Set(importable.map((r) => r.product_code).filter((c): c is string => !!c)))

      // What did not go in stays on screen. Clearing the preview took the
      // unidentified rows with it, so the only record of "these 5 still need a
      // model" was a count in a sentence — and the sheet had to be uploaded
      // again to get back to them. Now the panel narrows to the leftovers and
      // the same button finishes the job.
      const left = preview.rules.filter((r) => !eligible(r))
      setLeftover(left.length)
      setLeftoverQuestions(countQuestions(left))
      // Survives a refresh. Only the file name and site are kept — the rows
      // themselves are rebuilt from the sheet against the database as it
      // stands then, which is more correct than restoring a stale snapshot.
      const marker: Unfinished | null = left.length
        ? {
          fileName: activeFile || preview.file_path,
          site: target,
          rows: left,
          filePath: preview.file_path,
          sheets: preview.sheets_parsed,
        }
        : null
      onUnfinishedChange(marker)
      // Refresh parent products list so newly auto-created products appear in dropdown
      onImported(codes)
      setSkipped(new Set())
      if (left.length) {
        setPreview({ ...preview, rules: left })
        setResolved({})
        setParamPicks({})
      } else {
        setPreview(null)
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setConfirming(false)
    }
  }

  const readyRows = preview?.rules.filter(willImport) ?? []
  // What this pass would do, said before it does it — the same three counts a
  // template import shows.
  const plan = {
    create: readyRows.filter((r) => r.change !== 'update').length,
    update: readyRows.filter((r) => r.change === 'update').length,
    same: (preview?.rules ?? []).filter((r) => r.change === 'same').length,
  }
  const choosable = (preview?.rules ?? []).filter((r) => eligible(r) && r.change !== 'same')
  const allChosen = choosable.length > 0 && choosable.every((r) => !skipped.has(rowKey(r)))
  // One entry per unidentified part, not per row: a part with five parameters
  // asks one question, not five.
  // Questions first. Ordered from the preview alone, never from the answers —
  // re-sorting as each one is answered would pull the next row out from under
  // the cursor halfway through a list of six.
  const orderedRules = useMemo(() => {
    const needsAnswer = (r: RulePreviewRow) =>
      r.status === 'no_product_id' || r.status === 'no_cp_param'
      || r.status === 'no_param_match'
    const rows = preview?.rules ?? []
    return [...rows.filter(needsAnswer), ...rows.filter((r) => !needsAnswer(r))]
  }, [preview])

  const unresolved = Array.from(new Map(
    (preview?.rules ?? [])
      .filter((r) => r.status === 'no_product_id')
      .map((r) => [identityOf(r), r]),
  ).values())

  // Columns whose heading names no test this product runs. One entry per
  // (product, heading) — the same heading means a different test on a
  // different part, so each is its own question.
  const unmatchedParams = Array.from(new Map(
    (preview?.rules ?? [])
      .filter((r) => (r.status === 'no_cp_param' || r.status === 'no_param_match')
        && r.product_id !== null)
      .map((r) => [`${r.product_id}|${r.param_name_excel}`, r]),
  ).values())

  // Keyed on the panel's own target rather than the page's 廠區 filter: the
  // template carries each product's real parameter names and CP limits, so the
  // one worth filling in is the one for the site this import is going to.
  const exportTemplate = async () => {
    setExporting(true); setError('')
    const res = await exportRules(isAdmin ? target || undefined : undefined, i18n.language)
    setExporting(false)
    if (!res.ok) setError(t('rules.exportFailed', { error: res.error }))
  }

  return (
    <div className="bg-bg-card border border-border-light p-6 mb-6">
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-base font-heading font-bold text-text-primary">{t('rules.importTitle')}</h3>
        <button onClick={onDone} className="p-1 text-text-muted hover:text-text-primary cursor-pointer"><X size={16} /></button>
      </div>

      {/* Destination and file on one row: both are "what am I importing and
          where", and splitting them gave a three-row panel for two choices. */}
      {/* An offer, not a gate: upload a new sheet, or pick up the one still
          waiting. Either settles the outstanding rows — a fuller sheet answers
          them as surely as the dropdowns do. */}
      {unfinished && !preview && !resuming && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3
                        border border-border-light bg-bg-page px-4 py-2.5">
          <span className="flex items-center gap-2 text-[13px] text-text-secondary">
            <AlertTriangle size={15} className="shrink-0 text-warning" />
            {t('rules.resumeUnfinished', {
              count: countQuestions(unfinished.rows), file: unfinished.fileName,
            })}
          </span>
          <span className="flex shrink-0 items-center gap-2">
            <button onClick={dismissUnfinished}
                    className="px-3 py-1.5 text-[13px] text-text-secondary hover:text-text-primary">
              {t('rules.resumeDismiss')}
            </button>
            <button onClick={() => { setResuming(true); void resumeUnfinished() }}
                    className="flex items-center gap-1.5 bg-accent px-4 py-1.5 text-[13px]
                               text-white hover:bg-accent/90 disabled:opacity-50">
              {t('rules.resumeContinue')}
            </button>
          </span>
        </div>
      )}

      {!preview && !success && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <span className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
            {t('rules.importTarget')}
          </span>
          {isAdmin ? (
            <Select
              className="w-32"
              placeholder={t('rules.importTargetPick')}
              value={target}
              onChange={setTarget}
              options={siteOptions('').slice(1)}
            />
          ) : (
            <span className={`px-2 py-0.5 text-[12px] font-semibold ${siteTone(userDomain)}`}>
              {siteLabel(userDomain)}
            </span>
          )}
          <span className="mx-1 h-5 w-px bg-border-light" />
          <input
            ref={fileRef}
            type="file"
            accept=".xlsx,.xls"
            className="hidden"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
          {/* The sheet that goes out is the one that comes back, so the way
              to get it belongs on the row where the sheet is chosen — not in
              the page header, where it read as a fourth unrelated action. */}
          <button
            onClick={exportTemplate}
            disabled={exporting || (isAdmin && !target)}
            title={t('rules.exportHint')}
            className="flex items-center gap-1.5 px-3 py-2 text-sm text-text-secondary
                       hover:text-accent cursor-pointer disabled:opacity-40
                       disabled:cursor-not-allowed"
          >
            {exporting
              ? <Loader2 size={14} className="animate-spin" />
              : <Download size={14} />}
            {t('rules.exportExcel')}
          </button>
          <button
            onClick={() => fileRef.current?.click()}
            className="px-4 py-2 border border-border-light text-sm text-text-secondary hover:bg-bg-page cursor-pointer"
          >
            {file ? file.name : t('rules.importSelectFile')}
          </button>
          <button
            onClick={handleUpload}
            // No destination, no import — the server refuses it anyway, and a
            // button that posts only to fail is worse than one that waits.
            disabled={!file || uploading || (isAdmin && !target)}
            className="flex items-center gap-2 px-4 py-2 bg-accent text-white text-sm font-medium hover:bg-accent/90 cursor-pointer disabled:opacity-50"
          >
            {uploading ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}
            {uploading ? t('rules.importUploading') : t('rules.importUpload')}
          </button>
          {isAdmin && !target && (
            <span className="flex items-center gap-1.5 text-[12px] text-warning">
              <AlertTriangle size={13} /> {t('rules.importTargetRequired')}
            </span>
          )}
        </div>
      )}

      {/* Messages */}
      {error && (
        <div className="mt-3 px-4 py-2 bg-red-50 border border-red-200 text-red-700 text-sm rounded">
          {t('rules.importError')}: {error}
        </div>
      )}
      {/* One line. It used to carry a paragraph explaining that the leftovers
          could be finished later and how to get back to them, plus a link to
          every product touched — fourteen of them after an ordinary import.
          None of it was read: the rows needing an answer are on screen right
          below, which is where someone looks anyway. */}
      {success && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3
                        border border-success/30 bg-badge-pass px-4 py-2.5">
          <span className="flex items-center gap-2 text-sm font-medium text-success">
            <CheckCircle size={16} className="shrink-0" />
            {success}
            {leftover > 0 && (
              <span className="font-normal text-text-secondary">
                {t('rules.importLeftover', { count: leftoverQuestions })}
              </span>
            )}
          </span>
          {leftover === 0 && (
            <button
              onClick={onDone}
              className="shrink-0 bg-accent px-5 py-1.5 font-heading text-[11px] font-bold
                         uppercase tracking-[1px] text-white hover:bg-accent/90"
            >
              {t('rules.importDone')}
            </button>
          )}
        </div>
      )}

      {/* Preview table */}
      {preview && (
        <>
          <div className="mb-3 flex items-center gap-4 text-sm">
            <span className="text-green-700 font-medium">{t('rules.importReady', { count: preview.ready_count })}</span>
            {preview.warning_count > 0 && (
              <span className="text-amber-700 font-medium">{t('rules.importWarnings', { count: preview.warning_count })}</span>
            )}
            <span className="text-text-muted">({preview.sheets_parsed.join(', ')})</span>
          </div>

          {/* The count, and nothing else: the questions themselves are asked in
              the table below, in the cell that is empty because of them. A
              separate panel listing them again was the same six rows twice. */}
          {(unresolved.length > 0 || unmatchedParams.length > 0) && (
            <div className="mb-3 flex items-start gap-2.5 border border-warning/40
                            bg-badge-warn px-4 py-2.5">
              <AlertTriangle size={15} className="mt-0.5 shrink-0 text-warning" />
              <p className="text-[12.5px] leading-relaxed text-text-secondary">
                <span className="font-semibold text-warning">
                  {/* Both numbers. One unidentified model can account for
                      five rows, and "1 項" over five rows reads as a miscount
                      rather than as one answer settling all of them. */}
                  {t('rules.confirmTitle', {
                    count: unresolved.length + unmatchedParams.length,
                    rows: preview.rules.filter((r) => NEEDS_ANSWER.includes(r.status)).length,
                  })}
                </span>
                {' '}
                {t('rules.confirmHint')}
              </p>
            </div>
          )}



          {/* Three statuses that all end in "imported" need separating by what
              they cost, not by what they are called. */}
          <p className="mb-2 text-[12px] leading-relaxed text-text-muted">
            {t('rules.importLegend')}
          </p>
          <p className="mb-2 text-[12.5px] text-text-secondary">
            {t('rules.importPlan', plan)}
            <span className="ml-2 text-[12px] text-text-muted">{t('rules.importBlankKeeps')}</span>
          </p>

          <div className="border border-border-light overflow-auto max-h-[400px]">
            <table className="w-full text-left text-sm">
              {/* z-20: the row controls scroll *under* the header. Without it a
                  dropdown trigger slid over the column names on the way past. */}
              <thead className="bg-bg-page sticky top-0 z-20">
                <tr className="border-b-2 border-border-light">
                  <th className="w-10 py-2 pl-3 pr-1">
                    <input
                      type="checkbox"
                      checked={allChosen}
                      disabled={choosable.length === 0}
                      onChange={() => setSkipped(allChosen
                        ? new Set(choosable.map(rowKey)) : new Set())}
                    />
                  </th>
                  <th className="px-3 py-2 text-xs font-semibold text-text-muted uppercase tracking-[1px]" />
                  <th className="px-3 py-2 text-xs font-semibold text-text-muted uppercase tracking-[1px]">{t('rules.importColProduct')}</th>
                  <th className="px-3 py-2 text-xs font-semibold text-text-muted uppercase tracking-[1px]">{t('rules.importColVendor')}</th>
                  <th className="px-3 py-2 text-xs font-semibold text-text-muted uppercase tracking-[1px]">{t('rules.importColExcelParam')}</th>
                  <th className="px-3 py-2 text-xs font-semibold text-text-muted uppercase tracking-[1px]">{t('rules.importColMatchedParam')}</th>
                  <th className="px-3 py-2 text-xs font-semibold text-text-muted uppercase tracking-[1px] text-center">{t('rules.importColConfidence')}</th>
                  <th className="px-3 py-2 text-xs font-semibold text-text-muted uppercase tracking-[1px] text-right">{L.cp}</th>
                  <th className="px-3 py-2 text-xs font-semibold text-text-muted uppercase tracking-[1px] text-right">{L.tmtt}</th>
                  <th className="px-3 py-2 text-xs font-semibold text-text-muted uppercase tracking-[1px] text-right">{L.special}</th>
                </tr>
              </thead>
              <tbody>
                {orderedRules.map((row, i) => (
                  <ImportPreviewRow
                    key={i}
                    row={row}
                    t={t}
                    selectable={eligible(row) && row.change !== 'same'}
                    checked={!skipped.has(rowKey(row))}
                    onToggle={() => setSkipped((prev) => {
                      const next = new Set(prev)
                      const k = rowKey(row)
                      if (next.has(k)) next.delete(k)
                      else next.add(k)
                      return next
                    })}
                    resolvedAs={resolved[identityOf(row)]?.product_code}
                    mappedTo={paramPicks[`${row.product_id}|${row.param_name_excel}`]}
                    productOptions={candidates
                      .filter((p) => (!row.vendor_code || p.vendor_code === row.vendor_code)
                        && p.product_code && !p.product_code.endsWith('_default'))
                      .map((p) => p.product_code)}
                    paramOptions={productParams[row.product_id ?? 0] ?? []}
                    // Keyed on the part, not the row: answering once settles
                    // every row of the same model at the same time.
                    onPickProduct={(code) => {
                      const key = identityOf(row)
                      const hit = candidates.find(
                        (p) => p.product_code === code
                          && (!row.vendor_code || p.vendor_code === row.vendor_code))
                      setResolved((prev) => {
                        const next = { ...prev }
                        if (!code) delete next[key]
                        else next[key] = hit ?? {
                          id: 0, product_code: code, vendor_code: row.vendor_code,
                          vendor_id: 0, vendor_name: '', domain: target || null,
                        }
                        return next
                      })
                    }}
                    onPickParam={(name) => setParamPicks((prev) => {
                      const next = { ...prev }
                      const key = `${row.product_id}|${row.param_name_excel}`
                      if (name) next[key] = name
                      else delete next[key]
                      return next
                    })}
                  />
                ))}
              </tbody>
            </table>
          </div>

          {/* Right, with the cancel before it — the same order as every other
              pair of actions in the app. */}
          <div className="mt-4 flex items-center justify-end gap-2">
            <button
              onClick={onDone}
              className="px-5 py-2 text-sm text-text-secondary hover:text-text-primary cursor-pointer"
            >
              {t('rules.importCancel')}
            </button>
            <button
              onClick={handleConfirm}
              disabled={confirming || readyRows.length === 0}
              className="flex items-center gap-2 bg-accent px-5 py-2 text-sm font-medium text-white
                         hover:bg-accent/90 cursor-pointer disabled:opacity-50"
            >
              {confirming ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
              {confirming ? t('rules.importConfirming')
                : leftover > 0 ? t('rules.importRemaining', { count: readyRows.length })
                  : t('rules.importConfirm')}
            </button>
          </div>
        </>
      )}
    </div>
  )
}

function ImportPreviewRow({
  row, t, resolvedAs, mappedTo, productOptions, paramOptions,
  onPickProduct, onPickParam, selectable, checked, onToggle,
}: {
  row: RulePreviewRow
  t: (k: string, o?: Record<string, unknown>) => string
  /** Has something to change and could go in now, so it can be unticked. */
  selectable?: boolean
  checked?: boolean
  onToggle?: () => void
  /** Set once a person has said which product this row's 型號 is. */
  resolvedAs?: string
  /** Set once a person has said which test this row's column heading is. */
  mappedTo?: string
  productOptions?: string[]
  paramOptions?: string[]
  onPickProduct?: (code: string) => void
  onPickParam?: (name: string) => void
}) {
  const needsParam = row.status === 'no_cp_param' || row.status === 'no_param_match' 
  const isGood = IMPORTABLE_STATUSES.includes(row.status) || !!resolvedAs || !!mappedTo
  const bgClass = isGood ? '' : 'bg-red-50/50'

  // One level's two bounds, as they will be after this row: a bound the sheet
  // changes reads old → new, one it leaves blank shows the number that stays.
  const level = (lo: 'q1_lower' | 'q2_lower' | 'q3_lower', hi: 'q1_upper' | 'q2_upper' | 'q3_upper') => {
    const cur = row.current
    const changed = row.changed_fields ?? []
    const bound = (f: typeof lo | typeof hi) => {
      const next = row[f]
      if (!cur) return <span>{next ?? '—'}</span>
      if (changed.includes(f)) {
        return (
          <span className="whitespace-nowrap">
            <span className="text-text-muted line-through">{cur[f] ?? '—'}</span>
            <span className="mx-0.5 text-text-muted">→</span>
            <span className="font-semibold text-accent">{next}</span>
          </span>
        )
      }
      return <span className="text-text-muted">{cur[f] ?? '—'}</span>
    }
    if (!cur && row[lo] == null && row[hi] == null) return <span className="text-text-muted">—</span>
    if (cur && cur[lo] == null && cur[hi] == null && !changed.includes(lo) && !changed.includes(hi)) {
      return <span className="text-text-muted">—</span>
    }
    return <span>[{bound(lo)}, {bound(hi)}]</span>
  }

  // An answered row shows what it will actually do, not the problem it had
  // before the answer. Leaving the old status up made the panel above look
  // like it had done nothing.
  const effective = resolvedAs || mappedTo
    ? (row.status === 'no_product_id' ? 'auto_create' : 'ready')
    : row.status

  return (
    <tr className={`border-b border-border-light ${bgClass} ${row.change === 'same' ? 'opacity-55' : ''}`}>
      <td className="py-2 pl-3 pr-1">
        {selectable && <input type="checkbox" checked={!!checked} onChange={onToggle} />}
      </td>
      <td className="px-3 py-2 whitespace-nowrap">
        {row.change === 'same'
          ? <span className="text-[11px] text-text-muted">{t('rules.importNoChange')}</span>
          : <StatusBadge status={effective} t={t} />}
      </td>
      <td className="px-3 py-2 font-medium">
        {row.status === 'no_product_id' && onPickProduct ? (
          // Asked where the answer belongs: this cell is blank *because* the
          // model is unknown, so the control goes in it rather than in a panel
          // that repeats the row above the table.
          <span className="flex flex-col gap-1">
            <span className="font-mono text-[11.5px] text-text-muted">{row.product_code}</span>
            <SearchSelect
              className="w-[190px]"
              placeholder={t('rules.identifyPick')}
              allowCustom
              customLabel={(q) => t('rules.identifyCreate', { code: q })}
              items={productOptions ?? []}
              value={resolvedAs ?? ''}
              onChange={onPickProduct}
            />
          </span>
        ) : resolvedAs ? (
          <span className="flex items-center gap-1.5">
            <span className="text-text-muted line-through">{row.product_code}</span>
            <span className="text-text-muted">→</span>
            <span className="text-text-primary">{resolvedAs}</span>
          </span>
        ) : (
          <span className="text-text-primary">{row.product_code}</span>
        )}
      </td>
      <td className="px-3 py-2 text-text-secondary">{row.vendor_code}</td>
      <td className="px-3 py-2 text-text-secondary font-mono text-xs">{row.param_name_excel}</td>
      <td className="px-3 py-2 font-mono text-xs">
        {needsParam && onPickParam ? (
          <SearchSelect
            className="w-[190px]"
            placeholder={t('rules.mapParamPick')}
            allowCustom
            customLabel={(q) => t('rules.mapParamCreate', { name: q })}
            items={paramOptions ?? []}
            value={mappedTo ?? ''}
            onChange={onPickParam}
          />
        ) : mappedTo
          ? <span className="text-accent">{mappedTo}</span>
          : row.param_name_matched
            ? (
              <span className="flex items-center gap-1.5">
                {/* The rename is stated before it happens: without it the row
                    reads as an ordinary update and the old name just vanishes. */}
                {row.rename_from && (
                  <>
                    <span className="text-text-muted line-through">{row.rename_from}</span>
                    <span className="text-text-muted">→</span>
                  </>
                )}
                <span className="text-text-primary">{row.param_name_matched}</span>
              </span>
            )
            : <span className="text-text-muted italic">—</span>}
      </td>
      <td className="px-3 py-2 text-center">
        {mappedTo || resolvedAs ? (
          <span className="text-xs font-medium text-green-700">
            {t('rules.importByHand')}
          </span>
        ) : row.match_confidence > 0 ? (
          <span className={`text-xs font-medium ${row.match_confidence >= 0.95 ? 'text-green-700' : row.match_confidence >= 0.8 ? 'text-amber-700' : 'text-red-700'}`}>
            {Math.round(row.match_confidence * 100)}%
          </span>
        ) : (
          <span className="text-text-muted">—</span>
        )}
      </td>
      <td className="px-3 py-2 text-right text-xs text-text-secondary">{level('q1_lower', 'q1_upper')}</td>
      <td className="px-3 py-2 text-right text-xs text-text-secondary">{level('q2_lower', 'q2_upper')}</td>
      <td className="px-3 py-2 text-right text-xs text-text-secondary">{level('q3_lower', 'q3_upper')}</td>
    </tr>
  )
}

/* ------------------------------------------------------------------ */
/* Rule group card                                                     */
/* ------------------------------------------------------------------ */

interface RuleGroup {
  productId: number
  productCode: string
  /** What people call it; the code stays the key. */
  displayName?: string | null
  vendorCode: string | null
  domain?: string | null
  rules: ReviewRule[]
}

function RuleGroupCard({
  group,
  expanded,
  onToggle,
  addingNew,
  onAddClick,
  onAddCancel,
  onSaved,
  onDeletedRule,
  onDeleteGroup,
  onSiteChange,
  onCopyToSite,
  onRename,
  vendors,
  onVendorChange,
  onCpAdopted,
  unset,
  cpCount,
  ready,
}: {
  group: RuleGroup
  expanded: boolean
  /** Parameters this product is known to measure that carry no rule. Worked
   *  out once for the page rather than per card: the badge has to be legible
   *  without opening anything. */
  unset: string[]
  /** How many tests its CP files report. Zero is its own situation — the
   *  rules on screen have nothing to be checked against — and reads very
   *  differently from "everything is covered". */
  cpCount: number
  /** Whether both sources behind `unset` have arrived. Until they have there
   *  is no number worth showing, only one worth getting wrong. */
  ready: boolean
  onToggle: () => void
  addingNew: boolean
  onAddClick: () => void
  onAddCancel: () => void
  onSaved: (r: ReviewRule) => void
  onDeletedRule: (id: number) => void
  onDeleteGroup: () => void
  onSiteChange: (domain: string | null) => void
  onCopyToSite: (domain: string | null) => Promise<void>
  onRename: (name: string | null) => Promise<void>
  /** Vendors this site may move the 型號 to. */
  vendors: Vendor[]
  onVendorChange: (vendor: Vendor) => void
  /** CP 規格庫 adopted limits: the rules on screen are stale. */
  onCpAdopted: () => void
}) {
  const [cpOpen, setCpOpen] = useState(false)
  // 強茂 PAT: the button shows only where the site has PAT on.
  const [patOpen, setPatOpen] = useState(false)
  const [specOpen, setSpecOpen] = useState(false)
  const [patOn, setPatOn] = useState(false)
  useEffect(() => {
    let live = true
    if (group.domain) patSettingsFor(group.domain).then((s) => { if (live) setPatOn(!!s?.enabled) })
    return () => { live = false }
  }, [group.domain])
  const { t } = useTranslation('settings')
  const userDomain = useAuthStore((s) => s.user?.domain)
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin')
  // Every parameter this product is known by, from both places that can name
  // one: the tests its CP files report, and the packaging specs recorded for
  // it. Asked for only once the card is open — one request per expanded
  // product, not per product on the page.
  // Which unset parameter is being filled in. One at a time, because the row
  // it opens is the same editor the rest of the table uses.
  const [filling, setFilling] = useState<string | null>(null)

  return (
    <div className="bg-bg-card border border-border-light">
      <div
        className="flex items-center gap-3 px-4 py-3 cursor-pointer hover:bg-bg-page select-none"
        onClick={onToggle}
      >
        <div className="text-text-muted shrink-0">
          {expanded ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
        </div>
        {/* A control, not just a badge: a 型號 read with the wrong vendor's
            template lands under that vendor, and nothing else can move it. */}
        <span className="shrink-0" onClick={(e) => e.stopPropagation()}
              title={t('rules.changeVendorHint')}>
          <Select
            size="sm"
            className="w-[128px] [&>button]:bg-accent/10 [&>button]:text-accent [&>button]:font-semibold"
            value={vendors.find((v) => v.code === group.vendorCode)?.id.toString() ?? ''}
            onChange={(v) => {
              const target = vendors.find((x) => x.id.toString() === v)
              if (target && target.code !== group.vendorCode) onVendorChange(target)
            }}
            options={vendors.map((v) => ({ value: v.id.toString(), label: `${v.code} — ${v.name}` }))}
            placeholder={group.vendorCode ?? '—'}
          />
        </span>
        {/* A product with no 廠區 is not shared — it is invisible to every
            site user, admins included only because they bypass the filter. So
            this is a control, not a badge, and it says so when unset. */}
        <span
          className="shrink-0"
          onClick={(e) => e.stopPropagation()}
          title={t('rules.productSiteHint')}
        >
          {/* Administrators only. A site user's own 廠區 is implicit in
              everything they do here; the control is theirs to read. */}
          {isAdmin ? (
            <Select
              size="sm"
              className={`w-[106px] ${group.domain ? '' : '[&>button]:border-warning/50 [&>button]:bg-badge-warn'}`}
              value={group.domain ?? ''}
              onChange={(v) => onSiteChange(v || null)}
              options={assignableSiteOptions(t('rules.productSiteNone'), userDomain, true)}
            />
          ) : (
            <span className={`px-1.5 py-0.5 text-[10px] font-semibold ${
              group.domain ? siteTone(group.domain) : 'bg-badge-warn text-warning'
            }`}>
              {group.domain ? siteLabel(group.domain) : t('rules.productSiteNone')}
            </span>
          )}
        </span>
        <ProductNameEditor code={group.productCode} name={group.displayName ?? null}
                           onRename={onRename} />
        <span className="text-xs text-text-muted">
          {t('rules.rulesCount', { count: group.rules.length })}
        </span>
        {/* Beside the rule count, not over by the delete button: it qualifies
            that number — "6 rules, and 21 things with none" — and read from
            the far right it was just another control. */}
        {ready && unset.length > 0 && (
          <span
            title={t('rules.unsetHint', { count: unset.length })}
            className="whitespace-nowrap bg-badge-warn px-1.5 py-0.5 text-[10px] font-semibold text-warning"
          >
            {t('rules.unsetBadge', { count: unset.length })}
          </span>
        )}
        <div className="ml-auto flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
          <button
            onClick={() => setCpOpen(true)}
            className="p-1.5 text-text-muted hover:text-accent cursor-pointer"
            title={t('specSrc.cpButton')}
          >
            <Library size={14} />
          </button>
          {/* 三廠: any 型號 whose chip the ERP 用料表 knows can draw its specs
              from the 測規; the modal says so when it cannot. */}
          <button onClick={() => setSpecOpen(true)} className="p-1.5 text-text-muted hover:text-accent cursor-pointer"
                  title={t('specSrc.fromSpec')}>
            <Wand2 size={14} />
          </button>
          {specOpen && (
            <SpecProposalModal productId={group.productId} label={group.displayName || group.productCode}
                               onClose={() => setSpecOpen(false)} onDone={onCpAdopted} />
          )}
          {patOn && (
            <button onClick={() => setPatOpen(true)} className="p-1.5 text-text-muted hover:text-accent cursor-pointer"
                    title={t('pat.button')}>
              <Activity size={14} />
            </button>
          )}
          {patOpen && (
            <PatModal productId={group.productId} site={group.domain ?? ''}
                      label={group.displayName || group.productCode} onClose={() => setPatOpen(false)} />
          )}
          {cpOpen && (
            <CpLibraryModal productId={group.productId}
                            label={group.displayName || group.productCode}
                            onClose={() => setCpOpen(false)}
                            onDone={onCpAdopted} />
          )}
          <CopyToSiteButton
            currentDomain={group.domain}
            label={group.productCode}
            onCopy={(domain) => onCopyToSite(domain)}
          />
          <button
            onClick={onAddClick}
            className="p-1.5 text-text-muted hover:text-accent cursor-pointer"
            title={t('rules.addRule')}
          >
            <Plus size={14} />
          </button>
          <button
            onClick={onDeleteGroup}
            className="p-1.5 text-text-muted hover:text-danger cursor-pointer"
            title={t('rules.deleteAllRulesTitle')}
          >
            <Trash2 size={14} />
          </button>
        </div>
      </div>
      {expanded && (
        <div className="overflow-auto border-t border-border-light">
          <table className="w-full text-left">
            <thead className="bg-bg-page">
              <tr className="border-b-2 border-border-light">
                <th className="px-4 py-2.5 text-xs font-semibold text-text-muted uppercase tracking-[1px]">
                  {t('rules.paramName')}
                </th>
                {LIMIT_KEYS.map(({ labelKey }) => (
                  <th key={labelKey} className="px-3 py-2.5 text-xs font-semibold text-text-muted uppercase tracking-[1px] text-right">
                    {t(`rules.${labelKey}`)}
                  </th>
                ))}
                <th className="px-3 py-2.5 w-16" />
              </tr>
            </thead>
            <tbody>
              {group.rules.length === 0 && !addingNew && (
                <tr>
                  <td colSpan={8} className="px-4 py-6 text-sm text-text-muted text-center">
                    {t('rules.noRules')}
                  </td>
                </tr>
              )}
              {group.rules.map((rule) => (
                <RuleRow
                  key={rule.id}
                  rule={rule}
                  productId={group.productId}
                  onSaved={onSaved}
                  onDeleted={() => onDeletedRule(rule.id)}
                />
              ))}
              {addingNew && (
                <RuleRow
                  rule={null}
                  productId={group.productId}
                  onSaved={(r) => {
                    onSaved(r)
                    onAddCancel()
                  }}
                  onDeleted={onAddCancel}
                />
              )}
              {/* Always says where this product stands, because an empty
                  result and a broken feature look identical. "Nothing to add"
                  and "nothing is known yet" are different answers and both
                  are worth more than a blank space. */}
              <tr className="border-t-2 border-border-light bg-bg-page/60">
                <td colSpan={8} className="px-4 py-1.5 text-[11px] text-text-muted">
                  {!ready
                    ? t('rules.unsetLoading')
                    : unset.length > 0
                      ? t('rules.unsetHint', { count: unset.length })
                      : cpCount === 0
                        ? t('rules.unsetNoCp', { rules: group.rules.length })
                        : t('rules.unsetAllCovered', { count: cpCount })}
                </td>
              </tr>
              {unset.map((name) => (
                filling === name ? (
                  <RuleRow
                    key={`fill-${name}`}
                    rule={null}
                    productId={group.productId}
                    presetParam={name}
                    onSaved={(r) => { onSaved(r); setFilling(null) }}
                    onDeleted={() => setFilling(null)}
                  />
                ) : (
                  <tr key={`unset-${name}`} className="border-b border-border-light bg-bg-page/30">
                    <td className="px-4 py-2 text-sm text-text-muted">{name}</td>
                    {LIMIT_KEYS.map(({ key }) => (
                      <td key={key} className="px-3 py-2 text-right text-sm text-text-muted">—</td>
                    ))}
                    <td className="px-3 py-2 text-right">
                      <button
                        onClick={() => setFilling(name)}
                        className="whitespace-nowrap border border-border-light px-2 py-0.5
                                   text-[11px] text-text-secondary hover:bg-bg-card
                                   hover:text-accent cursor-pointer"
                      >
                        {t('rules.unsetSet')}
                      </button>
                    </td>
                  </tr>
                )
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* Matrix (pivot) view modal                                           */
/* ------------------------------------------------------------------ */

/** Where a cell editor is anchored, and what it is editing. */
interface MatrixTarget {
  productId: number
  productCode: string
  param: string
  /** Null when the grid shows a slash there: this product has no rule for
   *  that parameter yet, and saving creates one. */
  rule: ReviewRule | null
  x: number
  y: number
}

/* Roughly what the panel measures. Only used to keep it on screen — being a
   few pixels out moves it a few pixels, which nobody notices. */
const EDITOR_W = 340
const EDITOR_H = 290

/**
 * One rule's six limits, edited where they are read.
 *
 * A cell is 60px wide, so the obvious thing — turn the cell into an input —
 * would have people typing a limit into a box narrower than the number. The
 * unit that actually makes sense is the rule: one product, one parameter, six
 * limits, which is exactly what the row editor in the list below edits and
 * exactly what `PUT /rules/{id}` takes. So a cell opens that, in place.
 *
 * Saving goes through the same endpoint as every other edit, so the ruleset
 * version bump and both audit records happen without this screen knowing
 * anything about them.
 */
function MatrixCellEditor({
  target,
  onClose,
  onSaved,
  onDeleted,
}: {
  target: MatrixTarget
  onClose: () => void
  onSaved: (r: ReviewRule) => void
  onDeleted: (id: number) => void
}) {
  const { t } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const { ask, dialog } = useConfirm()
  const { rule } = target
  const [draft, setDraft] = useState<Record<LimitKey, number | null>>(() => ({
    q1_lower: rule?.q1_lower ?? null, q1_upper: rule?.q1_upper ?? null,
    q2_lower: rule?.q2_lower ?? null, q2_upper: rule?.q2_upper ?? null,
    q3_lower: rule?.q3_lower ?? null, q3_upper: rule?.q3_upper ?? null,
  }))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const left = Math.max(8, Math.min(target.x, window.innerWidth - EDITOR_W - 8))
  const top = Math.max(8, Math.min(target.y, window.innerHeight - EDITOR_H - 8))

  function setLimit(key: LimitKey, raw: string) {
    setDraft((d) => ({ ...d, [key]: raw === '' ? null : Number(raw) }))
  }

  async function save() {
    setSaving(true)
    setError('')
    try {
      const saved = rule
        ? await updateRule(rule.id, { ...rule, ...draft })
        : await createRule({
            product_id: target.productId,
            param_name: target.param,
            ...draft,
          })
      onSaved(saved)
      onClose()
    } catch (e) {
      // Kept open with the message: closing would throw away what they typed,
      // and the usual cause is a limit the server rejected, not a lost cause.
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  function remove() {
    if (!rule) return
    ask({ title: t('rules.confirmDelete'), subject: rule.param_name,
          confirmLabel: tc('actions.delete'), danger: true },
        async () => {
          await deleteRule(rule.id)
          onDeleted(rule.id)
          onClose()
        })
  }

  return (
    <>
      {dialog}
      {/* Clicking anywhere else closes it. Sits under the panel and over the
          grid, so a click meant for another cell does not also open that one.
          Both stay below ConfirmDialog's z-60: the delete confirmation has to
          come out on top of this, or its buttons are behind a transparent
          sheet that closes the editor instead. */}
      <div className="fixed inset-0 z-[55]" onClick={onClose} />
      <div
        className="fixed z-[56] w-[340px] border border-border-light bg-bg-card shadow-lg"
        style={{ left, top }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-2 border-b border-border-light px-3 py-2">
          <div className="min-w-0">
            <div className="truncate font-mono text-[12px] font-bold text-text-primary">
              {target.productCode}
            </div>
            <div className="truncate font-mono text-[11px] text-text-muted">
              {target.param}
            </div>
          </div>
          <button
            onClick={onClose}
            className="shrink-0 p-0.5 text-text-muted hover:text-text-primary cursor-pointer"
          >
            <X size={14} />
          </button>
        </div>

        <div className="grid grid-cols-2 gap-x-3 gap-y-2 px-3 py-3">
          {LIMIT_KEYS.map(({ key, labelKey }) => (
            <label key={key} className="flex flex-col gap-1">
              <span className="text-[10px] font-semibold uppercase tracking-[0.5px] text-text-muted">
                {t(`rules.${labelKey}`)}
              </span>
              <input
                type="number"
                step="any"
                value={draft[key] ?? ''}
                onChange={(e) => setLimit(key, e.target.value)}
                className="w-full border border-border-light bg-bg-page px-2 py-1 text-right text-[12px] tabular-nums text-text-primary outline-none focus:border-accent"
              />
            </label>
          ))}
        </div>

        {error && (
          <p className="px-3 pb-2 text-[11px] text-error">{error}</p>
        )}

        <div className="flex items-center justify-between gap-2 border-t border-border-light px-3 py-2">
          {rule ? (
            <button
              onClick={remove}
              className="flex items-center gap-1 text-[11px] text-text-muted hover:text-error cursor-pointer"
            >
              <Trash2 size={12} /> {tc('actions.delete')}
            </button>
          ) : (
            <span className="text-[11px] text-text-muted">{t('rules.matrixCellNew')}</span>
          )}
          <div className="flex items-center gap-2">
            <button
              onClick={onClose}
              className="px-2.5 py-1 text-[12px] text-text-secondary hover:text-text-primary cursor-pointer"
            >
              {tc('actions.cancel')}
            </button>
            <button
              onClick={save}
              disabled={saving}
              className="flex items-center gap-1.5 bg-accent px-3 py-1 text-[12px] font-medium text-white hover:bg-accent/90 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
            >
              {saving && <Loader2 size={12} className="animate-spin" />}
              {tc('actions.save')}
            </button>
          </div>
        </div>
      </div>
    </>
  )
}

function RulesMatrixModal({
  groups,
  onClose,
  onSaved,
  onDeleted,
}: {
  groups: RuleGroup[]
  onClose: () => void
  onSaved: (r: ReviewRule) => void
  onDeleted: (id: number) => void
}) {
  const { t } = useTranslation('settings')
  // 徐州 read limits here and then went to the list below to change them. The
  // grid is where they already are, so it is where the change belongs.
  const [target, setTarget] = useState<MatrixTarget | null>(null)
  // Which product × parameter the pointer is over. Six cells make up one rule,
  // and highlighting all six says that one click edits the lot.
  // A crosshair, not a cell tint. The matrix is 108 parameters wide and the
  // 型號 is frozen a hundred columns away from whatever is under the pointer,
  // so the two questions it has to keep answering are "which 型號 is this row"
  // and "which 參數 is this column" — one highlight each, lit together.
  const [hoverRow, setHoverRow] = useState<number | null>(null)
  const [hoverCol, setHoverCol] = useState<number | null>(null)
  // Both axes run off-screen here: 189 rules is a wide grid and a tall one, so
  // scrolling to one product or one parameter is the slow way to answer "what
  // is the limit for X". These two pickers cut the grid down to it instead.
  const [selProduct, setSelProduct] = useState('')
  const [selParam, setSelParam] = useState('')

  // "All" has to be an entry in the list, not a separate clear button: the
  // picker shows what is currently chosen, so undoing a choice belongs in the
  // same place the choice was made.
  const allProductsLabel = t('rules.matrixAllProducts')
  const allParamsLabel = t('rules.matrixAllParams')

  const productOptions = useMemo(() => {
    const seen = new Set<string>()
    for (const g of groups) seen.add(g.productCode)
    return [allProductsLabel, ...Array.from(seen).sort()]
  }, [groups, allProductsLabel])

  // Narrowed to the chosen product: offering a parameter it has no limits for
  // would only ever land on an empty table.
  const paramOptions = useMemo(() => {
    const seen = new Set<string>()
    for (const g of groups) {
      if (selProduct && g.productCode !== selProduct) continue
      for (const r of g.rules) seen.add(r.param_name)
    }
    return [allParamsLabel, ...Array.from(seen).sort()]
  }, [groups, selProduct, allParamsLabel])

  function pickProduct(v: string) {
    const next = v === allProductsLabel ? '' : v
    setSelProduct(next)
    // The parameter already chosen may not exist for the new product. Dropping
    // it beats showing an empty grid and making them work out why.
    if (
      selParam &&
      !groups.some(
        (g) =>
          (!next || g.productCode === next) &&
          g.rules.some((r) => r.param_name === selParam),
      )
    ) {
      setSelParam('')
    }
  }

  const { params, rows, totalParams } = useMemo(() => {
    const matched = selProduct
      ? groups.filter((g) => g.productCode === selProduct)
      : groups
    const paramSet = new Set<string>()
    for (const g of matched) {
      for (const r of g.rules) paramSet.add(r.param_name)
    }
    const allParams = Array.from(paramSet).sort()
    const paramsArr = selParam
      ? allParams.filter((p) => p === selParam)
      : allParams
    const rowsArr = matched.map((g) => {
      const byName = new Map<string, ReviewRule>()
      g.rules.forEach((r) => byName.set(r.param_name, r))
      return {
        productId: g.productId,
        vendorCode: g.vendorCode,
        domain: g.domain,
        productCode: g.productCode,
        cells: paramsArr.map((p) => byName.get(p) ?? null),
      }
    })
    // Picking a parameter is asking who has limits for it; a product with none
    // of them would just be a row of slashes.
    const visible = selParam
      ? rowsArr.filter((r) => r.cells.some((c) => c !== null))
      : rowsArr
    return { params: paramsArr, rows: visible, totalParams: allParams.length }
  }, [groups, selProduct, selParam])

  // What the crosshair marks while the editor is open: the rule being
  // edited, not whatever the pointer wandered onto on the way to the panel.
  const pinned = useMemo(
    () => (target
      ? { row: target.productId, col: params.indexOf(target.param) }
      : null),
    [target, params],
  )

  const noValue = t('rules.matrixNoValue')

  function fmt(v: number | null | undefined): string {
    return v == null ? noValue : String(v)
  }

  /** Anchored under the cell that was clicked, so the panel appears where the
   *  eye already is rather than in the middle of the screen. */
  function openCell(
    e: React.MouseEvent<HTMLTableCellElement>,
    row: { productId: number; productCode: string },
    paramIndex: number,
    rule: ReviewRule | null,
  ) {
    const r = e.currentTarget.getBoundingClientRect()
    setTarget({
      productId: row.productId,
      productCode: row.productCode,
      param: params[paramIndex],
      rule,
      x: r.left,
      y: r.bottom + 4,
    })
  }

  function exportCsv() {
    const BOM = '\uFEFF'
    // Row 1: vendor, product, [param repeated 6 times per param]
    const row1 = ['', '', '']
    params.forEach((p) => row1.push(p, '', '', '', '', ''))
    // Row 2: empty, empty, CP-L CP-U TMTT-L TMTT-U 特規-L 特規-U repeated
    const row2 = [t('rules.matrixColVendor'), t('rules.revisionSite'),
                  t('rules.matrixColProduct')]
    params.forEach(() => {
      row2.push(
        t('rules.q1Lower'),
        t('rules.q1Upper'),
        t('rules.q2Lower'),
        t('rules.q2Upper'),
        t('rules.q3Lower'),
        t('rules.q3Upper'),
      )
    })
    const escape = (s: string) => {
      if (s.includes(',') || s.includes('"') || s.includes('\n')) {
        return `"${s.replace(/"/g, '""')}"`
      }
      return s
    }
    const lines = [row1.map(escape).join(','), row2.map(escape).join(',')]
    rows.forEach((row) => {
      const cells: string[] = [
        row.vendorCode ?? '',
        row.domain ? siteLabel(row.domain) : t('rules.productSiteNone'),
        row.productCode,
      ]
      row.cells.forEach((rule) => {
        cells.push(fmt(rule?.q1_lower))
        cells.push(fmt(rule?.q1_upper))
        cells.push(fmt(rule?.q2_lower))
        cells.push(fmt(rule?.q2_upper))
        cells.push(fmt(rule?.q3_lower))
        cells.push(fmt(rule?.q3_upper))
      })
      lines.push(cells.map(escape).join(','))
    })
    const blob = new Blob([BOM + lines.join('\n')], {
      type: 'text/csv;charset=utf-8',
    })
    downloadBlob(
      blob, `review-rules-matrix-${new Date().toISOString().slice(0, 10)}.csv`)
  }

  const subColLabels = [
    t('rules.q1Lower'),
    t('rules.q1Upper'),
    t('rules.q2Lower'),
    t('rules.q2Upper'),
    t('rules.q3Lower'),
    t('rules.q3Upper'),
  ]
  const subColKeys: (keyof ReviewRule)[] = [
    'q1_lower', 'q1_upper', 'q2_lower', 'q2_upper', 'q3_lower', 'q3_upper',
  ]

  // One source of truth for the frozen columns. Each sticky offset is the
  // running sum of the widths before it; when the two disagree the frozen
  // block stops short of where the parameter columns begin and eats the left
  // edge of the first "CP lower" column.
  const W_VENDOR = 48
  const W_SITE = 92
  const W_PRODUCT = 168
  const LEFT_SITE = W_VENDOR
  const LEFT_PRODUCT = W_VENDOR + W_SITE

  return (
    <div
      className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-6"
      onClick={onClose}
    >
      <div
        className="bg-bg-card w-full max-w-[95vw] max-h-[90vh] flex flex-col border border-border-light"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border-light shrink-0">
          <div>
            <h3 className="text-base font-heading font-bold text-text-primary">
              {t('rules.matrixTitle')}
            </h3>
            <p className="text-xs text-text-muted mt-0.5">{t('rules.matrixDesc')}</p>
          </div>
          <div className="flex items-center gap-2 ml-auto">
            <SearchSelect
              className="w-52"
              items={productOptions}
              value={selProduct || allProductsLabel}
              onChange={pickProduct}
              searchPlaceholder={t('rules.filterProduct')}
            />
            <SearchSelect
              className="w-52"
              items={paramOptions}
              value={selParam || allParamsLabel}
              onChange={(v) => setSelParam(v === allParamsLabel ? '' : v)}
              searchPlaceholder={t('rules.filterParam')}
            />
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={exportCsv}
              disabled={rows.length === 0 || params.length === 0}
              className="flex items-center gap-2 px-3 py-1.5 bg-accent text-white text-sm font-medium hover:bg-accent/90 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <Download size={14} /> {t('rules.matrixExportCsv')}
            </button>
            <button
              onClick={onClose}
              className="p-1.5 text-text-muted hover:text-text-primary cursor-pointer"
              title={t('rules.matrixClose')}
            >
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-auto min-h-0">
          {rows.length === 0 || params.length === 0 ? (
            <div className="p-12 text-center text-sm text-text-muted">
              {selProduct || selParam
                ? t('rules.matrixNoMatch')
                : t('rules.matrixNoRules')}
            </div>
          ) : (
            <table className="text-xs border-collapse" style={{ tableLayout: 'fixed' }}>
              <colgroup>
                <col style={{ width: `${W_VENDOR}px` }} />
                <col style={{ width: `${W_SITE}px` }} />
                <col style={{ width: `${W_PRODUCT}px` }} />
                {params.map((p) => (
                  <Fragment key={`cg-${p}`}>
                    <col style={{ width: '60px' }} />
                    <col style={{ width: '60px' }} />
                    <col style={{ width: '60px' }} />
                    <col style={{ width: '60px' }} />
                    <col style={{ width: '60px' }} />
                    <col style={{ width: '60px' }} />
                  </Fragment>
                ))}
              </colgroup>
              <thead className="sticky top-0 z-20">
                {/* Row 1: param names (span 6 sub-cols each) */}
                <tr className="bg-bg-page">
                  <th
                    className="sticky z-30 bg-bg-page px-1.5 py-2 text-[11px] font-semibold text-text-muted uppercase tracking-[1px] whitespace-nowrap text-left overflow-hidden"
                    rowSpan={2}
                    style={{ left: 0, boxShadow: 'inset -1px 0 0 var(--color-border-light)' }}
                  >
                    {t('rules.matrixColVendor')}
                  </th>
                  {/* Whose limits these are. A matrix spanning sites is
                      unreadable without it, and the CSV leaves the screen. */}
                  <th
                    className="sticky z-30 bg-bg-page px-2 py-2 text-[11px] font-semibold text-text-muted uppercase tracking-[1px] whitespace-nowrap text-left"
                    rowSpan={2}
                    style={{ left: LEFT_SITE }}
                  >
                    {t('rules.revisionSite')}
                  </th>
                  <th
                    className="sticky z-30 bg-bg-page px-2 py-2 text-[11px] font-semibold text-text-muted uppercase tracking-[1px] whitespace-nowrap text-left"
                    rowSpan={2}
                    style={{
                      left: LEFT_PRODUCT,
                      boxShadow: 'inset -2px 0 0 var(--color-border-light)',
                    }}
                  >
                    {t('rules.matrixColProduct')}
                  </th>
                  {params.map((p, pi) => (
                    <th
                      key={p}
                      colSpan={6}
                      className={`px-3 py-2 text-[11px] font-mono font-semibold text-center whitespace-nowrap border-b border-border-light ${
                        hoverCol === pi ? 'bg-accent text-white' : 'text-text-primary'
                      } ${
                        pi < params.length - 1 ? 'border-r-2 border-border-light' : ''
                      }`}
                    >
                      {p}
                    </th>
                  ))}
                </tr>
                {/* Row 2: CP-L CP-U TMTT-L TMTT-U 特規-L 特規-U repeated */}
                <tr className="bg-bg-page">
                  {params.map((p, pi) => (
                    <Fragment key={`sub-${p}`}>
                      {subColLabels.map((lbl, si) => (
                        <th
                          key={`${p}-sub-${si}`}
                          className={`px-2 py-1.5 text-[10px] font-semibold tracking-wide whitespace-nowrap text-right border-b-2 border-border-light ${
                            hoverCol === pi
                              ? 'bg-accent/20 text-accent'
                              : 'text-text-muted'
                          } ${
                            si === 5 && pi < params.length - 1
                              ? 'border-r-2 border-border-light'
                              : ''
                          }`}
                        >
                          {lbl}
                        </th>
                      ))}
                    </Fragment>
                  ))}
                </tr>
              </thead>
              {/* Cleared here rather than per cell: leaving one cell for the
                  next fires leave after enter, so a per-cell handler puts the
                  crosshair out on every move across the row. */}
              <tbody onMouseLeave={() => { setHoverRow(null); setHoverCol(null) }}>
                {rows.map((row) => {
                  // While the editor is open the cross is pinned to what it
                  // edits and stops following the pointer: reaching the panel
                  // means leaving the table, and a cross that went out on the
                  // way there would be out for the whole edit — which is when
                  // "which 型號, which 參數" is worth most.
                  const rowLit = pinned
                    ? pinned.row === row.productId
                    : hoverRow === row.productId
                  // The frozen columns are opaque, so a background on the <tr>
                  // never reaches them — they have to be told themselves, and
                  // they are the half of the crosshair that matters most.
                  const frozenBg = rowLit ? 'bg-accent/20' : 'bg-bg-card'
                  const litRow = () => { setHoverRow(row.productId); setHoverCol(null) }
                  return (
                  <tr
                    key={row.productId}
                    className={`border-b border-border-light ${rowLit ? 'bg-accent/10' : ''}`}
                  >
                    <td
                      onMouseEnter={litRow}
                      className={`sticky z-10 ${frozenBg} px-1.5 py-1.5 whitespace-nowrap overflow-hidden`}
                      style={{
                        left: 0,
                        boxShadow: rowLit
                          ? 'inset 3px 0 0 var(--color-accent), inset -1px 0 0 var(--color-border-light)'
                          : 'inset -1px 0 0 var(--color-border-light)',
                      }}
                    >
                      {row.vendorCode ? (
                        <span className="px-1 py-0.5 bg-accent/10 text-accent text-[10px] font-semibold rounded">
                          {row.vendorCode}
                        </span>
                      ) : (
                        <span className="text-text-muted">—</span>
                      )}
                    </td>
                    <td
                      onMouseEnter={litRow}
                      className={`sticky z-10 ${frozenBg} px-2 py-1.5 whitespace-nowrap`}
                      style={{ left: LEFT_SITE }}
                    >
                      <span className={`px-1.5 py-0.5 text-[10px] font-semibold ${
                        row.domain ? siteTone(row.domain) : 'bg-badge-warn text-warning'
                      }`}>
                        {row.domain ? siteLabel(row.domain) : t('rules.productSiteNone')}
                      </span>
                    </td>
                    <td
                      onMouseEnter={litRow}
                      className={`sticky z-10 ${frozenBg} px-2 py-1.5 font-mono text-[11px] font-semibold whitespace-nowrap overflow-hidden text-ellipsis ${
                        rowLit ? 'text-accent' : 'text-text-primary'
                      }`}
                      style={{
                        left: LEFT_PRODUCT,
                        boxShadow: 'inset -2px 0 0 var(--color-border-light)',
                      }}
                    >
                      {row.productCode}
                    </td>
                    {row.cells.map((rule, pi) => {
                      const colLit = pinned ? pinned.col === pi : hoverCol === pi
                      // The rule the click would edit. Darkest, because it is
                      // one rule and not the arm of the cross it sits on.
                      const cellLit = rowLit && colLit
                      return (
                        <Fragment key={`cell-${row.productId}-${pi}`}>
                          {subColKeys.map((k, si) => {
                            const v = rule?.[k] as number | null | undefined
                            return (
                              <td
                                key={`cell-${row.productId}-${pi}-${si}`}
                                onMouseEnter={() => { setHoverRow(row.productId); setHoverCol(pi) }}
                                onClick={(e) => openCell(e, row, pi, rule)}
                                title={t('rules.matrixCellHint')}
                                className={`cursor-pointer px-2 py-1.5 text-right tabular-nums whitespace-nowrap ${
                                  cellLit
                                    ? 'bg-accent/30 font-semibold text-text-primary'
                                    : colLit ? 'bg-accent/10' : ''
                                } ${
                                  !cellLit && v == null ? 'text-text-muted' : 'text-text-primary'
                                } ${
                                  si === 5 && pi < params.length - 1
                                    ? 'border-r-2 border-border-light'
                                    : ''
                                }`}
                              >
                                {fmt(v)}
                              </td>
                            )
                          })}
                        </Fragment>
                      )
                    })}
                  </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-3 border-t border-border-light text-xs text-text-muted shrink-0">
          {t('rules.summary', {
            products: rows.length,
            rules: rows.reduce(
              (s, r) => s + r.cells.filter((c) => c !== null).length,
              0,
            ),
          })}
          {' · '}
          {t('rules.matrixParamsShown', {
            shown: params.length,
            total: totalParams,
          })}
          {' · '}
          <span>{t('rules.matrixEditHint')}</span>
        </div>
      </div>

      {target && (
        <MatrixCellEditor
          target={target}
          onClose={() => setTarget(null)}
          onSaved={onSaved}
          onDeleted={onDeleted}
        />
      )}


    </div>
  )
}

/* ------------------------------------------------------------------ */
/* New rule (and, if needed, the 型號 to hang it on)                    */
/* ------------------------------------------------------------------ */

/**
 * Add a limit for a product that has none yet.
 *
 * The list below only ever shows products that already have a rule, because it
 * is built by grouping the rules. So the `+` on a group card covers "another
 * parameter for a product already on screen" and nothing covered "a 型號 we
 * have limits for but no data yet" — that case could only be done by importing
 * a sheet, which is what 徐州 asked us to stop requiring.
 *
 * The 型號 box takes a code that does not exist yet and creates it on save.
 * 廠區 is the thing to get right: a product created without one is invisible
 * to every site user, so an administrator has to choose, and a site user never
 * gets the choice at all.
 */
function NewRuleModal({
  vendors,
  products,
  rules,
  isAdmin,
  userDomain,
  defaultSite,
  onClose,
  onCreated,
}: {
  vendors: Vendor[]
  products: Product[]
  rules: ReviewRule[]
  isAdmin: boolean
  userDomain: string | null
  defaultSite: string
  onClose: () => void
  onCreated: () => void
}) {
  const { t } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const [vendorCode, setVendorCode] = useState('')
  const [site, setSite] = useState(isAdmin ? defaultSite : (userDomain ?? ''))
  const [productCode, setProductCode] = useState('')
  const [paramName, setParamName] = useState('')
  const [draft, setDraft] = useState<Record<LimitKey, number | null>>({
    q1_lower: null, q1_upper: null, q2_lower: null, q2_upper: null,
    q3_lower: null, q3_upper: null,
  })
  const [knownParams, setKnownParams] = useState<string[]>([])
  // The vendor's CP template's electrical items. Fetched on 廠商 + 廠區, before
  // a 型號 is even chosen, because for a vendor that has only just been set up
  // this is the one list that exists at all.
  const [templateParams, setTemplateParams] = useState<string[]>([])
  // This vendor's template names at this 廠區, to catch one typed as a 型號.
  const [templateNames, setTemplateNames] = useState<string[]>([])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const vendor = vendors.find((v) => v.code === vendorCode) ?? null

  // Products of this vendor at this 廠區 — the only ones a rule here could
  // belong to, so offering any others would only invite a cross-site mistake.
  const siteProducts = useMemo(
    () => products.filter(
      (p) => (!vendor || p.vendor_id === vendor.id) && (p.domain ?? '') === site,
    ),
    [products, vendor, site],
  )
  const existing = siteProducts.find((p) => p.product_code === productCode) ?? null

  // A template name typed as a 型號. 徐州 filed a rule under "WAF500122" —
  // the template their CP file was read with — when the file's 型號 was 4845.
  // The rule saved, matched nothing, and CP 審核 never changed. Refused, not
  // warned: no CP file will ever report a template's name as its Product ID.
  const typed = productCode.trim().toLowerCase()
  const isTemplateName = !existing && !!typed
    && templateNames.some((n) => n.trim().toLowerCase() === typed)

  useEffect(() => {
    if (!vendor) { setTemplateNames([]); return }
    let stale = false
    getVendorFormats(vendor.id, site || undefined)
      .then((fs) => { if (!stale) setTemplateNames(fs.map((f) => f.format_name).filter((n): n is string => !!n)) })
      .catch(() => { if (!stale) setTemplateNames([]) })
    return () => { stale = true }
  }, [vendor, site])

  // The parameters this product's CP files actually report, so a limit can be
  // filed under the name the data uses rather than one typed from a datasheet.
  useEffect(() => {
    if (!existing) { setKnownParams([]); return }
    let stale = false
    getProductParams(existing.id)
      .then((ps) => { if (!stale) setKnownParams(ps) })
      .catch(() => { if (!stale) setKnownParams([]) })
    return () => { stale = true }
  }, [existing])

  useEffect(() => {
    if (!vendor) { setTemplateParams([]); return }
    let stale = false
    getVendorTemplateParams(vendor.id, site || undefined)
      .then((ps) => { if (!stale) setTemplateParams(ps) })
      .catch(() => { if (!stale) setTemplateParams([]) })
    return () => { stale = true }
  }, [vendor, site])

  // What the 型號 chosen above already has a rule for.
  //
  // Sibling products used to be a source too, scoped to the 廠商. That was a
  // mistake. 廠商 + 型號 + 電性 is the key, so "another JJW model measures
  // RDS1_10V" says nothing about whether A033A does — and a list mixing the
  // two cannot be read as a requirement or as a convenience, only as a
  // question nobody can answer.
  //
  // The CP template (below) is vendor-scoped and is not a counterexample: it
  // names the tests the vendor's files physically contain, which is a fact
  // about the file being parsed, not a guess about another model's needs.
  const ownRuleParams = useMemo(() => {
    if (!existing) return []
    const names = new Set<string>()
    for (const r of rules) if (r.product_id === existing.id) names.add(r.param_name)
    return Array.from(names).sort((a, b) => a.localeCompare(b))
  }, [rules, existing])

  // CP names first: when the data has spoken, that spelling is the one the
  // judge will match on. Then this 型號's own rules, then the vendor's CP
  // template — the template is last because it describes the vendor's file,
  // not this product, but it is the only source that exists before the first
  // upload, which is when a new 型號's rules get written.
  const paramOptions = useMemo(() => {
    const seen = new Set<string>()
    const out: string[] = []
    for (const n of [...knownParams, ...ownRuleParams, ...templateParams]) {
      if (n && !seen.has(n)) { seen.add(n); out.push(n) }
    }
    return out
  }, [knownParams, ownRuleParams, templateParams])

  // Shown greyed rather than dropped: someone looking for the name needs to
  // see it is here and why it cannot be picked. A second rule on the same
  // (型號, 參數) would put two values in one matrix cell with nothing deciding
  // which one judges — the server does not refuse it, so the form must.
  const takenParams = useMemo<Record<string, string>>(() => {
    if (!existing) return {}
    const out: Record<string, string> = {}
    for (const r of rules) {
      if (r.product_id === existing.id) out[r.param_name] = t('rules.newRuleParamTaken')
    }
    return out
  }, [rules, existing, t])

  function setLimit(key: LimitKey, raw: string) {
    setDraft((d) => ({ ...d, [key]: raw === '' ? null : Number(raw) }))
  }

  const ready = !!vendor && !!productCode.trim() && !!paramName.trim()
    && (isAdmin ? !!site : true) && !isTemplateName

  async function save() {
    if (!vendor || !ready) return
    if (takenParams[paramName.trim()]) {
      setError(t('rules.newRuleParamTakenError', { name: paramName.trim() }))
      return
    }
    setSaving(true)
    setError('')
    try {
      // Existing product, or one created now. The endpoint is idempotent on
      // (code, 廠區), so a race with someone else typing the same code lands
      // on one product rather than failing.
      const product = existing ?? await createProduct({
        product_code: productCode.trim(),
        vendor_id: vendor.id,
        domain: site || null,
      })
      await createRule({
        product_id: product.id,
        param_name: paramName.trim(),
        ...draft,
      })
      onCreated()
      onClose()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-6"
      onClick={onClose}
    >
      <div
        className="max-h-[85vh] w-full max-w-[520px] overflow-auto bg-bg-card"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-border-light px-6 py-4">
          <div>
            <h3 className="font-heading text-base font-bold text-text-primary">
              {t('rules.newRuleTitle')}
            </h3>
            <p className="mt-0.5 text-xs text-text-muted">{t('rules.newRuleDesc')}</p>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 text-text-muted hover:text-text-primary cursor-pointer"
          >
            <X size={18} />
          </button>
        </div>

        <div className="flex flex-col gap-4 px-6 py-5">
          {/* <div>, not <label>: a <label> forwards a click anywhere inside it
              to the first labelable control it contains — here the dropdown's
              own trigger button. Choosing an item closed the menu, and the
              forwarded click immediately reopened it, which read as "selecting
              does nothing". These spans label by position, not by htmlFor, so
              nothing is lost. */}
          <div className="grid grid-cols-2 gap-4">
            <div className="flex flex-col gap-1.5">
              <span className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
                {t('rules.newRuleVendor')}
              </span>
              <Select
                value={vendorCode}
                onChange={(v) => { setVendorCode(v); setProductCode('') }}
                options={[
                  { value: '', label: t('rules.newRulePickVendor') },
                  ...vendors.map((v) => ({ value: v.code, label: `${v.code} — ${v.name}` })),
                ]}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <span className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
                {t('rules.revisionSite')}
              </span>
              {isAdmin ? (
                <Select
                  value={site}
                  onChange={(v) => { setSite(v); setProductCode('') }}
                  options={[
                    { value: '', label: t('rules.newRulePickSite') },
                    ...siteOptions('').slice(1),
                  ]}
                />
              ) : (
                <span className={`flex h-[38px] items-center px-2 text-[13px] font-semibold ${siteTone(site)}`}>
                  {siteLabel(site)}
                </span>
              )}
            </div>
          </div>

          <div className="flex flex-col gap-1.5">
            <span className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
              {t('rules.newRuleProduct')}
            </span>
            <SearchSelect
              items={siteProducts.map((p) => p.product_code)}
              labels={Object.fromEntries(siteProducts
                .filter((p) => p.display_name)
                .map((p) => [p.product_code, p.display_name as string]))}
              value={productCode}
              onChange={setProductCode}
              placeholder={t('rules.newRulePickProduct')}
              disabled={!vendor || (isAdmin && !site)}
              allowCustom
              searchPlaceholder={t('rules.filterProduct')}
              customLabel={(q) => t('rules.newRuleCreateProduct', { code: q })}
            />
            {/* Said before saving, not after: creating a 型號 is the part of
                this form with consequences beyond the one rule. And it says
                what a 型號 is, because "this will be created" was shown to
                徐州 and did not stop a template name going in as one. */}
            {isTemplateName ? (
              <span className="text-[11px] text-error">
                {t('rules.newRuleIsTemplate', { code: productCode.trim() })}
                {siteProducts.length > 0 && (
                  <> {t('rules.newRuleTryProducts', {
                    codes: siteProducts.slice(0, 6).map((p) => p.product_code).join('、'),
                  })}</>
                )}
              </span>
            ) : productCode && !existing && (
              <span className="text-[11px] text-warning">
                {t('rules.newRuleWillCreate', {
                  code: productCode, site: siteLabel(site),
                })}
              </span>
            )}
          </div>

          <div className="flex flex-col gap-1.5">
            <span className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
              {t('rules.newRuleParam')}
            </span>
            <SearchSelect
              items={paramOptions}
              value={paramName}
              onChange={setParamName}
              placeholder={t('rules.newRulePickParam')}
              disabled={!productCode}
              unavailable={takenParams}
              allowCustom
              searchPlaceholder={t('rules.filterParam')}
              customLabel={(q) => t('rules.newRuleCustomParam', { name: q })}
            />
            <span className="text-[11px] text-text-muted">
              {knownParams.length > 0
                ? t('rules.newRuleParamHint')
                : templateParams.length > 0
                  ? t('rules.newRuleTemplateParams')
                  : t('rules.newRuleNoCpParams')}
            </span>
          </div>

          <div className="grid grid-cols-3 gap-x-4 gap-y-3">
            {LIMIT_KEYS.map(({ key, labelKey }) => (
              <label key={key} className="flex flex-col gap-1">
                <span className="text-[10px] font-semibold uppercase tracking-[0.5px] text-text-muted">
                  {t(`rules.${labelKey}`)}
                </span>
                <input
                  type="number"
                  step="any"
                  value={draft[key] ?? ''}
                  onChange={(e) => setLimit(key, e.target.value)}
                  className="w-full border border-border-light bg-bg-page px-2 py-1.5 text-right text-[13px] tabular-nums text-text-primary outline-none focus:border-accent"
                />
              </label>
            ))}
          </div>

          {error && <p className="text-[12px] text-error">{error}</p>}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-border-light px-6 py-3">
          <button
            onClick={onClose}
            className="px-3 py-1.5 text-sm text-text-secondary hover:text-text-primary cursor-pointer"
          >
            {tc('actions.cancel')}
          </button>
          <button
            onClick={save}
            disabled={!ready || saving}
            className="flex items-center gap-2 bg-accent px-4 py-1.5 text-sm font-medium text-white hover:bg-accent/90 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
          >
            {saving && <Loader2 size={14} className="animate-spin" />}
            {tc('actions.save')}
          </button>
        </div>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* Main page                                                           */
/* ------------------------------------------------------------------ */

const PAGE_SIZE = 10
const HISTORY_PAGE_SIZE = 10

export default function RulesPage() {
  // Arriving from 匯入規格 on 廠商管理: open on the 型號 the limits went to,
  // since the next step is filling in TMTT and 特規 for exactly those rules.
  const [searchParams] = useSearchParams()
  const { t, i18n } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const { ask, dialog } = useConfirm()
  const [thresholdsOpen, setThresholdsOpen] = useState(false)
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin')
  const userDomain = useAuthStore((s) => s.user?.domain ?? null)
  const [rules, setRules] = useState<ReviewRule[]>([])
  // Kept, not discarded: the 新增規則 form needs every product of a site, not
  // only the ones that already carry a rule — which is the whole point of it.
  const [products, setProducts] = useState<Product[]>([])
  const [vendors, setVendors] = useState<Vendor[]>([])
  const [newRuleOpen, setNewRuleOpen] = useState(false)
  const [vbaOpen, setVbaOpen] = useState(false)
  const [erpOpen, setErpOpen] = useState(false)
  const [pjSpecOpen, setPjSpecOpen] = useState(false)
  // Products with no rules are always listed now; this narrows to them.
  const [onlyEmpty, setOnlyEmpty] = useState(false)
  // Both keyed by product id. Fetched once for the page: a badge that only
  // appears after a card is opened cannot answer "which of these am I not
  // checking?", which is the only reason it exists.
  //
  // null until each arrives, and nothing is counted until both have. They are
  // two requests that finish at different times, and counting as they landed
  // showed "2 項未設" and then "21 項未設" for the same product a moment later —
  // a number that moves on its own is worse than one that appears late.
  const [cpParams, setCpParams] = useState<Record<string, string[]> | null>(null)
  const [specParams, setSpecParams] = useState<Record<number, string[]> | null>(null)
  const sourcesReady = cpParams !== null && specParams !== null
  const [filterVendor, setFilterVendor] = useState(() => searchParams.get('vendor') ?? '')
  // Narrow the list to rules nothing has ever measured. Reachable from the
  // header so these stay findable after the import panel is closed — before,
  // the only place they were named was a panel that vanished.
  const [onlyPending, setOnlyPending] = useState(false)
  // Read here too, not only inside the import panel: closing the panel used to
  // take the only mention of "6 rows still need a model" with it, and the way
  // back was to remember that re-opening import would offer to resume.
  const [unfinishedImport, setUnfinishedImport] = useState<Unfinished | null>(null)
  const [filterSite, setFilterSite] = useState('')
  const [filterProduct, setFilterProduct] = useState(() => searchParams.get('product') ?? '')
  const [filterParam, setFilterParam] = useState('')

  // What this site still has to answer. Read from the server, so it is the
  // same list for everyone at that site, it is still there after a refresh,
  // and it goes away on its own once the products it was waiting for exist —
  // whether they were created here or by someone importing a fuller sheet.
  const refreshPending = useCallback(() => {
    getImportPending(filterSite, i18n.language)
      .then((p: RulesImportPreview | null) => setUnfinishedImport(asUnfinished(p)))
      .catch(() => setUnfinishedImport(null))
  }, [filterSite, i18n.language])
  useEffect(refreshPending, [refreshPending])
  const [expanded, setExpanded] = useState<Set<number>>(() => {
    const open = Number(searchParams.get('open'))
    return Number.isInteger(open) && open > 0 ? new Set([open]) : new Set()
  })
  const [addingNewFor, setAddingNewFor] = useState<number | null>(null)
  const [importMode, setImportMode] = useState(false)
  const [matrixMode, setMatrixMode] = useState(false)
  // One banner for anything this page fails at — export, or moving a
  // product between 廠區.
  const [pageError, setPageError] = useState('')
  const [historyOpen, setHistoryOpen] = useState(false)
  const [revisions, setRevisions] = useState<RuleRevision[] | null>(null)
  const [historyPage, setHistoryPage] = useState(1)
  // Shown inside the history modal, not in the page banner behind it: the
  // result of a restore is unreadable under its own dialog.
  const [historyNotice, setHistoryNotice] = useState('')
  const [restoring, setRestoring] = useState<number | null>(null)
  // The version whose changes are open, if any.
  const [detailId, setDetailId] = useState<number | null>(null)

  const openHistory = () => {
    setHistoryOpen(true)
    setRevisions(null)
    setHistoryNotice('')
    // Every opening starts at the newest import, not wherever the last look
    // left off.
    setHistoryPage(1)
    getRuleRevisions(isAdmin ? filterSite || undefined : undefined)
      .then(setRevisions)
      .catch(() => setRevisions([]))
  }

  function askRestore(r: RuleRevision) {
    ask({
      title: t('rules.restoreTitle'),
      subject: `v${r.version}${r.fileName ? ` — ${r.fileName}` : ''}`,
      body: t('rules.restoreBody', { count: r.ruleCount ?? 0 }),
      confirmLabel: t('rules.restoreConfirm'),
      danger: true,
    }, () => doRestore(r))
  }

  async function doRestore(r: RuleRevision) {
    setRestoring(r.id)
    setHistoryNotice('')
    try {
      const res = await restoreRuleRevision(r.id)
      const [freshRules, freshRevisions] = await Promise.all([
        getRules(),
        getRuleRevisions(isAdmin ? filterSite || undefined : undefined),
      ])
      setRules(freshRules)
      setRevisions(freshRevisions)
      // The restore is itself the newest version, so the list has moved.
      setHistoryPage(1)
      setHistoryNotice(
        t('rules.restoreDone', {
          from: res.restoredFrom, version: res.version,
          created: res.created, updated: res.updated, deleted: res.deleted,
        })
        + (res.missingProducts.length
          ? ' ' + t('rules.restoreMissing', { codes: res.missingProducts.join('、') })
          : ''),
      )
    } catch (e) {
      setHistoryNotice(e instanceof Error ? e.message : String(e))
    } finally {
      setRestoring(null)
    }
  }

  const [loading, setLoading] = useState(true)
  const [page, setPage] = useState(1)

  async function loadRules() {
    const data = await getRules()
    setRules(data)
    setLoading(false)
  }

  useEffect(() => {
    loadRules()
    getProducts().then(setProducts)
    getVendors().then(setVendors).catch(() => setVendors([]))
    getAllProductParams().then(setCpParams).catch(() => setCpParams({}))
    // Both catch into {} rather than staying null: a source that failed is
    // still a source that finished, and leaving it null would hold the badge
    // back for ever.
    getPackagingSpecs()
      .then((sps) => {
        const by: Record<number, string[]> = {}
        for (const sp of sps) (by[sp.product_id] ??= []).push(sp.param_name)
        setSpecParams(by)
      })
      .catch(() => setSpecParams({}))
  }, [])

  /** A rule created from the modal may have brought a brand-new 型號 with it,
   *  and `handleSaved` fills in the product and vendor codes from a sibling
   *  rule — of which a new product has none. Re-reading is the honest way to
   *  get the row labelled. */
  async function reloadAfterCreate() {
    const [freshRules, freshProducts] = await Promise.all([getRules(), getProducts()])
    setRules(freshRules)
    setProducts(freshProducts)
  }

  const groups = useMemo(() => {
    const map = new Map<number, RuleGroup>()
    // Seeded from every product, not only the ones a rule mentions. The list
    // was built by grouping rules, so a 型號 we hold CP data for but have
    // never written a limit against did not exist as far as this page was
    // concerned — which is the one case where someone needs to be told.
    //
    // Products only ever arrive here from a CP upload or from an import that
    // also wrote rules, so "no rules" does mean "has data, has no limits".
    //
    // Always, not behind a toggle. The toggle was off by default, so the 型號 a
    // CP upload had just created — the one that most needed rules — was the
    // one the page did not show. 徐州 uploaded 4845, filtered to XRW, saw only
    // 4746, and asked for 4845's tests to be listed under 4746.
    for (const p of products) {
      map.set(p.id, {
        productId: p.id,
        productCode: p.product_code,
        displayName: p.display_name ?? null,
        vendorCode: p.vendor_code ?? null,
        domain: p.domain ?? null,
        rules: [],
      })
    }
    for (const r of rules) {
      let g = map.get(r.product_id)
      if (!g) {
        g = {
          productId: r.product_id,
          productCode: r.product_code ?? `#${r.product_id}`,
          vendorCode: r.vendor_code ?? null,
          domain: r.domain ?? null,
          rules: [],
        }
        map.set(r.product_id, g)
      }
      g.rules.push(r)
    }
    let arr = Array.from(map.values())
    // A chip with 成品群組: each group's rules together, the product's own first.
    for (const g of arr) {
      if (g.rules.some((r) => r.group_name)) {
        g.rules.sort((a, b) => (a.group_name ?? '').localeCompare(b.group_name ?? '')
          || a.param_name.localeCompare(b.param_name))
      }
    }
    arr.sort((a, b) => {
      const vc = (a.vendorCode ?? '').localeCompare(b.vendorCode ?? '')
      if (vc !== 0) return vc
      return a.productCode.localeCompare(b.productCode)
    })
    if (filterVendor) arr = arr.filter((g) => g.vendorCode === filterVendor)
    if (filterSite) arr = arr.filter((g) => (g.domain ?? '') === filterSite)
    if (filterProduct) {
      const q = filterProduct.toLowerCase()
      arr = arr.filter((g) => g.productCode.toLowerCase().includes(q)
        || (g.displayName ?? '').toLowerCase().includes(q))
    }
    if (onlyEmpty) arr = arr.filter((g) => g.rules.length === 0)
    if (filterParam) {
      const q = filterParam.toLowerCase()
      arr = arr
        .map((g) => ({ ...g, rules: g.rules.filter((r) => r.param_name.toLowerCase().includes(q)) }))
        .filter((g) => g.rules.length > 0)
    }
    if (onlyPending) {
      arr = arr
        .map((g) => ({ ...g, rules: g.rules.filter((r) => r.measured === false) }))
        .filter((g) => g.rules.length > 0)
    }
    return arr
  }, [rules, products, onlyEmpty, filterVendor, filterSite, filterProduct,
      filterParam, onlyPending])

  // How many products under the current 廠商 / 廠區 / 型號 filters have no
  // rule at all. It used to count every product everywhere, so filtering to
  // XRW still said (10).
  const emptyCount = useMemo(() => {
    const ruled = new Set(rules.map((r) => r.product_id))
    const q = filterProduct.toLowerCase()
    return products.filter((p) => !ruled.has(p.id)
      && (!filterVendor || p.vendor_code === filterVendor)
      && (!filterSite || (p.domain ?? '') === filterSite)
      && (!q || p.product_code.toLowerCase().includes(q)
        || (p.display_name ?? '').toLowerCase().includes(q))).length
  }, [products, rules, filterVendor, filterSite, filterProduct])

  // Known to be measured, carrying no rule. Nothing checks these, and every
  // lot passes them by default without ever saying so.
  const unsetByProduct = useMemo(() => {
    const out: Record<number, string[]> = {}
    if (!cpParams || !specParams) return out
    for (const g of groups) {
      const have = new Set(g.rules.map((r) => r.param_name))
      const seen = new Set<string>()
      const list: string[] = []
      for (const n of [...(cpParams[String(g.productId)] ?? []),
                       ...(specParams[g.productId] ?? [])]) {
        if (n && !have.has(n) && !seen.has(n)) { seen.add(n); list.push(n) }
      }
      out[g.productId] = list
    }
    return out
  }, [groups, cpParams, specParams])

  // Only what someone can act on. "This recipe does not run that test" is
  // worth showing on the row and worth nothing in a count of problems.
  const pendingCount = useMemo(
    () => rules.filter((r) => r.measured === false
      && r.pending_kind !== 'not_tested').length, [rules])

  const totalRulesShown = useMemo(
    () => groups.reduce((s, g) => s + g.rules.length, 0),
    [groups],
  )

  const totalPages = Math.max(1, Math.ceil(groups.length / PAGE_SIZE))
  const currentPage = Math.min(page, totalPages)
  const pagedGroups = groups.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE)

  // The history grows by a row per import and only ever gets longer; a dozen
  // revisions of the same sheet pushed the modal past the viewport.
  const historyTotalPages = Math.max(
    1, Math.ceil((revisions?.length ?? 0) / HISTORY_PAGE_SIZE))
  const historyCurrentPage = Math.min(historyPage, historyTotalPages)
  const pagedRevisions = (revisions ?? []).slice(
    (historyCurrentPage - 1) * HISTORY_PAGE_SIZE,
    historyCurrentPage * HISTORY_PAGE_SIZE,
  )

  // Reset to first page whenever filters change
  useEffect(() => {
    setPage(1)
  }, [filterVendor, filterSite, filterProduct, filterParam])

  const vendorOptions = useMemo(() => {
    const set = new Set<string>()
    rules.forEach((r) => r.vendor_code && set.add(r.vendor_code))
    return Array.from(set).sort()
  }, [rules])

  const isExpanded = (pid: number) => expanded.has(pid) || !!filterParam

  function toggleExpand(pid: number) {
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(pid)) next.delete(pid)
      else next.add(pid)
      return next
    })
  }

  function handleSaved(saved: ReviewRule) {
    setRules((prev) => {
      const idx = prev.findIndex((r) => r.id === saved.id)
      if (idx >= 0) {
        const next = [...prev]
        // Preserve enrichment fields when updating (backend create/update endpoints
        // don't populate product_code/vendor_code).
        next[idx] = {
          ...saved,
          product_code: prev[idx].product_code,
          vendor_code: prev[idx].vendor_code,
        }
        return next
      }
      // New rule: enrich with codes from any other rule sharing the same product_id
      const sibling = prev.find((r) => r.product_id === saved.product_id)
      return [
        ...prev,
        {
          ...saved,
          product_code: sibling?.product_code ?? null,
          vendor_code: sibling?.vendor_code ?? null,
        },
      ]
    })
  }

  function handleDeletedRule(ruleId: number) {
    setRules((prev) => prev.filter((r) => r.id !== ruleId))
  }

  function handleDeleteGroup(group: RuleGroup) {
    ask({ title: t('rules.deleteAllRulesTitle'),
          subject: group.productCode,
          body: t('rules.deleteAllRulesBody', { count: group.rules.length }),
          confirmLabel: tc('actions.delete'), danger: true },
        () => doDeleteGroup(group))
  }

  async function doDeleteGroup(group: RuleGroup) {
    await deleteProductRules(group.productId)
    const [freshRules, freshProducts] = await Promise.all([getRules(), getProducts()])
    setRules(freshRules)
    setProducts(freshProducts)
    setExpanded((prev) => {
      const next = new Set(prev)
      next.delete(group.productId)
      return next
    })
  }

  async function reloadRules() {
    try {
      const [freshRules, freshProducts] = await Promise.all([getRules(), getProducts()])
      setRules(freshRules)
      setProducts(freshProducts)
    } catch (e) {
      setPageError(e instanceof Error ? e.message : String(e))
    }
  }

  function handleVendorChange(group: RuleGroup, vendor: Vendor) {
    ask({
      title: t('rules.changeVendorTitle'),
      subject: group.displayName || group.productCode,
      body: t('rules.changeVendorBody', { from: group.vendorCode ?? '—', to: `${vendor.code}（${vendor.name}）` }),
      confirmLabel: t('rules.changeVendorConfirm'),
    }, async () => {
      try {
        await updateProductVendor(group.productId, vendor.id)
        const [freshRules, freshProducts] = await Promise.all([getRules(), getProducts()])
        setRules(freshRules)
        setProducts(freshProducts)
      } catch (e) {
        setPageError(e instanceof Error ? e.message : String(e))
      }
    })
  }

  async function handleSiteChange(group: RuleGroup, domain: string | null) {
    try {
      await updateProductDomain(group.productId, domain)
      // The rules list is scoped by product site, so moving a product can take
      // it out of the current view entirely — reload rather than patch.
      const [freshRules, freshProducts] = await Promise.all([getRules(), getProducts()])
      setRules(freshRules)
      setProducts(freshProducts)
    } catch (e) {
      setPageError(e instanceof Error ? e.message : String(e))
    }
  }

  async function handleCopyToSite(group: RuleGroup, domain: string | null) {
    try {
      await copyProductToSite(group.productId, domain)
      const [freshRules, freshProducts] = await Promise.all([getRules(), getProducts()])
      setRules(freshRules)
      setProducts(freshProducts)
    } catch (e) {
      setPageError(e instanceof Error ? e.message : String(e))
    }
  }

  function handleImportDone() {
    setImportMode(false)
    loadRules()
  }

  async function handleImported(productCodes: string[]) {
    const fresh = await getProducts()
    setProducts(fresh)
    await loadRules()
    // Auto-expand the imported product cards so the user sees what was added.
    setExpanded((prev) => {
      const next = new Set(prev)
      for (const code of productCodes) {
        const p = fresh.find((p) => p.product_code === code)
        if (p) next.add(p.id)
      }
      return next
    })
    if (productCodes.length === 1) setImportMode(false)
  }

  return (
    <div className="p-9 pl-11 flex flex-col gap-6">
      <PageHeader
        title={t('rules.title')}
        subtitle={t('rules.desc')}
        titleAfter={
          <HelpButton
            title={t('help.rules.title')}
            label={t('help.rules.label')}
            steps={pageHelp(t, 'rules')}
          />
        }
        actions={
          // Three actions, not five. 匯出模板 left: it is a step of the import
          // rather than a thing in itself, so it now sits beside 選擇檔案 in
          // the import panel, which is the moment anyone wants it. What stays
          // is one door per way rules get here — by hand, or by sheet — and
          // the thresholds those rules are read against.
          //
          // The 需確認 badges are not actions at all, so they sit before a
          // divider: they report a state and happen to be clickable.
          <div className="flex items-center gap-2">
            {/* Limits nothing has ever checked. Counted here because the
                question "is anything quietly not working" should be answerable
                without opening every product. */}
            {unfinishedImport && unfinishedImport.rows.length > 0 && !importMode && (
              <button
                onClick={() => setImportMode(true)}
                className="flex items-center gap-2 whitespace-nowrap border border-warning
                           bg-badge-warn px-4 py-2 text-sm font-medium text-warning cursor-pointer"
              >
                <AlertTriangle size={16} />
                {t('rules.unfinishedBadge', { count: countQuestions(unfinishedImport.rows) })}
              </button>
            )}
            {pendingCount > 0 && (
              <button
                onClick={() => setOnlyPending((v) => !v)}
                title={t('rules.pendingHint')}
                className={`flex items-center gap-2 whitespace-nowrap border px-4 py-2 text-sm
                            font-medium cursor-pointer ${
                              onlyPending
                                ? 'border-warning bg-badge-warn text-warning'
                                : 'border-warning/50 text-warning hover:bg-badge-warn'
                            }`}
              >
                <AlertTriangle size={16} />
                {t('rules.pendingCount', { count: pendingCount })}
              </button>
            )}
            {(pendingCount > 0
              || (unfinishedImport && unfinishedImport.rows.length > 0 && !importMode)) && (
              <span className="mx-1 h-5 w-px bg-border-light" />
            )}
            {/* Ahead of the import button on purpose: entering one limit by
                hand is the common case, and it was the one with no door. */}
            <button
              onClick={() => setNewRuleOpen(true)}
              className="flex items-center gap-2 px-4 py-2 border border-border-light text-text-secondary text-sm font-medium hover:bg-bg-page cursor-pointer whitespace-nowrap"
            >
              <Plus size={16} /> {t('rules.newRuleTitle')}
            </button>
            <button
              onClick={() => setThresholdsOpen(true)}
              className="flex items-center gap-2 px-4 py-2 border border-border-light text-text-secondary text-sm font-medium hover:bg-bg-page cursor-pointer whitespace-nowrap"
            >
              <SlidersHorizontal size={16} /> {t('thresholds.title')}
            </button>
            <button
              onClick={() => setImportMode(true)}
              className="flex items-center gap-2 px-4 py-2 bg-accent text-white text-sm font-medium hover:bg-accent/90 cursor-pointer whitespace-nowrap"
            >
              <Upload size={16} /> {t('rules.importExcel')}
            </button>
            {/* Other ways rules arrive - 岡山's VBA workbooks and the ERP 用料表
                that ties their chips to products. Behind one menu so the
                header keeps its three doors. */}
            <OverflowMenu size="trigger" label={t('specSrc.moreSources')} items={[
              { icon: <FileSpreadsheet size={14} />, label: t('specSrc.vbaMenu'), onClick: () => setVbaOpen(true) },
              { icon: <Database size={14} />, label: t('specSrc.erpMenu'), onClick: () => setErpOpen(true) },
              { icon: <FileText size={14} />, label: t('specSrc.pjSpecMenu'), onClick: () => setPjSpecOpen(true) },
            ]} />
          </div>
        }
      />

      {vbaOpen && <VbaImportModal onClose={() => setVbaOpen(false)} onDone={() => void reloadRules()} />}
      {erpOpen && <ErpImportModal onClose={() => setErpOpen(false)} onDone={() => void reloadRules()} />}
      {pjSpecOpen && <PjSpecUploadModal onClose={() => setPjSpecOpen(false)} />}
      {pageError && (
        <div className="mt-4 bg-badge-fail px-4 py-2.5 text-sm font-medium text-error">
          {pageError}
        </div>
      )}

      {dialog}
      <ThresholdSettings open={thresholdsOpen} onClose={() => setThresholdsOpen(false)} />

      {importMode && (
        <ImportPanel site={filterSite} onDone={handleImportDone} onImported={handleImported}
                     unfinished={unfinishedImport}
                     // Ask the server again rather than trusting what the panel
                     // just computed: answering one row can settle several, and
                     // someone else may have settled others meanwhile.
                     onUnfinishedChange={() => refreshPending()} />
      )}
      {newRuleOpen && (
        <NewRuleModal
          vendors={vendors}
          products={products}
          rules={rules}
          isAdmin={isAdmin}
          userDomain={userDomain}
          defaultSite={filterSite}
          onClose={() => setNewRuleOpen(false)}
          onCreated={reloadAfterCreate}
        />
      )}

      {matrixMode && (
        <RulesMatrixModal
          groups={groups}
          onClose={() => setMatrixMode(false)}
          onSaved={handleSaved}
          onDeleted={handleDeletedRule}
        />
      )}

      {/* Filter bar */}
      <div className="flex flex-wrap items-center gap-4 bg-bg-card border border-border-light px-4 py-3">
        {isAdmin && (
          <div className="flex items-center gap-2">
            <label className="text-xs font-semibold text-text-muted uppercase tracking-[1px]">
              {t('scores.site')}
            </label>
            <Select
              className="w-28"
              value={filterSite}
              onChange={setFilterSite}
              options={siteOptions(t('scores.allSites'))}
            />
          </div>
        )}
        <div className="flex items-center gap-2">
          <label className="text-xs font-semibold text-text-muted uppercase tracking-[1px]">
            {t('rules.filterVendor')}
          </label>
          <Select
            className="w-32"
            value={filterVendor}
            onChange={setFilterVendor}
            options={[{ value: '', label: t('rules.allVendors') }, ...vendorOptions.map((v) => ({ value: v, label: v }))]}
          />
        </div>
        <div className="flex items-center gap-2">
          <Search size={14} className="text-text-muted" />
          <input
            type="text"
            placeholder={t('rules.filterProduct')}
            value={filterProduct}
            onChange={(e) => setFilterProduct(e.target.value)}
            className="bg-bg-card border border-border-light px-2 py-1 text-sm text-text-primary outline-none focus:border-accent w-44"
          />
        </div>
        <div className="flex items-center gap-2">
          <Search size={14} className="text-text-muted" />
          <input
            type="text"
            placeholder={t('rules.filterParam')}
            value={filterParam}
            onChange={(e) => setFilterParam(e.target.value)}
            className="bg-bg-card border border-border-light px-2 py-1 text-sm text-text-primary outline-none focus:border-accent w-44"
          />
        </div>
        <label className="flex items-center gap-1.5 text-xs text-text-secondary cursor-pointer">
          <input
            type="checkbox"
            checked={onlyEmpty}
            onChange={(e) => setOnlyEmpty(e.target.checked)}
            className="accent-accent"
          />
          {t('rules.onlyEmpty', { count: emptyCount })}
        </label>
        {/* A view mode belongs with the list it switches, not in the page
            header beside the import/export actions; the import log belongs
            beside the count it explains. */}
        <div className="ml-auto flex items-center gap-3 text-xs text-text-muted">
          <button
            onClick={() => setMatrixMode(true)}
            disabled={groups.length === 0}
            className="flex items-center gap-1.5 border border-border-light bg-bg-card
                       px-2.5 py-1 text-text-secondary hover:bg-bg-page
                       disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
          >
            <Table2 size={13} /> {t('rules.matrixView')}
          </button>
          <span>{t('rules.summary', { products: groups.length, rules: totalRulesShown })}</span>
          <button
            onClick={openHistory}
            className="flex items-center gap-1 text-text-muted hover:text-accent cursor-pointer"
          >
            <History size={13} /> {t('rules.history')}
          </button>
        </div>
      </div>

      {/* Groups */}
      {loading ? (
        <p className="text-sm text-text-muted">…</p>
      ) : groups.length === 0 ? (
        <div className="bg-bg-card border border-border-light p-8 text-center">
          <p className="text-sm text-text-muted">{t('rules.noRulesAtAll')}</p>
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          {pagedGroups.map((group) => (
            <RuleGroupCard
              key={group.productId}
              group={group}
              expanded={isExpanded(group.productId)}
              onToggle={() => toggleExpand(group.productId)}
              addingNew={addingNewFor === group.productId}
              onAddClick={() => {
                setAddingNewFor(group.productId)
                setExpanded((prev) => new Set(prev).add(group.productId))
              }}
              onAddCancel={() => setAddingNewFor(null)}
              onSaved={handleSaved}
              unset={unsetByProduct[group.productId] ?? []}
              cpCount={(cpParams?.[String(group.productId)] ?? []).length}
              ready={sourcesReady}
              onDeletedRule={handleDeletedRule}
              onDeleteGroup={() => handleDeleteGroup(group)}
              onSiteChange={(d) => handleSiteChange(group, d)}
              onCopyToSite={(d) => handleCopyToSite(group, d)}
              onRename={async (name) => {
                await updateProductDisplayName(group.productId, name)
                setProducts(await getProducts())
              }}
              vendors={vendors}
              onVendorChange={(v) => handleVendorChange(group, v)}
              onCpAdopted={() => void reloadRules()}
            />
          ))}
          {totalPages > 1 && (
            <div className="flex items-center justify-center gap-3 pt-2">
              <button
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                disabled={currentPage <= 1}
                className="px-3 py-1.5 border border-border-light text-sm text-text-secondary hover:bg-bg-page cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
              >
                {t('pagination.prev')}
              </button>
              <span className="text-sm text-text-muted tabular-nums">
                {t('pagination.pageInfo', { page: currentPage, total: totalPages })}
              </span>
              <button
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                disabled={currentPage >= totalPages}
                className="px-3 py-1.5 border border-border-light text-sm text-text-secondary hover:bg-bg-page cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
              >
                {t('pagination.next')}
              </button>
            </div>
          )}
        </div>
      )}

      {detailId !== null && (
        <RevisionDetailModal
          id={detailId}
          restoring={restoring !== null}
          onClose={() => setDetailId(null)}
          onRestore={() => {
            const row = revisions?.find((x) => x.id === detailId)
            setDetailId(null)
            if (row) askRestore(row)
          }}
        />
      )}
      {historyOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-6"
          onClick={() => setHistoryOpen(false)}
        >
          <div
            className="max-h-[80vh] w-full max-w-[920px] overflow-auto bg-bg-card p-6"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h3 className="font-heading text-[18px] font-bold">{t('rules.historyTitle')}</h3>
                <p className="mt-0.5 text-[12px] text-text-muted">{t('rules.revisionRowHint')}</p>
              </div>
              <button
                onClick={() => setHistoryOpen(false)}
                className="text-text-muted hover:text-text-primary"
              >
                <X size={18} />
              </button>
            </div>
            {historyNotice && (
              <div className="mb-3 bg-bg-page px-3 py-2 text-[12px] text-text-secondary">
                {historyNotice}
              </div>
            )}
            {revisions === null ? (
              <div className="flex justify-center py-10">
                <Loader2 size={22} className="animate-spin text-accent" />
              </div>
            ) : revisions.length === 0 ? (
              <p className="py-8 text-center text-[13px] text-text-muted">
                {t('rules.historyEmpty')}
              </p>
            ) : (
              <table className="w-full text-[13px]">
                <thead>
                  <tr className="border-b border-border-light text-left text-[11px] uppercase tracking-[0.5px] text-text-tertiary">
                    <th className="py-2 pr-3">{t('rules.version')}</th>
                    {/* Which site an import belonged to. An admin sees every
                        site's history here, and a list of版本 with no 廠區 is
                        unreadable once more than one plant imports. */}
                    <th className="py-2 pr-3">{t('rules.revisionSite')}</th>
                    <th className="py-2 pr-3">{t('rules.revisionContent')}</th>
                    <th className="py-2 pr-3">{t('rules.revisionBy')}</th>
                    <th className="py-2 pr-3">{t('rules.importedAt')}</th>
                    <th className="py-2 pr-3 text-right">{t('rules.ruleCount')}</th>
                    <th className="py-2 text-right" />
                  </tr>
                </thead>
                <tbody>
                  {pagedRevisions.map((r) => (
                    <tr key={r.id}
                        onClick={() => setDetailId(r.id)}
                        className="cursor-pointer border-b border-border-light last:border-0 hover:bg-bg-page">
                      <td className="py-2.5 pr-3">
                        <span className="bg-accent/15 px-2 py-0.5 text-[11px] font-bold text-accent">
                          v{r.version}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3">
                        <span className={`px-1.5 py-0.5 text-[10px] font-semibold
                                          ${r.domain ? siteTone(r.domain) : 'bg-badge-warn text-warning'}`}>
                          {r.domain ? siteLabel(r.domain) : t('rules.productSiteNone')}
                        </span>
                      </td>
                      {/* A file for an import; otherwise the summary the
                          version was written with. "—" told nobody which of
                          four afternoon edits was which. */}
                      {/* A block with its own width, not max-width on the cell:
                          table cells ignore max-width, so a long summary pushed
                          every column after it out of place. One line here; the
                          whole change is one click away. */}
                      <td className="py-2.5 pr-3 text-text-secondary">
                        <div className="flex w-[300px] min-w-0 items-center gap-1.5">
                          <span className="shrink-0 bg-bg-page px-1.5 py-0.5 text-[10px] text-text-muted">
                            {t(`rules.revisionAction_${r.action}`, { defaultValue: r.action })}
                          </span>
                          <span className="min-w-0 truncate" title={r.fileName ?? r.note ?? ''}>
                            {r.fileName ?? r.note ?? '—'}
                          </span>
                        </div>
                      </td>
                      <td className="py-2.5 pr-3 whitespace-nowrap text-text-secondary">
                        {r.changedByName ?? '—'}
                      </td>
                      <td className="py-2.5 pr-3 text-text-muted">
                        {r.changedAt ? r.changedAt.replace('T', ' ').slice(0, 16) : '—'}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-text-secondary">
                        {r.rulesBefore ?? '—'} → {r.rulesAfter ?? '—'}
                      </td>
                      {/* Restoring is a write, so it is disabled rather than
                          hidden when it cannot work — a missing button reads
                          as "this screen does not do that". */}
                      <td className="py-2.5 text-right whitespace-nowrap">
                        <button
                          onClick={(e) => { e.stopPropagation(); askRestore(r) }}
                          disabled={!r.canRestore || restoring !== null}
                          title={r.canRestore
                            ? t('rules.restoreHint', { version: r.version })
                            : t('rules.restoreUnavailable')}
                          className="inline-flex items-center gap-1 border border-border-light px-2 py-1
                                     text-[11px] text-text-secondary hover:bg-bg-page hover:text-accent
                                     cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed
                                     disabled:hover:bg-transparent disabled:hover:text-text-secondary"
                        >
                          {restoring === r.id
                            ? <Loader2 size={11} className="animate-spin" />
                            : <RotateCcw size={11} />}
                          {t('rules.restoreAction')}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {revisions !== null && historyTotalPages > 1 && (
              <div className="flex items-center justify-center gap-3 pt-4">
                <button
                  onClick={() => setHistoryPage((p) => Math.max(1, p - 1))}
                  disabled={historyCurrentPage <= 1}
                  className="px-3 py-1.5 border border-border-light text-sm text-text-secondary hover:bg-bg-page cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  {t('pagination.prev')}
                </button>
                <span className="text-sm text-text-muted tabular-nums">
                  {t('pagination.pageInfo', {
                    page: historyCurrentPage,
                    total: historyTotalPages,
                  })}
                </span>
                <button
                  onClick={() =>
                    setHistoryPage((p) => Math.min(historyTotalPages, p + 1))
                  }
                  disabled={historyCurrentPage >= historyTotalPages}
                  className="px-3 py-1.5 border border-border-light text-sm text-text-secondary hover:bg-bg-page cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  {t('pagination.next')}
                </button>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

/**
 * What one rule version changed: who, when, and every rule it added, removed
 * or moved, before and after.
 *
 * The history listed a version, a time and two counts. 徐州 made four manual
 * changes in one afternoon and could not tell them apart, so could not tell
 * which to restore — hence also the sentence on what restoring this version
 * actually does, which is the part people get backwards.
 */
function RevisionDetailModal({ id, restoring, onClose, onRestore }: {
  id: number
  restoring: boolean
  onClose: () => void
  onRestore: () => void
}) {
  const { t } = useTranslation('settings')
  const [detail, setDetail] = useState<RuleRevisionDetail | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let stale = false
    getRuleRevisionDetail(id)
      .then((d) => { if (!stale) setDetail(d) })
      .catch((e) => { if (!stale) setError(e instanceof Error ? e.message : String(e)) })
    return () => { stale = true }
  }, [id])

  const fmt = (v: number | null | undefined) => (v == null ? '—' : String(v))

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40 p-6"
         onClick={onClose}>
      <div className="flex max-h-[85vh] w-full max-w-[1040px] flex-col bg-bg-card"
           onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between border-b border-border-light px-6 py-4">
          <div className="min-w-0">
            <h3 className="font-heading text-[17px] font-bold text-text-primary">
              {detail ? t('rules.revisionDetailTitle', { version: detail.version })
                      : t('rules.historyTitle')}
            </h3>
            {detail && (
              <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-text-muted">
                {detail.domain && (
                  <span className={`px-1.5 py-0.5 text-[10px] font-semibold ${siteTone(detail.domain)}`}>
                    {siteLabel(detail.domain)}
                  </span>
                )}
                <span>{t(`rules.revisionAction_${detail.action}`, { defaultValue: detail.action })}</span>
                <span>{detail.changedAt ? detail.changedAt.replace('T', ' ').slice(0, 16) : '—'}</span>
                <span>{detail.changedByName ?? '—'}</span>
                {detail.fileName && <span>{detail.fileName}</span>}
                <span className="tabular-nums">{fmt(detail.rulesBefore)} → {fmt(detail.rulesAfter)}</span>
              </p>
            )}
          </div>
          <button onClick={onClose} className="p-1.5 text-text-muted hover:text-text-primary cursor-pointer">
            <X size={18} />
          </button>
        </div>

        {error && <div className="bg-badge-fail px-6 py-3 text-sm text-error">{error}</div>}

        {!detail && !error && (
          <div className="flex justify-center py-12">
            <Loader2 size={22} className="animate-spin text-accent" />
          </div>
        )}

        {detail && (
          <>
            <div className="flex flex-col gap-2 px-6 py-3 text-[12.5px]">
              {detail.note && <p className="text-text-primary">{detail.note}</p>}
              {/* The part people get backwards: restoring a version keeps it.
                  Undoing it means restoring the one before. */}
              {detail.canRestore && (
                <p className="bg-bg-page px-3 py-2 text-text-secondary">
                  {t('rules.revisionRestoreExplain', {
                    version: detail.version, count: detail.ruleCount ?? 0,
                  })}
                  {detail.previousVersion != null && (
                    <> {t('rules.revisionUndoHint', { prev: detail.previousVersion })}</>
                  )}
                </p>
              )}
              {detail.diffSource === 'recorded' && (
                <p className="text-warning">{t('rules.revisionRecordedOnly')}</p>
              )}
            </div>

            <div className="flex-1 overflow-auto px-6 pb-2">
              {detail.changes.length === 0 ? (
                <p className="py-8 text-center text-[13px] text-text-muted">
                  {t('rules.revisionNoChanges')}
                </p>
              ) : (
                <table className="w-full text-[12.5px]">
                  <thead className="sticky top-0 bg-bg-card">
                    <tr className="border-b border-border-light text-left text-[11px] text-text-tertiary">
                      <th className="py-2 pr-3">{t('rules.revisionColProduct')}</th>
                      <th className="py-2 pr-3">{t('rules.revisionColParam')}</th>
                      <th className="py-2 pr-3">{t('rules.revisionColKind')}</th>
                      {LIMIT_KEYS.map(({ key, labelKey }) => (
                        <th key={key} className="py-2 pl-3 text-right whitespace-nowrap">
                          {t(`rules.${labelKey}`)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {detail.changes.map((c, i) => (
                      <tr key={`${c.product}|${c.param}|${i}`} className="border-b border-border-light">
                        <td className="py-2 pr-3 font-medium text-text-primary">{c.product}</td>
                        <td className="py-2 pr-3 text-text-primary">{c.param}</td>
                        <td className="py-2 pr-3">
                          <span className={`px-1.5 py-0.5 text-[10px] font-semibold ${
                            c.kind === 'added' ? 'bg-badge-pass text-success'
                            : c.kind === 'removed' ? 'bg-badge-fail text-error'
                            : 'bg-badge-warn text-warning'}`}>
                            {t(`rules.revisionKind_${c.kind}`)}
                          </span>
                        </td>
                        {LIMIT_KEYS.map(({ key }) => {
                          const b = c.before?.[key]
                          const a = c.after?.[key]
                          return (
                            <td key={key} className="py-2 pl-3 text-right tabular-nums whitespace-nowrap">
                              {c.kind === 'changed' && b !== a ? (
                                <>
                                  <span className="text-text-muted line-through">{fmt(b)}</span>
                                  <span className="mx-1 text-text-muted">→</span>
                                  <span className="font-semibold text-accent">{fmt(a)}</span>
                                </>
                              ) : c.kind === 'removed' ? (
                                <span className="text-text-muted line-through">{fmt(b)}</span>
                              ) : (
                                <span className={c.kind === 'changed' ? 'text-text-muted' : 'text-text-primary'}>
                                  {fmt(c.kind === 'changed' ? b : a)}
                                </span>
                              )}
                            </td>
                          )
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>

            <div className="flex items-center justify-end gap-2 border-t border-border-light px-6 py-3">
              <button
                onClick={onRestore}
                disabled={!detail.canRestore || restoring}
                title={detail.canRestore ? undefined : t('rules.restoreUnavailable')}
                className="inline-flex items-center gap-1.5 border border-border-light px-3 py-1.5 text-[12.5px]
                           text-text-secondary hover:bg-bg-page hover:text-accent cursor-pointer
                           disabled:opacity-40 disabled:cursor-not-allowed"
              >
                <RotateCcw size={12} />
                {t('rules.revisionRestoreTo', { version: detail.version })}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}


/**
 * A product's name on the rules page, and the place to change it.
 *
 * The name is what people read; the code is what the CP files carry and what
 * every upload, import and rule matches on, so it is never what changes. It
 * stays on screen, smaller, because it is still how a file is told apart.
 */
function ProductNameEditor({ code, name, onRename }: {
  code: string
  name: string | null
  onRename: (name: string | null) => Promise<void>
}) {
  const { t } = useTranslation('settings')
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const shownCode = code || t('rules.blankProductCode')

  async function save() {
    setSaving(true)
    setError('')
    try {
      await onRename(draft.trim() || null)
      setEditing(false)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  if (editing) {
    return (
      <span className="flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
        <input
          autoFocus
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.nativeEvent.isComposing) void save()
            if (e.key === 'Escape') { setEditing(false); setError('') }
          }}
          placeholder={t('rules.renamePlaceholder')}
          className="w-[180px] border border-accent/60 bg-bg-card px-2 py-1 text-[13px] text-text-primary outline-none"
        />
        <button onClick={() => void save()} disabled={saving}
                className="p-1 text-accent hover:text-accent/80 cursor-pointer disabled:opacity-50">
          {saving ? <Loader2 size={13} className="animate-spin" /> : <Check size={13} />}
        </button>
        <button onClick={() => { setEditing(false); setError('') }}
                className="p-1 text-text-muted hover:text-text-primary cursor-pointer">
          <X size={13} />
        </button>
        <span className="font-mono text-[11px] text-text-muted" title={t('rules.renameKeyHint')}>
          {shownCode}
        </span>
        {error && <span className="text-[11px] text-error">{error}</span>}
      </span>
    )
  }

  return (
    <span className="flex items-center gap-1.5">
      {name ? (
        <>
          <span className="text-sm font-semibold text-text-primary">{name}</span>
          <span className="font-mono text-[11px] text-text-muted" title={t('rules.renameKeyHint')}>
            {shownCode}
          </span>
        </>
      ) : (
        <span className={`font-mono text-sm font-semibold ${code ? 'text-text-primary' : 'text-warning'}`}>
          {shownCode}
        </span>
      )}
      <button
        onClick={(e) => { e.stopPropagation(); setDraft(name ?? ''); setEditing(true) }}
        title={t('rules.renameProduct')}
        className="p-0.5 text-text-muted opacity-60 hover:opacity-100 hover:text-accent cursor-pointer"
      >
        <Pencil size={12} />
      </button>
    </span>
  )
}
