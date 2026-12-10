import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { driver } from 'driver.js'
import { siteLabel } from '@/config/sites'
import 'driver.js/dist/driver.css'
import { useTranslation } from 'react-i18next'
import {
  Upload, Wand2, Play, Check, X, AlertTriangle, Loader2,
  ChevronDown, History, FileClock, Sparkles, Cpu, Download as DownloadIcon, Bot,
} from 'lucide-react'
import {
  detectFormat, dryRunFormat, previewSample, downloadSample,
  inferFromCell, inferFromFilename, saveTemplate, getSamples, getRevisions,
  checkSameFormat, attachSample, type SameFormatMatch,
  tryExisting, adoptTemplate, type ExistingCandidate,
  checkTemplate, type TemplateGap, askTemplateAi, type AskReading, type AskReply,
  type Candidate, type DetectResponse, type DryRunResponse, type GridPreview,
  type InferOption, type InferResult, type InferRole,
  type Revision, type SavedSample,
} from '@/services/formatWizard'
import type { VendorFormat } from '@/services/vendors'
import Select from '@/components/ui/Select'
import { assignableSiteOptions } from '@/config/sites'
import { useAuthStore } from '@/store/authStore'

type Draft = Partial<VendorFormat>

/**
 * Explicit class strings: Tailwind only keeps what it can see literally, so
 * these cannot be assembled from a colour name at runtime.
 */
const TONE = {
  green: { band: 'bg-emerald-500/15', chip: 'bg-emerald-500', text: 'text-emerald-600' },
  teal: { band: 'bg-teal-500/15', chip: 'bg-teal-500', text: 'text-teal-600' },
  blue: { band: 'bg-sky-500/15', chip: 'bg-sky-500', text: 'text-sky-600' },
  orange: { band: 'bg-orange-500/15', chip: 'bg-orange-500', text: 'text-orange-600' },
  slate: { band: 'bg-slate-500/15', chip: 'bg-slate-500', text: 'text-slate-600' },
  violet: { band: 'bg-violet-500/15', chip: 'bg-violet-500', text: 'text-violet-600' },
  amber: { band: 'bg-amber-500/15', chip: 'bg-amber-500', text: 'text-amber-600' },
  rose: { band: 'bg-rose-500/15', chip: 'bg-rose-500', text: 'text-rose-600' },
  indigo: { band: 'bg-indigo-500/15', chip: 'bg-indigo-500', text: 'text-indigo-600' },
  cyan: { band: 'bg-cyan-500/15', chip: 'bg-cyan-500', text: 'text-cyan-600' },
  fuchsia: { band: 'bg-fuchsia-500/15', chip: 'bg-fuchsia-500', text: 'text-fuchsia-600' },
  lime: { band: 'bg-lime-600/15', chip: 'bg-lime-600', text: 'text-lime-700' },
} as const

type Tone = keyof typeof TONE

/** Roles set by clicking a row number. */
const ROW_ROLES = [
  { key: 'header_row', labelKey: 'wizard.roleHeaderRow', tone: 'green' as Tone, required: true },
  { key: 'data_start_row', labelKey: 'wizard.roleDataStart', tone: 'violet' as Tone, required: true },
  { key: 'lower_limit_row', labelKey: 'wizard.roleLowerRow', tone: 'blue' as Tone },
  { key: 'upper_limit_row', labelKey: 'wizard.roleUpperRow', tone: 'orange' as Tone },
  { key: 'unit_row', labelKey: 'wizard.roleUnitRow', tone: 'slate' as Tone },
  { key: 'id_header_row', labelKey: 'wizard.roleIdHeaderRow', tone: 'teal' as Tone },
] as const

/** Roles set by clicking a column header. */
const COL_ROLES = [
  { key: 'electrical_start_col', labelKey: 'wizard.roleElecCol', tone: 'amber' as Tone, required: true },
  { key: 'bin_col', labelKey: 'wizard.roleBinCol', tone: 'indigo' as Tone, required: true },
  { key: 'x_coord_col', labelKey: 'wizard.roleXCol', tone: 'cyan' as Tone },
  { key: 'y_coord_col', labelKey: 'wizard.roleYCol', tone: 'cyan' as Tone },
] as const

/** Roles set by clicking a cell — these are the ones that used to demand a
 *  "source" choice and a regex. Now the click is the whole interaction. */
const CELL_ROLES = [
  { role: 'wafer' as InferRole, labelKey: 'wizard.cellIsWafer', tone: 'rose' as Tone },
  { role: 'product' as InferRole, labelKey: 'wizard.cellIsProduct', tone: 'fuchsia' as Tone },
  { role: 'lot' as InferRole, labelKey: 'wizard.cellIsLot', tone: 'lime' as Tone },
] as const

const LOW_CONFIDENCE = 0.7

/** Field key -> i18n label, for messages that name a field. */
const FIELD_LABEL: Record<string, string> = Object.fromEntries(
  [...ROW_ROLES, ...COL_ROLES].map((r) => [r.key, r.labelKey]),
)

/** Typed text as plain ASCII. With a Chinese input method on, "F" arrives as
 *  the full-width "Ｆ" and "12" as "１２"; read as-is they were rejected and the
 *  field emptied itself, so a column typed by hand looked ignored. */
function ascii(text: string): string {
  return text.normalize('NFKC')
}

function colIndex(text: string): number | null {
  const s = ascii(text).trim().toUpperCase()
  if (!s) return null
  if (/^\d+$/.test(s)) return Number(s) || null
  if (!/^[A-Z]{1,3}$/.test(s)) return null
  let n = 0
  for (const ch of s) n = n * 26 + (ch.charCodeAt(0) - 64)
  return n
}

function colName(n: number): string {
  let s = ''
  let v = n
  while (v > 0) {
    const r = (v - 1) % 26
    s = String.fromCharCode(65 + r) + s
    v = Math.floor((v - 1) / 26)
  }
  return s
}

/** "Summary information!A8" -> ["Summary information", "A8"]. Mirrors
 *  split_sheet_ref() in the parser, so what this panel previews is read the
 *  same way the import will read it. */
function splitSheetRef(ref: unknown): [string | null, string | null] {
  if (typeof ref !== 'string' || !ref.trim()) return [null, null]
  const raw = ref.trim()
  if (!raw.includes('!')) return [null, raw]
  const at = raw.indexOf('!')
  return [raw.slice(0, at).trim() || null, raw.slice(at + 1).trim() || null]
}

function parseCellRef(ref: unknown): [number, number] | null {
  if (typeof ref !== 'string' || !ref.trim()) return null
  const s = splitSheetRef(ref)[1] ?? ''
  if (!s) return null
  if (s.includes(',')) {
    const [r, c] = s.split(',').map((x) => Number(x.trim()))
    return Number.isFinite(r) && Number.isFinite(c) ? [r, c] : null
  }
  const m = /^([A-Za-z]{1,3})(\d+)$/.exec(s)
  if (!m) return null
  let col = 0
  for (const ch of m[1].toUpperCase()) col = col * 26 + (ch.charCodeAt(0) - 64)
  return [Number(m[2]), col]
}

type Selection =
  | { kind: 'cell'; row: number; col: number }
  | { kind: 'row'; row: number }
  | { kind: 'col'; col: number }

interface Props {
  vendorId: number
  vendorCode: string
  formatId?: number | null
  /** Values of an already-saved template. Given these, the wizard opens straight
   *  into the confirm step on the stored sample instead of asking for a file —
   *  a saved template and a fresh detection are the same screen. */
  initialTemplate?: Draft | null
  site?: string
  onApply: (template: Draft) => void
  /** `info` says which sample was saved and whether it is a new file, so the
   *  caller can offer to import its specs. The id may be a different template
   *  from `formatId`: choosing to keep an existing template files the sample
   *  under that one instead. */
  onSaved?: (formatId: number, info?: SavedInfo) => void
  onClose: () => void
  /** Called when the admin changes the destination 廠區 from inside the
   *  wizard, so the row's form and the wizard never disagree about it. */
  onSiteChange?: (domain: string | null) => void
}

export interface SavedInfo {
  sampleId: number | null
  newSample: boolean
  formatName: string
}

export default function FormatWizard({
  vendorId, vendorCode, formatId, initialTemplate, site, onApply, onSaved, onClose,
  onSiteChange,
}: Props) {
  const { t } = useTranslation('settings')

  const [busy, setBusy] = useState<'detect' | 'dry' | 'save' | null>(null)
  const isAdmin = useAuthStore((st) => st.user?.role === 'admin')
  // Where this template will be saved. The wizard is a long task — detect,
  // point-and-click, dry run — and finishing it only to find the result filed
  // under the wrong 廠區 is the kind of thing that costs an afternoon. For a
  // site user there is nothing to choose: it is theirs.
  const siteControl = isAdmin && onSiteChange ? (
    <span className="mr-2 flex items-center gap-2">
      <span className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
        {t('vendors.formatSite')}
      </span>
      <Select
        size="sm"
        align="right"
        className="w-[104px]"
        value={site ?? ''}
        onChange={(v) => onSiteChange(v || null)}
        options={assignableSiteOptions(t('vendors.formatSiteAll'), undefined, true)}
      />
    </span>
  ) : null
  const [error, setError] = useState<string | null>(null)
  const [detected, setDetected] = useState<DetectResponse | null>(null)
  const [grid, setGrid] = useState<GridPreview | null>(null)
  const [draft, setDraft] = useState<Draft>({})
  const [dry, setDry] = useState<DryRunResponse | null>(null)
  const [useAi, setUseAi] = useState(true)
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [dragging, setDragging] = useState(false)
  // The field a grid click will land on. Set by clicking a field row, so
  // the panel and the sheet drive each other in both directions.
  const [focused, setFocused] = useState<string | null>(null)
  // Pointing at a field on the right lights up what it refers to on the left.
  const [hovered, setHovered] = useState<string | null>(null)
  const [panel, setPanel] = useState<'history' | 'samples' | null>(null)
  const sheetRef = useRef<HTMLDivElement>(null)
  // The right-hand panel. A click on the sheet answers "what is this?" at its
  // top; someone who scrolled down to the 型號 card clicked C4 and saw nothing
  // happen, the menu being out of view above. Bring it into view instead.
  const sidePanelRef = useRef<HTMLDivElement>(null)

  const [selection, setSelection] = useState<Selection | null>(null)
  const [infer, setInfer] = useState<{ role: InferRole; result: InferResult } | null>(null)
  // The AI helper's panel.
  const [askOpen, setAskOpen] = useState(false)
  const startGuide = (steps: GuideStep[], patch: Draft | null) => {
    if (patch) setDraft((d) => ({ ...d, ...patch }))
    setAskOpen(false)
    // After the applied settings have rendered the inputs the tour points at.
    window.setTimeout(() => runGuide(steps, t), 300)
  }
  const [filenameOptions, setFilenameOptions] = useState<
    { role: 'product' | 'lot'; options: InferOption[] } | null>(null)

  const [samples, setSamples] = useState<SavedSample[]>([])
  const [revisions, setRevisions] = useState<Revision[]>([])

  const evidence: Record<string, Candidate | null> = detected?.fields ?? {}

  // Saved samples let the preview be reopened without finding the file again —
  // which the 無錫 users cannot reliably do, their file names arriving mojibake.
  useEffect(() => {
    if (!formatId) return
    getRevisions(formatId).then(setRevisions).catch(() => setRevisions([]))
    getSamples(formatId).then(async (list) => {
      setSamples(list)
      // Reopen the template on the file it was built from, showing the saved
      // values — not a fresh detection, which would discard hand edits.
      if (!initialTemplate || list.length === 0) return
      setBusy('detect')
      try {
        const newest = list[0]
        const preview = await previewSample(
          newest.fileToken, newest.sheetSelector ?? undefined)
        setGrid(preview)
        setDraft(initialTemplate)
        setDetected({
          fileToken: newest.fileToken, fileName: newest.fileName, stats: null,
          preview, fields: {}, warnings: [], missing: [], conflicts: [], template: {},
        })
      } catch {
        /* the sample may have been cleaned off disk; fall back to step 1 */
      } finally {
        setBusy(null)
      }
    }).catch(() => setSamples([]))
  }, [formatId, initialTemplate])

  const applyDetection = useCallback((res: DetectResponse) => {
    setDetected(res)
    setGrid(res.preview)
    setDraft(res.template)
    setSelection(null)
    setInfer(null)
    setDry(null)
  }, [])

  // Templates that already read the uploaded file - this vendor's at another
  // site, or another vendor's with the same layout (莫迅 and 新順微 use the same
  // tester). Asked right after upload, before anyone looks at a single field.
  const [existing, setExisting] = useState<ExistingCandidate[] | null>(null)
  const [existingIdx, setExistingIdx] = useState(0)

  // What the draft still lacks. Saving waits on an empty list: a template with
  // no lot or 型號 used to save fine and show its gap only at upload, where it
  // looked like a fault in the CP file. null while being checked.
  const [gaps, setGaps] = useState<TemplateGap[] | null>(null)
  // The site picks the 型號 from its ERP 用料表 at upload (強茂). null until
  // the first check answers: guessing "no" flashed the 型號 red at 強茂 for
  // the seconds the check takes. Kept once known - it depends on the site only.
  const [productFromErp, setProductFromErp] = useState<boolean | null>(null)
  useEffect(() => {
    if (!detected) return
    setGaps(null)
    let current = true
    const h = setTimeout(() => {
      checkTemplate({ vendor_id: vendorId, template: draft, file_token: detected.fileToken || null, site: site ?? '' })
        .then((r) => { if (current) { setGaps(r.gaps); setProductFromErp(!!r.productFromErp) } })
        .catch(() => { if (current) setGaps([]) })
    }, 400)
    return () => { current = false; clearTimeout(h) }
  }, [draft, detected, vendorId, site])

  const runDetect = useCallback(async (f: File) => {
    setBusy('detect'); setError(null); setExisting(null)
    try {
      const res = await detectFormat(f, { useAi, site: site ?? '', vendorCode })
      applyDetection(res)
      // Only when building a new template; editing one is not choosing one.
      if (!formatId && res.fileToken) {
        tryExisting({
          vendor_id: vendorId, file_token: res.fileToken, site: site ?? '',
          template: res.template,
        })
          .then((r) => { setExistingIdx(0); setExisting(r.candidates.length ? r.candidates : null) })
          .catch(() => setExisting(null))
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }, [useAi, applyDetection, formatId, vendorId, site, vendorCode])

  const adopt = async (c: ExistingCandidate) => {
    if (!detected?.fileToken) return
    setBusy('save'); setError(null)
    try {
      const res = await adoptTemplate({
        format_id: c.format_id, vendor_id: vendorId, file_token: detected.fileToken,
        file_name: detected.fileName, site: site ?? '',
      })
      setExisting(null)
      onSaved?.(res.format_id, {
        sampleId: res.sample_id, newSample: true, formatName: res.format_name || c.format_name,
      })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  const reopenSample = async (sample: SavedSample) => {
    setBusy('detect'); setError(null)
    try {
      const preview = await previewSample(sample.fileToken, sample.sheetSelector ?? undefined)
      setGrid(preview)
      setDetected({
        fileToken: sample.fileToken, fileName: sample.fileName, stats: null,
        preview, fields: {}, warnings: [], missing: [], conflicts: [], template: {},
      })
      setDry(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  const runDryRun = async () => {
    if (!detected) return
    setBusy('dry'); setError(null)
    try {
      setDry(await dryRunFormat(detected.fileToken, draft, vendorCode))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  // Set when a new template turns out to be a format this vendor already has
  // a template for. 徐州 built one per Product ID — WAF500062 for 4746,
  // WAF500122 for 4845 — though either reads both files identically.
  const [same, setSame] = useState<{ fileProduct: string | null; matches: SameFormatMatch[] } | null>(null)
  // Which of them the dialog offers. The server sends the best first, so one
  // is shown; a dropdown appears only when there are several.
  const [sameIdx, setSameIdx] = useState(0)

  const saveAsNew = async () => {
    if (!detected) return
    const res = await saveTemplate({
      vendor_id: vendorId, template: draft, format_id: formatId ?? null,
      file_token: detected.fileToken, file_name: detected.fileName, site: site ?? '',
    })
    onSaved?.(res.id, {
      sampleId: res.sample_id, newSample: res.new_sample,
      formatName: draft.format_name || vendorCode,
    })
    onApply(draft)
  }

  const persist = async () => {
    if (!detected) return
    setBusy('save'); setError(null)
    try {
      // Only for a new template: editing an existing one is not creating a
      // second of anything.
      if (!formatId && detected.fileToken) {
        const found = await checkSameFormat({
          vendor_id: vendorId, file_token: detected.fileToken, template: draft, site: site ?? '',
        })
        if (found.matches.length > 0) {
          setSame({ fileProduct: found.file_product, matches: found.matches })
          setSameIdx(0)
          return
        }
      }
      await saveAsNew()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  const keepExisting = async (m: SameFormatMatch) => {
    if (!detected?.fileToken) return
    setBusy('save'); setError(null)
    try {
      const res = await attachSample({
        format_id: m.format_id, file_token: detected.fileToken, file_name: detected.fileName,
      })
      setSame(null)
      onSaved?.(res.format_id, {
        sampleId: res.sample_id, newSample: true, formatName: res.format_name || m.format_name,
      })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  const createAnyway = async () => {
    setSame(null)
    setBusy('save'); setError(null)
    try {
      await saveAsNew()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  const switchSheet = async (sheet: string) => {
    if (!detected) return
    // Re-detect, not just redraw. Row and column numbers describe one sheet;
    // carrying them across to another is carrying an answer to a different
    // question, and 金氏芯 — whose dies sit on a third sheet — arrived at an
    // empty panel with nothing to do but fill it in by hand.
    setBusy('detect')
    try {
      setDraft((d) => ({ ...d, sheet_selector: sheet }))
      setGrid(await previewSample(detected.fileToken, sheet))
      const fresh = await detectFormat({ fileToken: detected.fileToken },
                                       { useAi, sheet, site: site ?? '', vendorCode })
      applyDetection(fresh)
      setDraft((d) => ({ ...d, sheet_selector: sheet }))
    } finally {
      setBusy(null)
    }
  }

  const setField = (patch: Draft) => {
    // Pointing the 型號 at the file — a cell, a column, a label, the name —
    // ends 「上傳時選擇」: the two are alternatives, never both.
    const readsProduct = (['product_id_cell', 'product_id_col', 'product_id_label',
                           'product_id_filename_pattern'] as const).some((k) => patch[k])
    const next = readsProduct && !('product_at_upload' in patch)
      ? { ...patch, product_at_upload: false } : patch
    setDraft((d) => ({ ...d, ...next }))
    setDry(null)
  }

  const askInfer = async (role: InferRole) => {
    if (!detected || selection?.kind !== 'cell') return
    const result = await inferFromCell(
      detected.fileToken, selection.row, selection.col, role,
      { sheet: (draft.sheet_selector as string) ?? undefined,
        dataStartRow: (draft.data_start_row as number) ?? null })
    setInfer({ role, result })
  }

  const askFilename = async (role: 'product' | 'lot') => {
    if (!detected) return
    setFilenameOptions({ role, options: await inferFromFilename(detected.fileName, role) })
  }

  /** Put the clicked row/column into whichever field is armed. */
  const assignFocused = (sel: Selection) => {
    if (!focused) return
    const wantsColumn = COL_ROLES.some((c) => c.key === focused)
    const value = sel.kind === 'row' ? sel.row
      : sel.kind === 'col' ? sel.col
        : wantsColumn ? sel.col : sel.row
    setField({ [focused]: value } as Draft)
    setFocused(null)
  }

  /** Which roles land on each row / column / cell, for the grid overlay. */
  /** Row / column the highlighted field points at, for the sheet overlay. */
  const spotlight = useMemo(() => {
    const key = focused ?? hovered
    if (!key) return null
    const value = draft[key as keyof VendorFormat]
    if (typeof value !== 'number') return null
    const isCol = COL_ROLES.some((c) => c.key === key) || key === 'wafer_id_col'
    return { kind: isCol ? 'col' as const : 'row' as const, index: value, key }
  }, [focused, hovered, draft])

  // A highlighted row is usually below the fold — the header row of a real file
  // sits at row 15 or 19, well past what the preview shows at rest.
  useEffect(() => {
    if (!spotlight || !sheetRef.current) return
    const sel = spotlight.kind === 'row'
      ? `[data-row="${spotlight.index}"]`
      : `[data-col="${spotlight.index}"]`
    const el = sheetRef.current.querySelector(sel)
    el?.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' })
  }, [spotlight])

  const marks = useMemo(() => {
    const rows = new Map<number, Tone>()
    const cols = new Map<number, Tone>()
    const cells = new Map<string, Tone>()
    for (const r of ROW_ROLES) {
      const v = draft[r.key as keyof VendorFormat]
      if (typeof v === 'number') rows.set(v, r.tone)
    }
    for (const c of COL_ROLES) {
      const v = draft[c.key as keyof VendorFormat]
      if (typeof v === 'number') cols.set(v, c.tone)
    }
    if (draft.wafer_id_source === 'column' && typeof draft.wafer_id_col === 'number') {
      cols.set(draft.wafer_id_col, 'rose')
    }
    for (const [key, tone] of [
      ['wafer_id_cell', 'rose'], ['product_id_cell', 'fuchsia'], ['lot_id_cell', 'lime'],
    ] as const) {
      const rc = parseCellRef(draft[key as keyof VendorFormat])
      if (rc) cells.set(`${rc[0]},${rc[1]}`, tone)
    }
    return { rows, cols, cells }
  }, [draft])

  const missing = detected?.missing ?? []
  const isWeak = (key: string) => {
    if (missing.includes(key)) return true
    const c = evidence[key]
    return !!c && c.confidence < LOW_CONFIDENCE
  }

  /* ── step 1: pick a file ── */
  if (!detected) {
    return (
      <Shell title={t('wizard.title')} onClose={onClose} actions={siteControl}>
        <div className="p-7 flex flex-col gap-5">
          <div className="flex justify-center">
            <StepRail active={0} t={t} />
          </div>

          {/* Dropping a file is the fastest path, so the drop target is the
              main affordance and the file picker sits inside it. */}
          <label
            onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault()
              setDragging(false)
              const f = e.dataTransfer.files?.[0]
              if (f) void runDetect(f)
            }}
            className={`relative flex flex-col items-center justify-center gap-3 px-6 py-12
                        border-2 border-dashed transition-colors cursor-pointer ${
              busy === 'detect' ? 'border-accent bg-accent/5 cursor-wait'
                : dragging ? 'border-accent bg-accent/10'
                  : 'border-border-light hover:border-accent hover:bg-accent/5'}`}
          >
            {busy === 'detect' ? (
              <>
                <Loader2 size={30} className="text-accent animate-spin" />
                <span className="font-heading text-[15px] uppercase tracking-[1px] text-accent">
                  {t('wizard.detecting')}
                </span>
                <span className="text-[13px] text-text-muted">{t('wizard.detectingHint')}</span>
              </>
            ) : (
              <>
                <Upload size={30} className={dragging ? 'text-accent' : 'text-text-muted'} />
                <span className="font-heading text-[16px] uppercase tracking-[1px]
                                 text-text-primary">
                  {t('wizard.dropHere')}
                </span>
                <span className="text-[13px] text-text-muted">{t('wizard.orClick')}</span>
                <span className="flex flex-wrap justify-center gap-1.5 mt-1">
                  {['.xlsx', '.xlsm', '.xls', '.csv', '.txt', '.dbf'].map((ext) => (
                    <span key={ext} className="px-2 py-0.5 bg-bg-page text-text-muted
                                               text-[12px] font-mono rounded">{ext}</span>
                  ))}
                </span>
              </>
            )}
            <input type="file" className="hidden" accept=".xlsx,.xlsm,.xls,.csv,.txt,.dbf"
                   disabled={busy === 'detect'}
                   onChange={(e) => { const f = e.target.files?.[0]; if (f) void runDetect(f) }} />
          </label>

          <p className="text-[13.5px] text-text-secondary leading-relaxed">
            {formatId ? t('wizard.reDetectIntro') : t('wizard.introText')}
          </p>

          <label className="flex items-start gap-2.5 px-3 py-2.5 border border-border-light
                            cursor-pointer hover:border-accent transition-colors">
            <input type="checkbox" checked={useAi} className="mt-0.5"
                   onChange={(e) => setUseAi(e.target.checked)} />
            <span className="flex flex-col gap-0.5">
              <span className="text-[13.5px] text-text-primary flex items-center gap-1.5">
                <Cpu size={14} className="text-accent" /> {t('wizard.useAi')}
              </span>
              <span className="text-[12.5px] text-text-muted leading-snug">
                {t('wizard.useAiHint')}
              </span>
            </span>
          </label>

          {samples.length > 0 && (
            <div className="flex flex-col gap-2">
              <div className="flex items-center gap-2 text-[12px] font-heading uppercase
                              tracking-[1.5px] text-text-muted">
                <FileClock size={14} /> {t('wizard.savedSamples')}
              </div>
              <SampleList samples={samples} current="" t={t}
                          onOpen={(x) => void reopenSample(x)} />
            </div>
          )}
          {error && <Banner tone="error">{error}</Banner>}
        </div>
      </Shell>
    )
  }

  /** After a click on the sheet: the panel's top, where its choices are. */
  const showChoices = () => {
    requestAnimationFrame(() => sidePanelRef.current?.scrollTo({ top: 0, behavior: 'smooth' }))
  }

  /* ── step 2: confirm by clicking ── */
  const selectedValue = selection?.kind === 'cell'
    ? grid?.rows[selection.row - 1]?.[selection.col - 1] ?? '' : ''

  return (
    <Shell title={`${t('wizard.title')} — ${detected.fileName}`} onClose={onClose} wide
           actions={
             <>
               {siteControl}
               <HeaderButton icon={<Upload size={15} />} label={t('wizard.changeSample')}
                             onClick={() => { setDetected(null); setPanel(null) }} />
               <HeaderButton icon={<History size={15} />} label={t('wizard.history')}
                             active={panel === 'history'}
                             onClick={() => setPanel(panel === 'history' ? null : 'history')} />
             </>
           }>
      {panel === 'history' && (
        <HistoryModal
          revisions={revisions} current={detected.fileToken}
          hasFormat={!!formatId} t={t}
          onOpenSample={(token) => {
            const s = samples.find((x) => x.fileToken === token)
            if (s) { void reopenSample(s); setPanel(null) }
          }}
          onClose={() => setPanel(null)} />
      )}
      <div className="flex flex-col lg:flex-row min-h-0 flex-1">
        {/* left: the sheet */}
        <div className="flex-1 min-w-0 flex flex-col border-r border-border-light">
          <div className="px-4 pt-3 pb-1"><StepRail active={1} t={t} compact /></div>
          <div className="px-4 py-2 border-b border-border-light flex items-center gap-3 flex-wrap">
            <span className="text-[12px] text-text-muted">{t('wizard.clickHint')}</span>
            <div className="ml-auto flex items-center gap-2">
              {grid && grid.sheets.length > 1 && (
                <select value={(draft.sheet_selector as string) ?? grid.sheetUsed}
                        onChange={(e) => void switchSheet(e.target.value)}
                        className="text-[11px] border border-border-light px-2 py-1 bg-bg-page">
                  {grid.sheets.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              )}
              {/* 广闳 puts failing dies on a second sheet with the same header;
                  read alone, the yield comes out too high. Detection ticks this
                  when another sheet's header matches; only those are merged. */}
              {grid && grid.sheets.length > 1 && (
                <label className="flex items-center gap-1.5 text-[11.5px] text-text-secondary
                                  cursor-pointer" title={t('wizard.mergeSheetsHint')}>
                  <input type="checkbox" checked={!!draft.merge_sheets}
                         onChange={(e) => setField({ merge_sheets: e.target.checked })} />
                  {t('wizard.mergeSheets')}
                </label>
              )}
              <span className="text-[11px] text-text-muted">
                {grid?.nRows} × {grid?.nCols}
                {grid?.delimiter ? ` · ${grid.delimiter}` : ''}
                {grid?.encoding ? ` · ${grid.encoding}` : ''}
              </span>
            </div>
          </div>

          <div ref={sheetRef} data-guide="sheet" className="overflow-auto flex-1 max-h-[46vh]">
            <table className="border-collapse font-mono text-[11px] whitespace-nowrap">
              <thead className="sticky top-0 z-10">
                <tr>
                  <th className="bg-bg-page border border-border-light px-2 py-1 sticky left-0 z-20" />
                  {Array.from({ length: grid?.nCols ?? 0 }, (_, i) => i + 1).map((c) => {
                    const tone = marks.cols.get(c)
                    const active = selection?.kind === 'col' && selection.col === c
                    const lit = spotlight?.kind === 'col' && spotlight.index === c
                    return (
                      <th key={c} data-col={c}
                          onClick={() => { setSelection({ kind: 'col', col: c }); setInfer(null); showChoices() }}
                          className={`border border-border-light px-2 py-1 font-semibold cursor-pointer
                            hover:bg-accent/20 transition-colors relative
                            ${tone ? TONE[tone].band : 'bg-bg-page'}
                            ${lit ? 'ring-2 ring-inset ring-accent bg-accent/25' : ''}
                            ${active ? 'ring-2 ring-inset ring-accent' : ''}`}>
                        {colName(c)}
                        {lit && (
                          <span className="absolute -top-0.5 left-1/2 -translate-x-1/2 -translate-y-full
                                           px-1.5 py-0.5 bg-accent text-white text-[10px]
                                           whitespace-nowrap z-30 pointer-events-none">
                            {t(FIELD_LABEL[spotlight.key] ?? 'wizard.roleWaferCol')}
                          </span>
                        )}
                      </th>
                    )
                  })}
                </tr>
              </thead>
              <tbody>
                {(grid?.rows ?? []).map((row, ri) => {
                  const r = ri + 1
                  const rowTone = marks.rows.get(r)
                  const rowActive = selection?.kind === 'row' && selection.row === r
                  const rowLit = spotlight?.kind === 'row' && spotlight.index === r
                  return (
                    <tr key={r} data-row={r} className={`${rowTone ? TONE[rowTone].band : ''} ${
                      rowLit ? 'outline outline-2 -outline-offset-2 outline-accent bg-accent/15' : ''}`}>
                      <td onClick={() => { setSelection({ kind: 'row', row: r }); setInfer(null); showChoices() }}
                          className={`border border-border-light px-2 py-1 text-right text-text-muted
                            font-semibold sticky left-0 bg-bg-page z-10 cursor-pointer relative
                            hover:bg-accent/20 ${rowActive ? 'ring-2 ring-inset ring-accent' : ''}
                            ${rowLit ? 'bg-accent text-white' : ''}`}>
                        {r}
                        {rowLit && (
                          <span className="absolute left-full top-1/2 -translate-y-1/2 ml-1
                                           px-1.5 py-0.5 bg-accent text-white text-[10px]
                                           whitespace-nowrap z-30 pointer-events-none">
                            {t(FIELD_LABEL[spotlight.key] ?? '')}
                          </span>
                        )}
                      </td>
                      {row.map((cell, ci) => {
                        const c = ci + 1
                        const cellTone = marks.cells.get(`${r},${c}`)
                        const colTone = marks.cols.get(c)
                        const active = selection?.kind === 'cell'
                          && selection.row === r && selection.col === c
                        return (
                          <td key={c}
                              onClick={() => { setSelection({ kind: 'cell', row: r, col: c }); setInfer(null); showChoices() }}
                              className={`border border-border-light px-2 py-1 max-w-[150px]
                                overflow-hidden cursor-pointer hover:bg-accent/20
                                ${cellTone ? TONE[cellTone].band : ''}
                                ${!cellTone && !rowTone && colTone ? TONE[colTone].band : ''}
                                ${active ? 'ring-2 ring-inset ring-accent' : ''}`}>
                            {cell ?? ''}
                          </td>
                        )
                      })}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          {/* dry run */}
          <div className="border-t border-border-light p-3 overflow-auto max-h-[30vh]">
            <div className="flex items-center gap-3 mb-2 flex-wrap">
              <button onClick={() => void runDryRun()} disabled={busy === 'dry'}
                      className="flex items-center gap-2 px-4 py-2 border border-accent text-accent
                                 font-heading text-[12px] uppercase tracking-[1px]
                                 hover:bg-accent hover:text-white transition-colors disabled:opacity-50">
                {busy === 'dry' ? <Loader2 size={14} className="animate-spin" /> : <Play size={14} />}
                {t('wizard.dryRun')}
              </button>
              <span className="text-[11px] text-text-muted">{t('wizard.dryRunHint')}</span>
            </div>
            {dry && <DryRunPanel dry={dry} t={t} />}
          </div>
        </div>

        {/* right: every field, editable */}
        <div ref={sidePanelRef}
             className="w-full lg:w-[430px] shrink-0 overflow-auto max-h-[80vh] p-4 flex flex-col gap-4">

          {/* Everything the system decided, and anything still missing, first
              in the panel: users do not scroll, so notices left at the bottom
              were never seen - nor the fact that a field had been guessed. */}
          <DecisionSummary gaps={gaps} filled={detected.filled ?? []} warnings={detected.warnings}
                           stats={detected.stats ?? null} t={t} />

          {/* What a click on the sheet means, when there is one. Kept above the
              field list so the answer appears where the user is looking. */}
          {selection?.kind === 'cell' && (
            <ChoicePanel key={`c${selection.row},${selection.col}`} hint={t('wizard.choiceHint')}
                         title={t('wizard.cellIs', {
              ref: `${colName(selection.col)}${selection.row}`,
              value: String(selectedValue ?? '').slice(0, 40) || '—',
            })}>
              {focused ? (
                <button
                  onClick={() => { assignFocused(selection); setSelection(null) }}
                  className="w-full text-left px-3 py-2 border border-accent bg-accent/5
                             text-[13px] text-accent hover:bg-accent/10 transition-colors">
                  {t('wizard.assignTo', { field: t(FIELD_LABEL[focused]) })}
                </button>
              ) : (
                <>
                  <div className="flex flex-wrap gap-1.5">
                    {CELL_ROLES.map((role) => (
                      <RoleButton key={role.role} tone={role.tone}
                                  active={infer?.role === role.role}
                                  label={t(role.labelKey)}
                                  onClick={() => void askInfer(role.role)} />
                    ))}
                  </div>
                  {infer && (
                    <div className="flex flex-col gap-1.5 mt-2">
                      {infer.result.options.length === 0 && (
                        <p className="text-[12px] text-text-muted">{t('wizard.noOptions')}</p>
                      )}
                      {infer.result.options.map((o) => (
                        <OptionRow key={o.key} option={o}
                                   onPick={() => { setField(o.fields as Draft); setInfer(null); setSelection(null) }} />
                      ))}
                    </div>
                  )}
                </>
              )}
            </ChoicePanel>
          )}

          {(selection?.kind === 'row' || selection?.kind === 'col') && focused && (
            <Section title={selection.kind === 'row'
              ? t('wizard.rowIs', { row: selection.row })
              : t('wizard.colIs', { col: colName(selection.col) })}>
              <button
                onClick={() => { assignFocused(selection); setSelection(null) }}
                className="w-full text-left px-3 py-2 border border-accent bg-accent/5
                           text-[13px] text-accent hover:bg-accent/10 transition-colors">
                {t('wizard.assignTo', { field: t(FIELD_LABEL[focused]) })}
              </button>
            </Section>
          )}

          {(selection?.kind === 'row' || selection?.kind === 'col') && !focused && (
            <ChoicePanel key={selection.kind === 'row' ? `r${selection.row}` : `k${selection.col}`}
                         hint={t('wizard.choiceHint')}
                         title={selection.kind === 'row'
              ? t('wizard.rowIs', { row: selection.row })
              : t('wizard.colIs', { col: colName(selection.col) })}>
              <div className="flex flex-wrap gap-1.5">
                {(selection.kind === 'row' ? ROW_ROLES : COL_ROLES).map((role) => (
                  <RoleButton key={role.key} tone={role.tone}
                              active={draft[role.key as keyof VendorFormat] ===
                                (selection.kind === 'row' ? selection.row : selection.col)}
                              label={t(role.labelKey)}
                              onClick={() => setField({
                                [role.key]: selection.kind === 'row' ? selection.row : selection.col,
                              } as Draft)} />
                ))}
                {selection.kind === 'col' && (
                  <RoleButton tone="rose"
                              active={draft.wafer_id_source === 'column'
                                && draft.wafer_id_col === selection.col}
                              label={t('wizard.roleWaferCol')}
                              onClick={() => setField({
                                wafer_id_source: 'column', wafer_id_col: selection.col,
                                wafer_id_cell: null, wafer_id_label: null, wafer_id_pattern: null,
                              })} />
                )}
              </div>
            </ChoicePanel>
          )}

          <WaferSourceEditor draft={draft} grid={grid} fileName={detected.fileName}
                             onChange={setField} t={t} />

          {/* Only when the file has no bin 1. Every other vendor counts bin 1
              and has nothing to decide here, so showing the block to them would
              be inviting a change where none is wanted. Shown next to the wafer
              source because that is the other thing a yield depends on, and
              because this is where the detector said it. */}
          <PassRuleEditor draft={draft} onChange={setField} t={t} />

          <MetaEditor draft={draft} grid={grid} fileToken={detected.fileToken} productFromErp={productFromErp}
                      onChange={setField}
                      onAskFilename={askFilename} filenameOptions={filenameOptions}
                      onPickFilename={(o) => { setField(o.fields as Draft); setFilenameOptions(null) }}
                      t={t} />

          {/* The whole mapping, editable. Everything the parser needs is listed
              here whether it was detected or not, so a gap is visible as an
              empty required field rather than only as a failed dry run. */}
          <Section title={t('wizard.mappingTitle')}>
            <p className="text-[12px] text-text-muted -mt-1">{t('wizard.mappingHint')}</p>
            <div className="flex flex-col gap-1 mt-1">
              {ROW_ROLES.map((r) => (
                <FieldRow key={r.key} guide={r.key} kind="row" tone={r.tone}
                          label={t(r.labelKey)} required={'required' in r ? r.required : false}
                          value={draft[r.key as keyof VendorFormat] as number | null}
                          candidate={evidence[r.key] ?? null} weak={isWeak(r.key)}
                          focused={focused === r.key}
                          onFocus={() => setFocused(focused === r.key ? null : r.key)}
                          onHover={(on) => setHovered(on ? r.key : null)}
                          onChange={(v) => setField({ [r.key]: v } as Draft)} t={t} />
              ))}
              {COL_ROLES.map((c) => (
                <FieldRow key={c.key} guide={c.key} kind="col" tone={c.tone}
                          label={t(c.labelKey)} required={'required' in c ? c.required : false}
                          value={draft[c.key as keyof VendorFormat] as number | null}
                          candidate={evidence[c.key] ?? null} weak={isWeak(c.key)}
                          focused={focused === c.key}
                          onFocus={() => setFocused(focused === c.key ? null : c.key)}
                          onHover={(on) => setHovered(on ? c.key : null)}
                          onChange={(v) => setField({ [c.key]: v } as Draft)} t={t} />
              ))}
            </div>
          </Section>



          <Collapse title={t('wizard.advanced')} open={showAdvanced}
                    onToggle={() => setShowAdvanced((v) => !v)}>
            <AdvancedFields draft={draft} onChange={setField} t={t} />
          </Collapse>

        </div>
      </div>

      <div className="border-t border-border-light px-5 py-3 flex items-center gap-3">
        {error && <span className="text-[12px] text-error">{error}</span>}
        {gaps && gaps.length > 0 && (
          <div className="flex min-w-0 flex-wrap items-center gap-1.5 text-[12px] text-error" data-testid="template-gaps">
            <AlertTriangle size={13} className="shrink-0" />
            <span className="font-semibold">{t('wizard.gapsTitle')}</span>
            {gaps.map((g) => (
              <span key={g.key} title={g.hint} className="border border-error/40 bg-error/10 px-1.5 py-0.5">
                {g.label}：{g.hint}
              </span>
            ))}
          </div>
        )}
        <div className="ml-auto flex items-center gap-2">
          <button data-guide="save" onClick={() => void persist()} disabled={busy === 'save' || gaps === null || gaps.length > 0}
                  title={gaps && gaps.length ? t('wizard.gapsBlock') : undefined}
                  className="flex items-center gap-2 px-5 py-2 bg-accent text-white
                             font-heading text-[12px] uppercase tracking-[1px]
                             hover:opacity-90 disabled:opacity-50 disabled:cursor-not-allowed">
            {busy === 'save' || gaps === null ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
            {t('wizard.saveTemplate')}
          </button>
        </div>
      </div>

      {/* Not "覆蓋?": that reads as "this will wipe what is there", and the
          safe-looking answer would always be to make another. One template is
          offered — the server ranks them — with a dropdown only when the
          vendor already has several that read this file. */}
      {same && (() => {
        const m = same.matches[Math.min(sameIdx, same.matches.length - 1)]
        return (
          <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/40 p-6">
            <div className="w-full max-w-[480px] bg-bg-card">
              <div className="border-b border-border-light px-6 py-4">
                <h3 className="font-heading text-base font-bold text-text-primary">{t('wizard.sameTitle')}</h3>
              </div>
              <div className="flex flex-col gap-4 px-6 py-5 text-[13px]">
                {same.matches.length > 1 && (
                  <Select
                    value={String(m.format_id)}
                    onChange={(v) => setSameIdx(same.matches.findIndex((x) => String(x.format_id) === v))}
                    options={same.matches.map((x) => ({ value: String(x.format_id), label: x.format_name }))}
                  />
                )}
                <p className="text-text-secondary">
                  {t('wizard.sameBody', { name: m.format_name, wafers: m.wafers, params: m.params })}
                </p>
                <div className="flex flex-col gap-2">
                  <button
                    onClick={() => void keepExisting(m)}
                    disabled={busy === 'save'}
                    className="flex items-center justify-center gap-2 bg-accent px-4 py-2.5 text-white
                               hover:opacity-90 disabled:opacity-50 cursor-pointer"
                  >
                    {busy === 'save' && <Loader2 size={14} className="animate-spin" />}
                    {t('wizard.sameKeep', { name: m.format_name })}
                  </button>
                  <p className="text-center text-[11.5px] text-text-muted">{t('wizard.sameKeepHint')}</p>
                  <button
                    onClick={() => void createAnyway()}
                    disabled={busy === 'save'}
                    className="border border-border-light px-4 py-2 text-text-secondary
                               hover:bg-bg-page disabled:opacity-50 cursor-pointer"
                  >
                    {t('wizard.sameCreate')}
                  </button>
                </div>
              </div>
              <div className="flex items-center border-t border-border-light px-6 py-3">
                <span className="text-[11.5px] text-text-muted">{t('wizard.sameSafe')}</span>
                <button onClick={() => setSame(null)} disabled={busy === 'save'}
                        className="ml-auto px-3 py-1.5 text-sm text-text-secondary hover:text-text-primary cursor-pointer">
                  {t('wizard.sameCancel')}
                </button>
              </div>
            </div>
          </div>
        )
      })()}
      {existing && !same && (() => {
        const c = existing[Math.min(existingIdx, existing.length - 1)]
        const joins = c.own_site && c.same_vendor
        return (
          // Closable like any dialog (X, Esc, a click outside): it had only
          // its two answers, so the way out was to reload the page.
          <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/40 p-6"
               onClick={(e) => { if (e.target === e.currentTarget && busy !== 'save') setExisting(null) }}
               onKeyDown={(e) => { if (e.key === 'Escape' && busy !== 'save') setExisting(null) }}
               tabIndex={-1} ref={(el) => el?.focus()}>
            <div className="w-full max-w-[480px] bg-bg-card" data-testid="existing-template">
              <div className="flex items-center border-b border-border-light px-6 py-4">
                <h3 className="font-heading text-base font-bold text-text-primary">{t('wizard.exTitle')}</h3>
                <button onClick={() => setExisting(null)} disabled={busy === 'save'}
                        title={t('wizard.exClose')} data-testid="existing-close"
                        className="ml-auto p-1 text-text-muted hover:text-text-primary disabled:opacity-50">
                  <X size={18} />
                </button>
              </div>
              <div className="flex flex-col gap-4 px-6 py-5 text-[13px]">
                {existing.length > 1 && (
                  <Select
                    value={String(c.format_id)}
                    onChange={(v) => setExistingIdx(existing.findIndex((x) => String(x.format_id) === v))}
                    // Vendor by name and site by name: "LY・PANJIT" read as a code
                    // nobody recognised (力源, a vendor on the same tester).
                    options={existing.map((x) => ({
                      value: String(x.format_id),
                      label: `${x.format_name}（${x.vendor_name || x.vendor_code}・${siteLabel(x.domain)}`
                        + `${x.same_vendor ? '' : '・' + t('wizard.exOtherVendorShort')}）`,
                    }))}
                  />
                )}
                <div className="flex flex-col gap-1">
                  <p className="text-text-primary">{t('wizard.exBody', { name: c.format_name })}</p>
                  <p className="text-text-primary">
                    {t('wizard.exBodyStats', { wafers: c.wafers ?? '-', params: c.params, lot: c.lot ?? '-' })}
                  </p>
                  <p className="text-[11.5px] text-text-muted">
                    {c.same_vendor ? t('wizard.exSameVendor') : t('wizard.exOtherVendor')}
                    {' · '}
                    {t('wizard.exFrom', { vendor: `${c.vendor_code} ${c.vendor_name}`.trim(), site: siteLabel(c.domain) })}
                  </p>
                </div>
                <div className="flex flex-col gap-2">
                  <button
                    onClick={() => void adopt(c)}
                    disabled={busy === 'save'}
                    className="flex items-center justify-center gap-2 bg-accent px-4 py-2.5 text-white
                               hover:opacity-90 disabled:opacity-50 cursor-pointer"
                  >
                    {busy === 'save' && <Loader2 size={14} className="animate-spin" />}
                    {joins ? t('wizard.exUse') : t('wizard.exCopy')}
                  </button>
                  <p className="text-center text-[11.5px] text-text-muted">
                    {joins ? t('wizard.exUseHint') : t('wizard.exCopyHint', { vendor: vendorCode })}
                  </p>
                  <button
                    onClick={() => setExisting(null)}
                    disabled={busy === 'save'}
                    className="border border-border-light px-4 py-2 text-text-secondary
                               hover:bg-bg-page disabled:opacity-50 cursor-pointer"
                  >
                    {t('wizard.exNew')}
                  </button>
                </div>
              </div>
              <div className="flex items-center border-t border-border-light px-6 py-3">
                <span className="text-[11.5px] text-text-muted">{t('wizard.sameSafe')}</span>
              </div>
            </div>
          </div>
        )
      })()}

      {/* The template helper: above the page in its own corner, not part of
          the form (2026-12-10); there only while the wizard is open. Kept
          mounted while closed so a reply survives closing it. */}
      <AskAiDock open={askOpen} onToggle={() => setAskOpen((v) => !v)} alert={(gaps ?? []).length > 0} t={t}>
        <AskAiBox fileToken={detected.fileToken} draft={draft} vendorCode={vendorCode}
                  focus={focused} gaps={gaps ?? []}
                  onApply={(patch) => setDraft((d) => ({ ...d, ...patch }))}
                  onGuide={startGuide} t={t} />
      </AskAiDock>
    </Shell>
  )
}

/* ── pieces ── */

function Shell({ title, onClose, wide, actions, children }: {
  title: string; onClose: () => void; wide?: boolean
  actions?: React.ReactNode; children: React.ReactNode
}) {
  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <div className={`relative bg-bg-card border border-border-light shadow-2xl flex flex-col
                       max-h-[92vh] w-full ${wide ? 'max-w-[1440px]' : 'max-w-2xl'}`}>
        <div className="flex items-center gap-3 px-5 py-3.5 border-b border-border-light">
          <Wand2 size={16} className="text-accent" />
          <span className="font-heading text-[13px] font-bold uppercase tracking-[1px] truncate">
            {title}
          </span>
          <span className="ml-auto flex items-center gap-1">
            {actions}
            <button onClick={onClose} className="p-1.5 text-text-muted hover:text-error">
              <X size={18} />
            </button>
          </span>
        </div>
        {children}
      </div>
    </div>
  )
}

/** Three-step rail, so it is obvious that uploading is not the whole job. */
function StepRail({ active, t, compact }: {
  active: number
  t: (k: string, o?: Record<string, unknown>) => string
  compact?: boolean
}) {
  const steps = [t('wizard.step1'), t('wizard.step2'), t('wizard.step3')]
  return (
    <div className="flex items-center gap-2">
      {steps.map((label, i) => (
        <div key={label} className="flex items-center gap-2">
          <span className={`flex items-center gap-1.5 ${
            i === active ? 'text-accent' : i < active ? 'text-text-tertiary' : 'text-text-muted'}`}>
            <span className={`w-[21px] h-[21px] flex items-center justify-center text-[11px]
                              font-bold rounded-full shrink-0 ${
              i === active ? 'bg-accent text-white'
                : i < active ? 'bg-text-tertiary/20 text-text-tertiary'
                  : 'border border-current'}`}>
              {i + 1}
            </span>
            {(!compact || i === active) && (
              <span className="font-heading text-[13px] uppercase tracking-[1px]">{label}</span>
            )}
          </span>
          {i < steps.length - 1 && (
            <span className={`w-8 h-px ${i < active ? 'bg-text-tertiary/40' : 'bg-border-light'}`} />
          )}
        </div>
      ))}
    </div>
  )
}

/** A section the template cannot work without. The status is stated rather
 *  than implied, because these three drive which product and lot the data is
 *  filed under — and they sat below the fold with no marking at all. */
// Always open (2026-12-10): folding a settled section to one line read as
// "nothing here to check", when what the detection decided is exactly what
// the person is there to confirm.
function SectionRequired({ title, met, explain, children, guide }: {
  title: string; met: boolean; explain: string; children: React.ReactNode; guide?: string
}) {
  return (
    <div data-guide={guide} className={`border px-3 py-2.5 flex flex-col gap-2 ${
      met ? 'border-border-light' : 'border-error/50 bg-error/5'}`}>
      <div className="flex items-center gap-2">
        <span className="font-heading text-[12px] font-bold uppercase tracking-[1.5px]
                         text-text-secondary">
          {title}
        </span>
        <span className="text-error text-[13px] leading-none">*</span>
        {met
          ? <Check size={13} className="text-emerald-600 ml-auto" />
          : <AlertTriangle size={13} className="text-error ml-auto" />}
      </div>
      <p className="text-[12px] text-text-muted leading-relaxed -mt-1">{explain}</p>
      {children}
    </div>
  )
}

function HeaderButton({ icon, label, active, onClick }: {
  icon: React.ReactNode; label: string; active?: boolean; onClick: () => void
}) {
  return (
    <button onClick={onClick} title={label}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 text-[12px] transition-colors ${
              active ? 'bg-accent text-white'
                : 'text-text-muted hover:text-accent hover:bg-accent/10'}`}>
      {icon}
      <span className="hidden md:inline">{label}</span>
    </button>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-2">
      <div className="font-heading text-[11px] font-bold uppercase tracking-[1.5px] text-text-muted">
        {title}
      </div>
      {children}
    </div>
  )
}

/** "What is this cell / row / column?" — the answer to a click on the sheet.
 *  Framed and briefly flashed, because as one grey caption over three small
 *  buttons it read as part of the settings below it, and people scrolled past
 *  it looking for where to choose. Remounted per selection (key) so each new
 *  click flashes again. */
function ChoicePanel({ title, hint, children }: {
  title: string; hint: string; children: React.ReactNode
}) {
  return (
    <div className="flex flex-col gap-2 border-2 border-accent bg-accent/5 px-3 py-2.5
                    animate-[choice-flash_0.9s_ease-out]">
      <div className="text-[12.5px] font-semibold text-accent break-all">{title}</div>
      <div className="text-[11.5px] text-text-secondary -mt-1">{hint}</div>
      {children}
    </div>
  )
}

function Collapse({ title, open, onToggle, icon, children }: {
  title: string; open: boolean; onToggle: () => void
  icon?: React.ReactNode; children: React.ReactNode
}) {
  return (
    <div className="border border-border-light">
      <button onClick={onToggle}
              className="w-full flex items-center gap-2 px-3 py-2 text-[11px] font-heading
                         uppercase tracking-[1.5px] text-text-muted hover:text-accent">
        {icon}
        {title}
        <ChevronDown size={13} className={`ml-auto transition-transform ${open ? '' : '-rotate-90'}`} />
      </button>
      {open && <div className="px-3 pb-3">{children}</div>}
    </div>
  )
}

function RoleButton({ tone, label, active, onClick }: {
  tone: Tone; label: string; active?: boolean; onClick: () => void
}) {
  return (
    <button onClick={onClick}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 text-[11px] border transition-colors ${
              active ? 'border-accent bg-accent/10 text-accent'
                : 'border-border-light text-text-secondary hover:border-accent'}`}>
      <span className={`w-2 h-2 shrink-0 ${TONE[tone].chip}`} />
      {label}
    </button>
  )
}

/** One reading of the clicked cell. The preview value is the headline, because
 *  that is what people recognise — not the source type behind it. */
function TextField({ label, value, onChange, placeholder, hint, invalid, guide }: {
  label: string; value: string; onChange: (v: string) => void
  placeholder?: string; hint?: string
  /** Where the ask-AI walkthrough points (data-guide). */
  guide?: string
  /** Required and not filled in: the field itself is marked, not just its section. */
  invalid?: boolean
}) {
  return (
    <label className="flex flex-col gap-1 mt-2" data-guide={guide}>
      <span className={`text-[12px] ${invalid ? 'text-error' : 'text-text-tertiary'}`}>
        {label}{invalid && <span className="ml-1">*</span>}
      </span>
      <input
        value={value} placeholder={placeholder}
        onChange={(e) => onChange(e.target.value)}
        className={`border px-2 py-1.5 text-[13px] font-mono focus:border-accent outline-none ${
          invalid ? 'border-error/60 bg-error/5' : 'border-border-light bg-bg-page'}`}
      />
      {hint && <span className="text-[11px] text-text-muted leading-snug">{hint}</span>}
    </label>
  )
}

function OptionRow({ option, onPick }: { option: InferOption; onPick: () => void }) {
  return (
    <button onClick={onPick}
            className={`text-left border px-2.5 py-2 hover:border-accent transition-colors ${
              option.recommended ? 'border-accent/60 bg-accent/5' : 'border-border-light'}`}>
      <div className="flex items-baseline gap-2">
        <span className="font-mono text-[13px] font-semibold text-text-primary truncate">
          {option.preview || '—'}
        </span>
        {option.recommended && (
          <span className="text-[9px] px-1 bg-accent text-white shrink-0">建議</span>
        )}
      </div>
      <div className="text-[11px] text-text-tertiary mt-0.5">{option.label}</div>
      {option.note && <div className="text-[10px] text-text-muted mt-0.5">{option.note}</div>}
    </button>
  )
}

/** One mapping field: editable directly, or armed for a click on the sheet. */
function FieldRow({ kind, tone, label, required, value, candidate, weak,
                    focused, onFocus, onHover, onChange, t, guide }: {
  guide?: string
  kind: 'row' | 'col'
  tone: Tone
  label: string
  required?: boolean
  value: number | null | undefined
  candidate: Candidate | null
  weak: boolean
  focused: boolean
  onFocus: () => void
  onHover: (on: boolean) => void
  onChange: (v: number | null) => void
  t: (k: string, o?: Record<string, unknown>) => string
}) {
  const unset = value === null || value === undefined
  const bad = (required && unset) || weak
  const shown = unset ? '' : kind === 'col' ? colName(Number(value)) : String(value)
  return (
    <div data-guide={guide} onMouseEnter={() => onHover(true)} onMouseLeave={() => onHover(false)}
         className={`border px-2.5 py-2 transition-colors ${
      focused ? 'border-accent bg-accent/5'
        : bad ? 'border-error/50 bg-error/5' : 'border-border-light'}`}>
      <div className="flex items-center gap-2">
        <button onClick={onFocus} title={t('wizard.armField')}
                className={`w-2.5 h-2.5 shrink-0 ${TONE[tone].chip}`} />
        <button onClick={onFocus}
                className="text-[13px] text-text-secondary flex-1 truncate text-left
                           hover:text-accent cursor-pointer">
          {label}
          {required && <span className="text-error ml-1">*</span>}
        </button>
        <input
          value={shown}
          onChange={(e) => {
            const raw = ascii(e.target.value).trim()
            if (!raw) return onChange(null)
            onChange(kind === 'col' ? colIndex(raw) : (Number(raw) || null))
          }}
          // Not "F": a grey F read as a value already filled in, and the
          // field then said nothing had been entered.
          placeholder="—"
          className={`w-[62px] border px-1.5 py-1 text-[13px] font-mono text-right
                      bg-bg-page outline-none focus:border-accent ${
            bad ? 'border-error/50' : 'border-border-light'}`}
        />
      </div>
      {focused && (
        <p className="text-[11px] text-accent mt-1">{t('wizard.armedHint2')}</p>
      )}
      {!focused && bad && unset && (
        <p className="text-[11px] text-error mt-1">{t('wizard.requiredMissing')}</p>
      )}
      {!focused && candidate && !unset && (
        <p className={`text-[11px] mt-1 flex items-start gap-1 ${
          weak ? 'text-error' : 'text-text-muted'}`}>
          {candidate.source === 'ai' && <Cpu size={10} className="mt-0.5 shrink-0" />}
          <span className="truncate">{candidate.evidence}</span>
          <b className="shrink-0">{Math.round(candidate.confidence * 100)}%</b>
        </p>
      )}
    </div>
  )
}

const WAFER_MODES = ['column', 'cell', 'label', 'filename', 'single', 'sheet'] as const

/** A label cell folded the way the parser folds it (grid._norm): case, spaces
 *  and separator punctuation dropped, so "Serial ID:" matches "serial id". */
function normLabel(v: unknown): string {
  return v == null ? '' : String(v).replace(/[\s:：#\-_.,，、]+/g, '').toLowerCase()
}

/** The one field the file often cannot supply. Each way of providing it gets
 *  its own input and shows the value it would read, so "not set" is actionable
 *  rather than just a warning. */
function WaferSourceEditor({ draft, grid, fileName, onChange, t }: {
  draft: Draft
  grid: GridPreview | null
  fileName: string
  onChange: (patch: Draft) => void
  t: (k: string, o?: Record<string, unknown>) => string
}) {
  const mode = draft.wafer_id_source ?? null
  const clear: Draft = {
    wafer_id_col: null, wafer_id_cell: null,
    wafer_id_label: null, wafer_id_pattern: null,
  }

  // Readings of the wafer number in the file name, rule included, from the
  // same code the upload runs (S1XK101-AM267444M_02.xls → 「02」). Clicking one
  // replaces writing a regex; the recommended one is applied when the user
  // picks 「从文件名称取」, so XSW's case needs no typing at all.
  const [nameOptions, setNameOptions] = useState<InferOption[]>([])
  useEffect(() => {
    if (!fileName) return
    let stale = false
    inferFromFilename(fileName, 'wafer')
      .then((o) => { if (!stale) setNameOptions(o) })
      .catch(() => { if (!stale) setNameOptions([]) })
    return () => { stale = true }
  }, [fileName])
  const recommended = nameOptions.find((o) => o.recommended)

  const cellValue = (() => {
    const rc = parseCellRef(draft.wafer_id_cell)
    if (!rc || !grid) return null
    return grid.rows[rc[0] - 1]?.[rc[1] - 1] ?? null
  })()

  // As the parser does (_apply_pattern): the pattern, then the separator
  // punctuation trimmed off both ends - 禾纳's label cell holds ",001", the
  // wafer imported as 001, and the preview showing ",001" read as a fault.
  const applyPattern = (raw: string | null): string => {
    if (!raw) return ''
    const trim = (s: string) => s.trim().replace(/^[\s,;:|]+|[\s,;:|]+$/g, '')
    const p = draft.wafer_id_pattern
    if (!p) return trim(raw)
    try {
      const m = new RegExp(p).exec(raw)
      return trim(m ? (m[1] ?? m[0]) : raw)
    } catch {
      return trim(raw)
    }
  }

  // 「标签旁的值」, read the way the parser reads it (grid.label_value): the
  // label matched loosely, its value the first filled cell to the right, else
  // the one below. Without this the preview had no case for labels, read
  // 「尚未获取」 for a source that worked (博盛's "Serial ID: CGLRX0-01"), and
  // the section turned red.
  const labelHit = (() => {
    const want = normLabel(draft.wafer_id_label as string | null)
    if (mode !== 'label' || !want || !grid) return null
    for (const exact of [true, false]) {
      for (let r = 0; r < grid.rows.length; r++) {
        const row = grid.rows[r] ?? []
        for (let c = 0; c < Math.min(row.length, 12); c++) {
          const hay = normLabel(row[c])
          if (!hay || (exact ? hay !== want : !hay.includes(want))) continue
          for (let cc = c + 1; cc < Math.min(c + 8, row.length); cc++) {
            const v = row[cc]
            if (v != null && String(v).trim() !== '') return String(v).trim()
          }
          const below = grid.rows[r + 1]?.[c]
          return below == null ? '' : String(below).trim()
        }
      }
    }
    return null
  })()

  // A cell or label past the rows loaded for the preview cannot be judged
  // here; the dry run reads the whole file. Not red for that.
  const cellBeyond = (() => {
    const rc = parseCellRef(draft.wafer_id_cell)
    return mode === 'cell' && !!rc && !!grid && rc[0] > grid.rows.length
  })()
  const unknown = cellBeyond || (mode === 'label' && !!draft.wafer_id_label && labelHit === null)

  const preview = mode === 'cell' ? applyPattern(cellValue)
    : mode === 'label' ? applyPattern(labelHit)
      : mode === 'filename' ? applyPattern(fileName.replace(/\.[^.]+$/, ''))
        : mode === 'single' ? fileName.replace(/\.[^.]+$/, '')
          // 杰利: one sheet per wafer, named after it (64709223-01-11#).
          : mode === 'sheet' ? applyPattern(grid?.sheetUsed ?? null)
          : mode === 'column' && draft.wafer_id_col
            ? t('wizard.perRowValue', { col: colName(Number(draft.wafer_id_col)) })
            : ''

  // A mode alone is not a source: 「数据列」 with no column read 0 wafers and
  // still showed the green check (XSW). Each mode needs what the parser reads.
  const missingField = mode === 'column' && !draft.wafer_id_col ? t('wizard.waferColumn')
    : mode === 'cell' && !draft.wafer_id_cell ? t('wizard.cellAddress')
      : mode === 'label' && !draft.wafer_id_label ? t('wizard.labelText')
        : null

  const met = !!mode && !missingField && (!!preview || unknown)
  // An existing template opens as it was saved; nothing is changed behind the
  // user's back. But when its wafer source is unfinished (XSW: 「数据列」, no
  // column), or reads the whole file name as the wafer (「从文件名称取」 with the
  // placeholder copied in: N84263-002-Data), the name's own number is offered
  // as a one-click fix.
  const suggest = recommended && (!met
    || (mode === 'filename' && preview !== recommended.preview)) ? recommended : null

  return (
    <SectionRequired title={t('wizard.roleWafer')} met={met} guide="wafer"
                     explain={t('wizard.waferExplain')}>
      {!mode && (
        <p className="text-[12.5px] text-error -mt-1">{t('wizard.waferNotFound')}</p>
      )}
      {missingField && (
        <p className="text-[12.5px] text-error -mt-1">
          {t('wizard.waferIncomplete', { field: missingField })}
        </p>
      )}
      {suggest && (
        <div className="flex items-center gap-2 border border-accent/60 bg-accent/5 px-2.5 py-2">
          <Sparkles size={13} className="text-accent shrink-0" />
          <span className="text-[12.5px] text-text-secondary flex-1">
            {t('wizard.waferSuggest', { value: suggest.preview })}
          </span>
          <button onClick={() => onChange({ ...clear, ...(suggest.fields as Draft) })}
                  className="text-[12px] px-2.5 py-1 bg-accent text-white hover:opacity-90 shrink-0">
            {t('wizard.waferSuggestApply')}
          </button>
        </div>
      )}
      <div className="flex flex-wrap gap-1.5">
        {/* 「每個工作表一片」 only means something for a workbook of several
            sheets; it was missing altogether, so 杰利's template showed no
            choice, an untranslated hint and a red section that read fine. */}
        {WAFER_MODES.filter((m) => m !== 'sheet' || mode === 'sheet' || (grid?.sheets.length ?? 0) > 1).map((m) => (
          <button key={m} data-guide={`wafer-mode-${m}`}
                  onClick={() => onChange({
                    ...clear, wafer_id_source: m,
                    ...(m === 'filename' && recommended ? recommended.fields as Draft : {}),
                  })}
                  className={`px-2.5 py-1.5 text-[12px] border transition-colors ${
                    mode === m ? 'border-accent bg-accent/10 text-accent'
                      : 'border-border-light text-text-secondary hover:border-accent'}`}>
            {t(`wizard.src_${m}`)}
          </button>
        ))}
      </div>
      {mode && (
        <p className="text-[12px] text-text-secondary bg-bg-page border border-border-light
                      px-2.5 py-1.5 leading-relaxed">
          {t(`wizard.srcHint_${mode}`)}
        </p>
      )}

      {mode === 'column' && (
        <TextField label={t('wizard.waferColumn')} placeholder="—" guide="wafer_id_col"
                   invalid={!draft.wafer_id_col}
                   value={draft.wafer_id_col ? colName(Number(draft.wafer_id_col)) : ''}
                   onChange={(v) => onChange({ wafer_id_col: colIndex(v) })} />
      )}
      {mode === 'cell' && (
        <TextField label={t('wizard.cellAddress')} placeholder="B4" guide="wafer_id_cell"
                   hint={t('wizard.cellAddressHint')}
                   invalid={!draft.wafer_id_cell}
                   value={(draft.wafer_id_cell as string) ?? ''}
                   onChange={(v) => onChange({ wafer_id_cell: v || null })} />
      )}
      {mode === 'label' && (
        <TextField label={t('wizard.labelText')} placeholder="Wafer number" guide="wafer_id_label"
                   hint={t('wizard.labelTextHint')}
                   invalid={!draft.wafer_id_label}
                   value={(draft.wafer_id_label as string) ?? ''}
                   onChange={(v) => onChange({ wafer_id_label: v || null })} />
      )}
      {mode === 'filename' && nameOptions.length > 0 && (
        <div className="flex flex-col gap-1.5 mt-1">
          <span className="text-[12px] text-text-tertiary">{t('wizard.waferNameOptions')}</span>
          {nameOptions.map((o) => (
            <OptionRow key={o.key} option={o}
                       onPick={() => onChange({ ...clear, ...(o.fields as Draft) })} />
          ))}
        </div>
      )}
      {mode === 'filename' && (
        <TextField guide="wafer_id_pattern" label={t('wizard.pattern')} placeholder="号(\\d+)$"
                   hint={t('wizard.filenamePatternHint', { name: fileName })}
                   value={(draft.wafer_id_pattern as string) ?? ''}
                   onChange={(v) => onChange({ wafer_id_pattern: v || null })} />
      )}
      {(mode === 'cell' || mode === 'label') && (
        <TextField guide="wafer_id_pattern" label={t('wizard.patternOptional')} placeholder="-(\\d+)$"
                   hint={t('wizard.patternHint')}
                   value={(draft.wafer_id_pattern as string) ?? ''}
                   onChange={(v) => onChange({ wafer_id_pattern: v || null })} />
      )}

      {mode && (
        <div data-guide="wafer-reads" className={`mt-1 px-2.5 py-1.5 border ${preview || unknown
          ? 'bg-bg-page border-border-light' : 'bg-error/5 border-error/60'}`}>
          <span className="text-[11.5px] text-text-muted">{t('wizard.willRead')}</span>
          <span className={`ml-2 font-mono text-[13.5px] ${
            preview ? 'text-text-primary' : unknown ? 'text-text-muted' : 'text-error'}`}>
            {preview || (unknown ? t('wizard.checkOnDryRun') : t('wizard.nothingYet'))}
          </span>
        </div>
      )}
    </SectionRequired>
  )
}

/** Product and lot: show what is currently configured, in words, and offer the
 *  file-name route when the sheet does not carry the value. */
function MetaEditor({ draft, grid, fileToken, onChange, onAskFilename, filenameOptions,
                     onPickFilename, productFromErp, t }: {
  draft: Draft
  /** The 型號 comes from the ERP 用料表 at upload: unset is not missing.
   *  null: not known yet - an unset 型號 is shown as being checked. */
  productFromErp?: boolean | null
  grid: GridPreview | null
  /** Needed to read a cell that lives on another sheet of the same workbook. */
  fileToken: string | null
  onChange: (patch: Draft) => void
  onAskFilename: (role: 'product' | 'lot') => void
  filenameOptions: { role: 'product' | 'lot'; options: InferOption[] } | null
  onPickFilename: (o: InferOption) => void
  t: (k: string, o?: Record<string, unknown>) => string
}) {
  // A reference can name the sheet it lives on — "Summary information!A8" —
  // and that will not be the sheet on screen, so the loaded grid cannot answer
  // for it. Those sheets are fetched and kept, because repeating the reference
  // back is no confirmation that the reference was right: the only answer to
  // "did I fill this in correctly" is the value it reads.
  const [sheets, setSheets] = useState<Record<string, GridPreview | null>>({})
  const wanted = (['product_id', 'lot_id'] as const)
    .map((k) => splitSheetRef(draft[`${k}_cell` as keyof VendorFormat])[0])
    .filter((x): x is string => !!x)
  const wantedKey = wanted.join('|')
  useEffect(() => {
    if (!fileToken) return
    const missing = wanted.filter((n) => !(n in sheets))
    if (!missing.length) return
    let stale = false
    void Promise.all(missing.map((n) => previewSample(fileToken, n)
      .then((g) => [n, g] as const)
      .catch(() => [n, null] as const)))
      .then((pairs) => {
        if (!stale) setSheets((prev) => ({ ...prev, ...Object.fromEntries(pairs) }))
      })
    return () => { stale = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fileToken, wantedKey])

  const describe = (prefix: 'product_id' | 'lot_id') => {
    const cell = draft[`${prefix}_cell` as keyof VendorFormat] as string | null
    const col = draft[`${prefix}_col` as keyof VendorFormat] as number | null
    const label = draft[`${prefix}_label` as keyof VendorFormat] as string | null
    const fromName = draft[`${prefix}_filename_pattern` as keyof VendorFormat] as string | null
    // At an ERP site 「上傳時選擇」 is the ERP pick, so both read as that.
    if (prefix === 'product_id' && productFromErp && !cell && !col && !label && !fromName) return t('wizard.fromErp')
    if (prefix === 'product_id' && productFromErp === null && !draft.product_at_upload
        && !cell && !col && !label && !fromName) return t('wizard.sumChecking')
    if (prefix === 'product_id' && draft.product_at_upload) return t('wizard.atUpload')
    if (fromName) return t('wizard.fromFileName')
    if (cell) return cell
    if (label) return `「${label}」`
    if (col) return t('wizard.perRowValue', { col: colName(Number(col)) })
    return ''
  }

  /** The value this setting actually pulls out of the file, pattern applied. */
  const resolve = (prefix: 'product_id' | 'lot_id'): string => {
    const cell = draft[`${prefix}_cell` as keyof VendorFormat] as string | null
    if (!cell) return ''
    const sheet = splitSheetRef(cell)[0]
    const source = sheet ? sheets[sheet] : grid
    const rc = parseCellRef(cell)
    const raw = rc && source ? source.rows[rc[0] - 1]?.[rc[1] - 1] : null
    if (raw === null || raw === undefined || String(raw).trim() === '') return ''
    const pat = draft[`${prefix}_pattern` as keyof VendorFormat] as string | null
    if (!pat) return String(raw)
    try {
      const m = new RegExp(pat).exec(String(raw))
      return m ? (m[1] ?? m[0]) : ''
    } catch {
      return String(raw)
    }
  }

  /** A cell that points at an empty cell is as good as unset: every upload would
   *  file under a blank 型號 or 批號. Unknown (its sheet still loading) is not
   *  counted against it. */
  const readsNothing = (prefix: 'product_id' | 'lot_id'): boolean => {
    const cell = draft[`${prefix}_cell` as keyof VendorFormat] as string | null
    if (!cell) return false
    const sheet = splitSheetRef(cell)[0]
    const loaded = sheet ? sheets[sheet] !== undefined : !!grid
    return loaded && !resolve(prefix)
  }
  const ok = (prefix: 'product_id' | 'lot_id') => !!describe(prefix) && !readsNothing(prefix)

  const bothSet = ok('product_id') && ok('lot_id')
  return (
    <SectionRequired title={t('wizard.metaTitle')} met={bothSet} guide="meta"
                     explain={t('wizard.metaExplain')}>
      {(['product', 'lot'] as const).map((role) => {
        const prefix = role === 'product' ? 'product_id' : 'lot_id'
        const desc = describe(prefix)
        return (
          <div key={role} data-guide={`meta-${role}`} className={`border px-2.5 py-2 flex flex-col gap-1 ${
            ok(prefix) ? 'border-border-light' : 'border-error/50 bg-error/5'}`}>
            <div className="flex items-center gap-2">
              <span className={`w-2.5 h-2.5 shrink-0 ${
                role === 'product' ? TONE.fuchsia.chip : TONE.lime.chip}`} />
              <span className="text-[13px] text-text-secondary flex-1">
                {t(role === 'product' ? 'wizard.cellIsProduct' : 'wizard.cellIsLot')}
              </span>
              <span className={`font-mono text-[12px] truncate max-w-[150px] ${
                desc ? 'text-text-primary' : 'text-error'}`}>
                {desc || t('wizard.unset')}
              </span>
            </div>
            {!desc && (
              <p className="text-[11.5px] text-text-muted pl-[18px]">{t('wizard.metaClickHint')}</p>
            )}
            {!!(draft[`${prefix}_cell` as keyof VendorFormat]) && (
              <div className="flex items-center gap-2 pl-[18px]">
                <span className="text-[11px] text-text-muted shrink-0">
                  {t('wizard.willRead')}
                </span>
                {resolve(prefix)
                  ? <span className="font-mono text-[12.5px] text-text-primary truncate">
                      {resolve(prefix)}
                    </span>
                  : <span className="text-[11.5px] text-error">
                      {t('wizard.willReadNothing')}
                    </span>}
              </div>
            )}
            <div className="flex gap-1.5">
              <button onClick={() => onAskFilename(role)}
                      className="text-[11.5px] px-2 py-1 border border-border-light
                                 text-text-tertiary hover:border-accent hover:text-accent">
                {t('wizard.useFileName')}
              </button>
              {/* 广闳: the product is in neither the file nor its name; 無錫 picks
                  it from the shipping list when uploading. */}
              {/* An ERP site (強茂) picks the 型號 from its 用料表 at upload: a
                  choice of its own, so a slip onto 「改從檔名取」 has a way back
                  (2026-12-10). It replaces 「上傳時選擇」, which there means the same. */}
              {role === 'product' && productFromErp && (
                <button onClick={() => onChange({
                  product_id_cell: null, product_id_col: null, product_id_label: null,
                  product_id_filename_pattern: null, product_id_pattern: null,
                  product_at_upload: false,
                })} title={t('wizard.fromErpHint')} data-testid="product-from-erp"
                        className={`text-[11.5px] px-2 py-1 border ${desc === t('wizard.fromErp')
                          ? 'border-accent bg-accent/10 text-accent'
                          : 'border-border-light text-text-tertiary hover:border-accent hover:text-accent'}`}>
                  {t('wizard.fromErp')}
                </button>
              )}
              {role === 'product' && productFromErp === false && !draft.product_at_upload && (
                <button onClick={() => onChange({
                  product_id_cell: null, product_id_col: null, product_id_label: null,
                  product_id_filename_pattern: null, product_id_pattern: null,
                  product_at_upload: true,
                })} title={t('wizard.atUploadHint')}
                        className="text-[11.5px] px-2 py-1 border border-border-light
                                   text-text-tertiary hover:border-accent hover:text-accent">
                  {t('wizard.useAtUpload')}
                </button>
              )}
              {desc && !(role === 'product' && (desc === t('wizard.fromErp') || desc === t('wizard.sumChecking'))) && (
                <button onClick={() => onChange({
                  [`${prefix}_cell`]: null, [`${prefix}_col`]: null,
                  [`${prefix}_label`]: null, [`${prefix}_filename_pattern`]: null,
                  ...(role === 'product' ? { product_at_upload: false } : {}),
                } as Draft)}
                        className="text-[11.5px] px-2 py-1 border border-border-light
                                   text-text-tertiary hover:border-error hover:text-error">
                  {t('wizard.clearField')}
                </button>
              )}
            </div>
            {filenameOptions?.role === role && (
              <div className="flex flex-col gap-1.5 mt-1">
                {filenameOptions.options.length === 0
                  ? <p className="text-[12px] text-text-muted">{t('wizard.noOptions')}</p>
                  : filenameOptions.options.map((o) => (
                    <OptionRow key={o.key} option={o} onPick={() => onPickFilename(o)} />
                  ))}
              </div>
            )}
          </div>
        )
      })}
    </SectionRequired>
  )
}

/** The files this template has been saved with, to reopen one without
 *  uploading it again. Every save records the file it used, so one file
 *  re-saved five times was listed five times (绿星's CGMES2-01.csv) and the
 *  list ran off the dialog. Shown once per file, newest first, three at a
 *  time. Samples arrive newest first. */
const SAMPLES_SHOWN = 3

function SampleList({ samples, current, onOpen, t }: {
  samples: SavedSample[]
  current: string
  onOpen: (s: SavedSample) => void
  t: (k: string, o?: Record<string, unknown>) => string
}) {
  const [all, setAll] = useState(false)
  if (samples.length === 0) {
    return <p className="text-[12px] text-text-muted pt-1">{t('wizard.noSamplesYet')}</p>
  }
  const seen = new Set<string>()
  const unique = samples.filter((s) => {
    const key = s.fileToken || s.fileName
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
  const shown = all ? unique : unique.slice(0, SAMPLES_SHOWN)
  return (
    <div className="flex flex-col gap-1.5 pt-1">
      {shown.map((s) => (
        <button key={s.id} onClick={() => onOpen(s)} disabled={s.fileToken === current}
                className={`flex items-center gap-2 text-left px-2.5 py-2 border
                            transition-colors ${
                  s.fileToken === current
                    ? 'border-accent/50 bg-accent/5 cursor-default'
                    : 'border-border-light hover:border-accent'}`}>
          <FileClock size={13} className="shrink-0 text-text-muted" />
          <span className="text-[12.5px] flex-1 truncate">{s.fileName}</span>
          <span className="text-[11px] text-text-muted shrink-0">
            {s.fileToken === current ? t('wizard.currentSample') : s.uploadedAt}
          </span>
        </button>
      ))}
      {unique.length > SAMPLES_SHOWN && (
        <button onClick={() => setAll(!all)}
                className="self-start text-[11.5px] text-text-muted hover:text-accent cursor-pointer">
          {all ? t('wizard.samplesFewer') : t('wizard.samplesAll', { n: unique.length })}
        </button>
      )}
    </div>
  )
}

/** The escape hatch: raw fields, including the regexes nobody should have to
 *  type. Kept out of the way because clicking is the intended path. */
function AdvancedFields({ draft, onChange, t }: {
  draft: Draft; onChange: (patch: Draft) => void
  t: (k: string, o?: Record<string, unknown>) => string
}) {
  // Each field carries a worked example, because "regex" is not something the
  // people configuring this should be expected to compose from nothing.
  const text: [keyof VendorFormat, string, string][] = [
    ['wafer_id_cell', t('wizard.cellAddress'), 'B4'],
    ['wafer_id_label', t('wizard.labelText'), 'Wafer number'],
    ['wafer_id_pattern', t('wizard.pattern'), String.raw`-(\d+)$`],
    ['product_id_cell', t('wizard.roleProductCell'), '5,2'],
    ['product_id_label', t('wizard.productLabel'), 'Device Name'],
    ['product_id_pattern', t('wizard.productPattern'), '^([^.]+)'],
    ['product_id_filename_pattern', t('wizard.productFilenamePattern'), '型号([A-Za-z0-9]+)'],
    ['lot_id_cell', t('wizard.roleLotCell'), '4,2'],
    ['lot_id_label', t('wizard.lotLabel'), 'Lot number'],
    ['lot_id_pattern', t('wizard.lotPattern'), String.raw`^(.+)-\d+$`],
    ['lot_id_filename_pattern', t('wizard.lotFilenamePattern'), String.raw`批号([A-Za-z0-9.\-]+)`],
  ]
  return (
    <div className="flex flex-col gap-2 pt-1">
      <label className="flex flex-col gap-1">
        <span className="text-[12px] text-text-tertiary">{t('wizard.waferSource')}</span>
        <select value={(draft.wafer_id_source as string) ?? ''}
                onChange={(e) => onChange({
                  wafer_id_source: (e.target.value || undefined) as VendorFormat['wafer_id_source'],
                })}
                className="border border-border-light px-2 py-1 text-[12px] bg-bg-page">
          <option value="">{t('wizard.unset')}</option>
          {['column', 'cell', 'label', 'filename', 'single', 'sheet'].map((s) => (
            <option key={s} value={s}>{t(`wizard.src_${s}`)}</option>
          ))}
        </select>
      </label>
      {text.map(([key, label, example]) => (
        <label key={key} className="flex flex-col gap-1">
          <span className="text-[12px] text-text-tertiary">{label}</span>
          <input value={(draft[key] as string) ?? ''} placeholder={example}
                 onChange={(e) => onChange({ [key]: e.target.value || null } as Draft)}
                 className="border border-border-light px-2 py-1.5 text-[12.5px] font-mono
                            bg-bg-page focus:border-accent outline-none" />
          <span className="text-[11px] text-text-muted">
            {t('wizard.example')}: <code className="font-mono">{example}</code>
          </span>
        </label>
      ))}
    </div>
  )
}

/** Internal field key -> the label used everywhere else in the UI. The history
 *  is the one place these keys would otherwise leak to the reader. */
const HISTORY_FIELD_LABEL: Record<string, string> = {
  ...FIELD_LABEL,
  format_name: 'wizard.templateName',
  merge_sheets: 'wizard.mergeSheets',
  product_at_upload: 'wizard.useAtUpload',
  wafer_id_source: 'wizard.roleWafer',
  wafer_id_col: 'wizard.waferColumn',
  wafer_id_cell: 'wizard.cellAddress',
  wafer_id_label: 'wizard.labelText',
  wafer_id_pattern: 'wizard.pattern',
  product_id_cell: 'wizard.roleProductCell',
  product_id_col: 'wizard.productColumn',
  product_id_label: 'wizard.productLabel',
  product_id_pattern: 'wizard.productPattern',
  product_id_filename_pattern: 'wizard.productFilenamePattern',
  lot_id_cell: 'wizard.roleLotCell',
  lot_id_col: 'wizard.lotColumn',
  lot_id_label: 'wizard.lotLabel',
  lot_id_pattern: 'wizard.lotPattern',
  lot_id_filename_pattern: 'wizard.lotFilenamePattern',
  sheet_selector: 'wizard.sheetSelector',
  text_delimiter: 'wizard.textDelimiter',
  fixed_die_count: 'wizard.fixedDieCount',
  domain: 'wizard.site',
}

function HistoryModal({ revisions, current, hasFormat, t,
                       onOpenSample, onClose }: {
  revisions: Revision[]
  current: string
  hasFormat: boolean
  t: (k: string, o?: Record<string, unknown>) => string
  onOpenSample: (token: string) => void
  onClose: () => void
}) {
  const [downloadError, setDownloadError] = useState<string | null>(null)
  const label = (field: string) =>
    HISTORY_FIELD_LABEL[field] ? t(HISTORY_FIELD_LABEL[field]) : field

  return (
    <div className="fixed inset-0 z-[60] bg-black/50 flex items-center justify-center p-4"
         onClick={onClose}>
      <div className="bg-bg-card border border-border-light shadow-2xl flex flex-col
                      max-h-[86vh] w-full max-w-[900px]"
           onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-3 px-5 py-3.5 border-b border-border-light">
          <History size={16} className="text-accent" />
          <span className="font-heading text-[14px] font-bold uppercase tracking-[1px]">
            {t('wizard.history')}
          </span>
          <button onClick={onClose} className="ml-auto p-1 text-text-muted hover:text-error">
            <X size={18} />
          </button>
        </div>

        <div className="overflow-auto p-5 flex flex-col gap-4">
          {downloadError && (
            <Banner tone="error">
              {t('wizard.downloadFailed')}: {downloadError}
            </Banner>
          )}
          {!hasFormat && (
            <p className="text-[13px] text-text-muted">{t('wizard.historyAfterSave')}</p>
          )}
          {hasFormat && revisions.length === 0 && (
            <p className="text-[13px] text-text-muted">{t('wizard.noHistory')}</p>
          )}

          {revisions.map((r) => (
            <div key={r.id} className="border border-border-light">
              <div className="flex items-center gap-2.5 px-3 py-2.5 bg-bg-page
                              border-b border-border-light flex-wrap">
                <span className="font-heading text-[13px] font-bold text-accent">
                  v{r.version}
                </span>
                <span className={`px-1.5 py-0.5 text-[11px] text-white ${
                  r.action === 'create' ? 'bg-emerald-600' : 'bg-sky-600'}`}>
                  {t(`wizard.action_${r.action}`)}
                </span>
                <span className="text-[13px] text-text-primary">{r.changedBy ?? '—'}</span>
                {r.sampleToken && (
                  <span className="flex items-center border border-border-light max-w-[380px]">
                    <button onClick={() => onOpenSample(r.sampleToken as string)}
                            title={t('wizard.openThisSample')}
                            className="flex items-center gap-1.5 text-[12px] px-2 py-0.5
                                       text-text-tertiary hover:text-accent min-w-0">
                      <FileClock size={12} className="shrink-0" />
                      <span className="truncate">{r.sampleName}</span>
                      {r.sampleToken === current && (
                        <span className="text-[10px] text-accent shrink-0">
                          · {t('wizard.currentSample')}
                        </span>
                      )}
                    </button>
                    <button
                      onClick={async () => {
                        const res = await downloadSample(
                          r.sampleToken as string, r.sampleName ?? 'sample')
                        if (!res.ok) setDownloadError(res.error)
                      }}
                      title={t('wizard.downloadSample')}
                      className="px-1.5 py-1 border-l border-border-light text-text-muted
                                 hover:text-accent shrink-0">
                      <DownloadIcon size={12} />
                    </button>
                  </span>
                )}
                <span className="text-[12.5px] text-text-muted ml-auto">{r.changedAt}</span>
              </div>

              {r.note && (
                <p className="px-3 pt-2 text-[12.5px] text-text-secondary">{r.note}</p>
              )}

              {r.changes.length === 0 ? (
                <p className="px-3 py-2 text-[12.5px] text-text-muted">
                  {t('wizard.noFieldChange')}
                </p>
              ) : (
                <div className="overflow-x-auto p-3">
                  <table className="w-full border-collapse text-[13px]">
                    <thead>
                      <tr className="text-text-muted text-[12px]">
                        <th className="border border-border-light px-2.5 py-1.5 text-left
                                       bg-bg-page font-semibold">
                          {t('wizard.diffField')}
                        </th>
                        <th className="border border-border-light px-2.5 py-1.5 text-left
                                       bg-bg-page font-semibold w-[35%]">
                          {t('wizard.diffFrom')}
                        </th>
                        <th className="border border-border-light px-2.5 py-1.5 text-left
                                       bg-bg-page font-semibold w-[35%]">
                          {t('wizard.diffTo')}
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {r.changes.map((c) => (
                        <tr key={c.field}>
                          <td className="border border-border-light px-2.5 py-1.5
                                         text-text-secondary">
                            {label(c.field)}
                          </td>
                          <td className="border border-border-light px-2.5 py-1.5 font-mono
                                         text-error break-all">
                            {c.from === null || c.from === undefined
                              ? <span className="text-text-muted">—</span>
                              : String(c.from)}
                          </td>
                          <td className="border border-border-light px-2.5 py-1.5 font-mono
                                         text-emerald-700 break-all">
                            {c.to === null || c.to === undefined
                              ? <span className="text-text-muted">—</span>
                              : String(c.to)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          ))}

        </div>
      </div>
    </div>
  )
}

function Banner({ tone, children }: { tone: 'warn' | 'error'; children: React.ReactNode }) {
  const cls = tone === 'error'
    ? 'border-error/40 bg-error/10 text-error'
    : 'border-amber-500/40 bg-amber-500/10 text-amber-700'
  return (
    <div className={`border px-3 py-2 text-[11px] leading-relaxed flex gap-2 ${cls}`}>
      <AlertTriangle size={13} className="shrink-0 mt-0.5" />
      <span>{children}</span>
    </div>
  )
}

function DryRunPanel({ dry, t }: {
  dry: DryRunResponse
  t: (k: string, o?: Record<string, unknown>) => string
}) {
  if (!dry.ok) return <Banner tone="error">{dry.error}</Banner>
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-x-5 gap-y-1 text-[12px]">
        <Stat label={t('wizard.statWafers')} value={dry.waferCount} />
        <Stat label={t('wizard.statRows')} value={dry.dataRows} />
        <Stat label={t('wizard.statParams')} value={dry.paramNames.length} />
        <Stat label={t('wizard.statProduct')} value={dry.productId ?? '—'} />
        <Stat label={t('wizard.statLot')} value={dry.lotId ?? '—'} />
      </div>
      {dry.waferIds.length > 0 && (
        <div className="text-[11px] text-text-muted">
          {t('wizard.waferIds')}: <span className="font-mono">{dry.waferIds.slice(0, 12).join(', ')}</span>
        </div>
      )}
      {dry.issues.map((issue, i) => <Banner key={i} tone="warn">{issue}</Banner>)}
      {dry.sampleRows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="text-[11px] font-mono border-collapse">
            <thead>
              <tr className="text-text-muted">
                {Object.keys(dry.sampleRows[0]).map((k) => (
                  <th key={k} className="border border-border-light px-2 py-1 text-left">{k}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {dry.sampleRows.map((row, i) => (
                <tr key={i}>
                  {Object.values(row).map((v, j) => (
                    <td key={j} className="border border-border-light px-2 py-1">{String(v ?? '')}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className="text-text-muted">{label}</span>
      <b className="text-text-primary">{value}</b>
    </span>
  )
}

/** How this tester says a die passed, when it does not say "bin 1".
 *
 *  捷芯微's bins are tester codes — 2049, 2305, 258 — and counting bin 1 gives
 *  the file a yield of 0% against its own header's 92.34%. The pass is the P/F
 *  prefix on the serial column. Buried in the advanced fields this was a
 *  setting nobody would find; it belongs beside the wafer source, since between
 *  them they decide every yield the file will ever produce.
 *
 *  Always on screen, including when bin 1 applies and there is nothing to
 *  change. Rendering it only once a rule had been detected meant that on a file
 *  where bin 1 exists but means something else there was no way in at all —
 *  and worse, that someone who went looking for the setting found an empty
 *  space, with no way to tell whether it was missing or simply not needed.
 *
 *  Same shape as the wafer source above it: the choices as buttons, one line
 *  saying what the chosen one does, then only the fields that choice needs.
 */
const PASS_MODES = ['bin1', 'prefix', 'equals'] as const

function PassRuleEditor({ draft, onChange, t }: {
  draft: Draft
  onChange: (patch: Draft) => void
  t: (k: string, o?: Record<string, unknown>) => string
}) {
  const mode = ((draft.pass_rule as string) || 'bin1') as typeof PASS_MODES[number]
  // Rules the detection sets on its own (大中 "last test filled", 茂矽 "inside
  // the file's limits"): shown, not offered - nobody picks these by hand.
  const auto = ['filled', 'limits'].includes(mode as string)
  return (
    <Section title={t('wizard.passTitle')}>
      <div className="flex flex-wrap gap-1.5">
        {auto && (
          <span className="border border-accent bg-accent/10 px-2.5 py-1.5 text-[12px] text-accent">
            {t(`wizard.pass_${mode}`)}
          </span>
        )}
        {PASS_MODES.map((m) => (
          <button key={m}
                  onClick={() => onChange({
                    pass_rule: m === 'bin1' ? null : m,
                    // Back to bin 1 means the column and value no longer apply;
                    // left behind they would be stored as a rule not in force.
                    ...(m === 'bin1' ? { pass_col: null, pass_value: null } : {}),
                  } as Draft)}
                  className={`px-2.5 py-1.5 text-[12px] border transition-colors ${
                    mode === m ? 'border-accent bg-accent/10 text-accent'
                      : 'border-border-light text-text-secondary hover:border-accent'}`}>
            {t(`wizard.pass_${m}`)}
          </button>
        ))}
      </div>
      <p className="text-[12px] text-text-secondary bg-bg-page border border-border-light
                    px-2.5 py-1.5 leading-relaxed">
        {t(`wizard.passHint_${mode}`)}
      </p>
      {mode !== 'bin1' && !auto && (
        <TextField label={t('wizard.passCol')} placeholder="—"
                   value={draft.pass_col ? colName(Number(draft.pass_col)) : ''}
                   onChange={(v) => onChange({ pass_col: colIndex(v) } as Draft)} />
      )}
      {mode !== 'bin1' && !auto && (
        <TextField label={t('wizard.passValue')} placeholder="P"
                   value={(draft.pass_value as string) ?? ''}
                   onChange={(v) => onChange({ pass_value: v || null } as Draft)} />
      )}
    </Section>
  )
}


/* ── ask the on-premise model ──
   Nobody writes a regex, and help text is not read: the user asks in their own
   words. The answer is complete or it is a plain "no" (2026-12-10): half an
   answer left people more lost than none. A suggestion arrives already read
   against the sample and is offered only when the value asked about comes out
   right; the steps shown are written here from those settings - not by the
   model - so they always match what 「套用」 does, and 「帶我操作」 walks the
   same steps on the screen itself. */
type AskTopic = 'lot' | 'product' | 'wafer' | 'other'
type GuideStep = { target: string; text: string }

function excelRef(v: unknown): string {
  const [sheet] = splitSheetRef(v)
  const rc = parseCellRef(v)
  return rc ? `${sheet ? `${sheet}!` : ''}${colName(rc[1])}${rc[0]}` : String(v ?? '')
}

/** The sheet cell a reference points at, when it is on the sheet shown. */
function sheetCell(v: unknown): string | null {
  const rc = parseCellRef(v)
  if (!rc || splitSheetRef(v)[0]) return null
  // The first cell of every row is its row number.
  return `[data-guide="sheet"] [data-row="${rc[0]}"] > td:nth-of-type(${rc[1] + 1})`
}

/** One step per setting, in the order a person would do them by hand. */
function stepsFromPatch(patch: Draft, reads: AskReading | null, t: (k: string, o?: Record<string, unknown>) => string): GuideStep[] {
  const steps: GuideStep[] = []
  const p = patch as Record<string, unknown>
  const role = (prefix: string) => t(prefix === 'lot_id' ? 'wizard.guideLot' : 'wizard.guideProduct')
  const value = (prefix: string) => (prefix === 'lot_id' ? reads?.lot : reads?.product) ?? '-'
  for (const r of [...ROW_ROLES, ...COL_ROLES]) {
    if (p[r.key] == null) continue
    const isCol = COL_ROLES.some((c) => c.key === r.key)
    steps.push({ target: `[data-guide="${r.key}"]`,
                 text: t(isCol ? 'wizard.guideCol' : 'wizard.guideRow', {
                   label: t(r.labelKey), v: isCol ? colName(Number(p[r.key])) : p[r.key] }) })
  }
  if (p.wafer_id_source) {
    steps.push({ target: `[data-guide="wafer-mode-${p.wafer_id_source}"]`,
                 text: t('wizard.guideWaferMode', { mode: t(`wizard.src_${p.wafer_id_source}`) }) })
  }
  if (p.wafer_id_col) {
    steps.push({ target: '[data-guide="wafer_id_col"]', text: t('wizard.guideWaferCol', { col: colName(Number(p.wafer_id_col)) }) })
  }
  if (p.wafer_id_cell) {
    const cell = sheetCell(p.wafer_id_cell)
    if (cell) steps.push({ target: cell, text: t('wizard.guideThisCell', { ref: excelRef(p.wafer_id_cell), role: t('wizard.guideWafer') }) })
    steps.push({ target: '[data-guide="wafer_id_cell"]', text: t('wizard.guideWaferCell', { ref: excelRef(p.wafer_id_cell) }) })
  }
  if (p.wafer_id_label) {
    steps.push({ target: '[data-guide="wafer_id_label"]', text: t('wizard.guideLabel', { v: p.wafer_id_label }) })
  }
  if (p.wafer_id_pattern) {
    steps.push({ target: '[data-guide="wafer_id_pattern"]', text: t('wizard.guidePattern') })
  }
  if (p.wafer_id_source || p.wafer_id_col || p.wafer_id_cell || p.wafer_id_label || p.wafer_id_pattern) {
    steps.push({ target: '[data-guide="wafer-reads"]',
                 text: t('wizard.guideWaferReads', { v: (reads?.waferIds ?? []).slice(0, 3).join('、') || '-' }) })
  }
  for (const prefix of ['lot_id', 'product_id'] as const) {
    const box = `[data-guide="meta-${prefix === 'lot_id' ? 'lot' : 'product'}"]`
    if (prefix === 'product_id' && p.product_at_upload) {
      steps.push({ target: box, text: t('wizard.guideAtUpload') })
      continue
    }
    const cellV = p[`${prefix}_cell`]
    if (cellV) {
      const cell = sheetCell(cellV)
      if (cell) steps.push({ target: cell, text: t('wizard.guideThisCell', { ref: excelRef(cellV), role: role(prefix) }) })
      steps.push({ target: box, text: t('wizard.guideMetaCell', { role: role(prefix), ref: excelRef(cellV), v: value(prefix) }) })
    } else if (p[`${prefix}_label`]) {
      steps.push({ target: box, text: t('wizard.guideMetaLabel', { role: role(prefix), label: p[`${prefix}_label`], v: value(prefix) }) })
    } else if (p[`${prefix}_filename_pattern`]) {
      steps.push({ target: box, text: t('wizard.guideMetaName', { role: role(prefix), v: value(prefix) }) })
    } else if (p[`${prefix}_col`]) {
      steps.push({ target: box, text: t('wizard.guideMetaCol', { role: role(prefix), col: colName(Number(p[`${prefix}_col`])), v: value(prefix) }) })
    } else if (p[`${prefix}_pattern`]) {
      steps.push({ target: box, text: t('wizard.guideMetaPattern', { role: role(prefix), v: value(prefix) }) })
    }
  }
  steps.push({ target: '[data-guide="save"]', text: t('wizard.guideSave') })
  return steps
}

/** The current settings of one value, to describe what the detection set. */
function settingsOf(draft: Draft, topic: AskTopic): Draft | null {
  const prefix = topic === 'lot' ? 'lot_id_' : topic === 'product' ? 'product_' : topic === 'wafer' ? 'wafer_id_' : null
  if (!prefix) return null
  const out = Object.fromEntries(Object.entries(draft as Record<string, unknown>)
    .filter(([k, v]) => k.startsWith(prefix) && v != null && v !== '' && v !== false))
  return Object.keys(out).length ? out as Draft : null
}

/** When nothing verified could be offered: the whole manual route for the
 *  value asked about, never a fragment of one. */
function manualSteps(topic: AskTopic, t: (k: string, o?: Record<string, unknown>) => string): GuideStep[] {
  const n = topic === 'wafer' ? 2 : topic === 'other' ? 1 : 3
  const targets: Record<AskTopic, string[]> = {
    lot: ['[data-guide="sheet"]', '[data-guide="meta-lot"]', '[data-guide="meta-lot"]'],
    product: ['[data-guide="sheet"]', '[data-guide="meta-product"]', '[data-guide="meta-product"]'],
    wafer: ['[data-guide="wafer"]', '[data-guide="wafer-reads"]'],
    other: ['[data-guide="sheet"]'],
  }
  return Array.from({ length: n }, (_, i) => ({ target: targets[topic][i], text: t(`wizard.manual_${topic}_${i + 1}`) }))
}

/** The model is told to use the screen's names; any field name it still
 *  writes is replaced by the label the screen shows for it. */
function scrubFieldNames(text: string, t: (k: string) => string): string {
  return Object.entries(HISTORY_FIELD_LABEL)
    .sort((a, b) => b[0].length - a[0].length)
    .reduce((s, [key, label]) => s.split(key).join(`「${t(label)}」`), text)
}

function runGuide(steps: GuideStep[], t: (k: string, o?: Record<string, unknown>) => string,
                  onDone?: () => void) {
  const shown = steps.filter((s) => document.querySelector(s.target))
  if (!shown.length) { onDone?.(); return }
  // The targets sit inside the wizard's own scrolling panels, not the page:
  // driver measured them before the panel had scrolled, and the highlight
  // landed on whatever was there before (數據起始行 instead of 批號). Each
  // target is brought to the middle of its panel at once, and the highlight
  // re-measured once any scrolling has settled.
  let settle = 0
  const tour = driver({
    onHighlightStarted: (el) => {
      (el as HTMLElement | undefined)?.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' as ScrollBehavior })
    },
    onHighlighted: () => {
      window.clearTimeout(settle)
      settle = window.setTimeout(() => tour.refresh(), 350)
    },
    onDestroyed: () => { window.clearTimeout(settle); onDone?.() },
    showProgress: true,
    progressText: t('wizard.guideProgress'),
    nextBtnText: t('wizard.guideNext'),
    prevBtnText: t('wizard.guidePrev'),
    doneBtnText: t('wizard.guideDone'),
    popoverClass: 'iqc-guide',
    steps: shown.map((s) => ({ element: s.target, popover: { description: s.text } })),
  })
  tour.drive()
}

function AskAiBox({ fileToken, draft, vendorCode, focus, gaps, onApply, onGuide, t }: {
  fileToken: string
  draft: Draft
  vendorCode: string
  focus: string | null
  gaps: TemplateGap[]
  onApply: (patch: Draft) => void
  /** Walk `steps` on screen, applying `patch` first when there is one. */
  onGuide: (steps: GuideStep[], patch: Draft | null) => void
  t: (k: string, o?: Record<string, unknown>) => string
}) {
  const { i18n } = useTranslation()
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState(false)
  const [reply, setReply] = useState<AskReply | null>(null)
  const [error, setError] = useState('')

  const presets: { q: string; topic: AskTopic | undefined }[] = [
    ...gaps.slice(0, 2).map((g) => ({ q: t('wizard.askAbout', { label: g.label }), topic: undefined })),
    { q: t('wizard.askLot'), topic: 'lot' as const },
    { q: t('wizard.askProduct'), topic: 'product' as const },
    { q: t('wizard.askWafer'), topic: 'wafer' as const },
    { q: t('wizard.askRegex'), topic: undefined },
  ].filter((x, i, a) => a.findIndex((y) => y.q === x.q) === i).slice(0, 4)

  // Enter that confirms a Chinese IME word is not a send (isComposing below);
  // and while a question is out, another would wipe its answer as it arrives.
  async function ask(q: string, topic?: AskTopic) {
    if (!q.trim() || busy) return
    setQuestion(q)
    setBusy(true); setError(''); setReply(null)
    try {
      setReply(await askTemplateAi({ file_token: fileToken, template: draft, question: q, focus,
                                     vendor_code: vendorCode, topic, lang: i18n.language }))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const topic = (reply?.topic ?? 'other') as AskTopic
  const patch = reply?.patch as Draft | null
  // Settled already: the steps describe what the detection set, so the answer
  // and the form say the same thing.
  const current = reply && reply.complete && !patch ? settingsOf(draft, topic) : null
  const steps = !reply || reply.offTopic ? []
    : reply.complete && patch ? stepsFromPatch(patch, reply.reads, t)
      : current ? stepsFromPatch(current, reply.now, t)
        : reply.complete ? [] : manualSteps(topic, t)
  const nowValue = topic === 'lot' ? reply?.now?.lot
    : topic === 'product' ? (reply?.now?.product || (draft.product_at_upload ? t('wizard.atUpload') : null))
      : topic === 'wafer' ? (reply?.now?.waferIds ?? []).slice(0, 3).join('、') : null
  const guide = () => onGuide(steps, patch && reply?.complete ? patch : null)

  return (
    <div data-testid="ask-ai">
      {(
        <div className="flex flex-col gap-2 px-3 py-2.5">
          <div className="flex flex-wrap gap-1">
            {presets.map((p) => (
              <button key={p.q} onClick={() => void ask(p.q, p.topic)} disabled={busy}
                      className="border border-border-light bg-bg-card px-2 py-0.5 text-[11px] text-text-secondary hover:border-accent/50 hover:text-accent disabled:opacity-50">
                {p.q}
              </button>
            ))}
          </div>
          <div className="flex gap-1.5">
            <input value={question} onChange={(e) => setQuestion(e.target.value)}
                   onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) void ask(question) }}
                   placeholder={t('wizard.askPlaceholder')}
                   className="min-w-0 flex-1 border border-border-light bg-bg-card px-2 py-1 text-[12px] outline-none focus:border-accent" />
            <button onClick={() => void ask(question)} disabled={busy || !question.trim()}
                    className="flex items-center gap-1 bg-accent px-3 py-1 text-[12px] text-white disabled:opacity-50">
              {busy ? <Loader2 size={12} className="animate-spin" /> : null}{t('wizard.askSend')}
            </button>
          </div>
          {error && <p className="text-[11.5px] text-error">{error}</p>}
          {reply && (
            <div className="flex flex-col gap-2 bg-bg-card px-2.5 py-2 text-[12px] leading-relaxed" data-testid="ask-reply">
              {reply.complete && patch && (
                <div className="flex items-center gap-1.5 font-semibold text-emerald-700">
                  <Check size={13} /> {t('wizard.askVerified')}
                </div>
              )}
              {reply.complete && !patch && (
                <div className="flex items-start gap-1.5 font-semibold text-emerald-700">
                  <Check size={13} className="mt-0.5 shrink-0" />
                  <span>{t('wizard.askAlreadyOk', { v: nowValue || '-' })}</span>
                </div>
              )}
              {reply.offTopic && (
                <p className="text-text-secondary" data-testid="ask-offtopic">{reply.answer}</p>
              )}
              {!reply.complete && !reply.offTopic && (
                <div className="flex items-start gap-1.5 font-semibold text-amber-700">
                  <AlertTriangle size={13} className="mt-0.5 shrink-0" />
                  <span>{reply.answer || t('wizard.askNotSure')}</span>
                </div>
              )}
              {reply.complete && reply.answer && (
                <p className="text-text-secondary">{scrubFieldNames(reply.answer, t)}</p>
              )}
              {steps.length > 0 && (
                <ol className="flex list-decimal flex-col gap-1 pl-5 text-text-primary" data-testid="ask-steps">
                  {steps.map((s, i) => <li key={i}>{s.text}</li>)}
                </ol>
              )}
              {steps.length > 0 && (
                <div className="flex justify-end gap-1.5">
                  <button onClick={guide} data-testid="ask-guide"
                          className="flex items-center gap-1 border border-accent px-3 py-1 text-[12px] text-accent hover:bg-accent/10">
                    <Play size={12} /> {t(patch && reply.complete ? 'wizard.askGuideApply' : 'wizard.askGuide')}
                  </button>
                  {patch && reply.complete && (
                    <button onClick={() => { onApply(patch); setReply(null) }}
                            className="bg-accent px-3 py-1 text-[12px] text-white hover:opacity-90">
                      {t('wizard.askApply')}
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}


/* ── the template helper's corner ──
   A round avatar at the bottom right of the wizard; its panel opens above it.
   Only in the template wizard for now - whether the rest of the system wants
   one is to be seen (2026-12-10). A dot when the template still lacks
   something, which is when it is most worth asking. */
function AskAiDock({ open, onToggle, alert, children, t }: {
  open: boolean
  onToggle: () => void
  alert: boolean
  children: React.ReactNode
  t: (k: string, o?: Record<string, unknown>) => string
}) {
  // Rendered on <body>: fixed to the window, above the wizard and its dialogs.
  return createPortal(
    <div className="pointer-events-none fixed bottom-[104px] right-6 z-[80] flex flex-col items-end gap-2">
      <div data-testid="ask-ai-panel"
           className={`pointer-events-auto flex max-h-[58vh] w-[400px] max-w-[calc(100vw-64px)] flex-col border border-bg-sidebar bg-white shadow-2xl ${open ? '' : 'hidden'}`}>
        {/* Its own colours, so it reads as a helper over the wizard rather
            than one more part of the form. */}
        <div className="flex items-center gap-2 bg-bg-sidebar px-3 py-2">
          <span className="flex h-7 w-7 items-center justify-center rounded-full bg-accent text-white"><Bot size={15} /></span>
          <span className="text-[13px] font-semibold text-text-on-dark">{t('wizard.askDockTitle')}</span>
          <span className="ml-1 text-[11px] text-text-on-dark/60">{t('wizard.askLocal')}</span>
          <button onClick={onToggle} title={t('wizard.exClose')} className="ml-auto p-1 text-text-on-dark/70 hover:text-text-on-dark">
            <X size={16} />
          </button>
        </div>
        <div className="min-h-0 overflow-auto">{children}</div>
      </div>
      <button onClick={onToggle} data-testid="ask-ai-dock" title={t('wizard.askDockTitle')}
              className="pointer-events-auto relative flex items-center gap-2 rounded-full bg-bg-sidebar py-1.5 pl-1.5 pr-4 text-text-on-dark shadow-lg hover:opacity-90">
        {/* Dark like its panel's header: the orange was the save button's. */}
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-accent text-white"><Bot size={18} /></span>
        <span className="text-[12.5px] font-semibold">{t('wizard.askDock')}</span>
        {alert && !open && <span className="absolute -right-0.5 -top-0.5 h-3 w-3 rounded-full border-2 border-bg-card bg-error" />}
      </button>
    </div>,
    document.body,
  )
}


/* ── what the system decided ──
   One card at the top of the panel: missing items in red first, then one line
   per decision the system made by itself (a wafer from the file name, sheets
   merged, a 型號 left for upload). The long notices are cut to their first
   clause - the rest was the part nobody read. */
function shortNotice(text: string): string {
  const first = text.split('。')[0]
  return first.split(/，(?:否則|若|如果)/)[0]
}

function DecisionSummary({ gaps, filled, warnings, stats, t }: {
  gaps: TemplateGap[] | null
  filled: string[]
  warnings: string[]
  /** How the detection went - one quiet line in this card, not a box of its
   *  own above it (2026-12-10). */
  stats: DetectResponse['stats'] | null
  t: (k: string, o?: Record<string, unknown>) => string
}) {
  const missing = gaps ?? []
  // Complete: the system's own decisions fold to one line (open on a click);
  // something missing: they are shown, as they may be why.
  const [showLines, setShowLines] = useState(false)
  const lines = [
    ...filled.map((f) => ({ ai: true, text: f })),
    ...warnings.map((w) => ({ ai: false, text: shortNotice(w) })),
  ]
  return (
    <div className={`flex flex-col gap-2 border-2 px-3 py-2.5 ${missing.length ? 'border-error/60 bg-error/5' : 'border-emerald-500/50 bg-emerald-500/5'}`}
         data-testid="decision-summary">
      <div className="flex items-center gap-2 text-[12.5px] font-semibold">
        {missing.length
          ? <><AlertTriangle size={14} className="text-error" /><span className="text-error">{t('wizard.sumMissing', { count: missing.length })}</span></>
          : gaps === null
            ? <><Loader2 size={14} className="animate-spin text-text-muted" /><span className="text-text-muted">{t('wizard.sumChecking')}</span></>
            : <><Check size={14} className="text-emerald-600" /><span className="text-emerald-700">{t('wizard.sumComplete')}</span></>}
        {/* The fold sits top right, beside the verdict it explains. */}
        {lines.length > 0 && (
          <button type="button" onClick={() => setShowLines((v) => !v)} data-testid="decided-toggle"
                  className="ml-auto flex shrink-0 items-center gap-1 text-[11px] font-semibold text-text-muted hover:text-text-secondary">
            {t('wizard.sumDecidedN', { n: lines.length })}
            <ChevronDown size={12} className={showLines || missing.length ? 'rotate-180' : ''} />
          </button>
        )}
      </div>
      {missing.map((g) => (
        <div key={g.key} className="flex gap-1.5 text-[12px] text-error">
          <span className="shrink-0 font-semibold">{g.label}</span><span>{g.hint}</span>
        </div>
      ))}
      {(lines.length > 0 || stats) && (
        <div className="flex flex-col gap-1 border-t border-border-light pt-2">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {stats && (
              <span className="ml-auto flex items-center gap-1.5 text-[11px] text-text-muted" data-testid="detect-stats">
                <Sparkles size={11} className="text-accent" />
                {t('wizard.statsRules', { n: stats.ruleFields })}
                <span>·</span>
                <Cpu size={10} />
                {t('wizard.statsAi', { n: stats.aiFields, calls: stats.aiCalls })}
                <span>·</span>
                {(stats.elapsedMs / 1000).toFixed(1)}s
              </span>
            )}
          </div>
          {(showLines || missing.length > 0) && lines.map((l, i) => (
            <div key={i} className="flex items-start gap-1.5 text-[12px] text-text-primary" data-testid={l.ai ? 'ai-filled' : undefined}>
              {l.ai ? <Sparkles size={12} className="mt-0.5 shrink-0 text-accent" /> : <Check size={12} className="mt-0.5 shrink-0 text-emerald-600" />}
              <span>{l.text}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
