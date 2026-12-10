import { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { Plus, Search, Building2, ChevronDown, ChevronRight, Trash2, Pencil, Check, X, HelpCircle, Wand2, AlertTriangle, Download, ChevronLeft, SlidersHorizontal, ListPlus, ArrowRightLeft, Power } from 'lucide-react'
import PageHeader from '@/components/layout/PageHeader'
import HelpButton, { type HelpStep } from '@/components/ui/HelpButton'
import {
  getOtherSiteTemplates,
  copyTemplateToMine,
  type OtherSiteTemplate,
  getFormatHealth,
  getVendors,
  createVendor,
  getVendorFormats,
  createVendorFormat,
  updateVendorFormat,
  copyVendorFormat,
  deleteVendorFormat,
  deleteVendor,
  setVendorEnabled,
  renameVendor,
  cannotUpload,
  type Vendor,
  type VendorFormat,
} from '@/services/vendors'
import { useAuthStore } from '@/store/authStore'
import { useConfirm } from '@/components/ui/useConfirm'
import CopyToSiteButton from '@/components/ui/CopyToSiteButton'
import OverflowMenu from '@/components/ui/OverflowMenu'
import { assignableSiteOptions, siteLabel, siteOptions, siteTone } from '@/config/sites'
import ShareSitesButton from '@/components/ui/ShareSitesButton'
import VendorSitesButton from '@/components/ui/VendorSitesButton'
import OtherTemplatePreviewModal from '@/components/settings/OtherTemplatePreview'
import MoveFormatVendorDialog from '@/components/settings/MoveFormatVendorDialog'
import Select from '@/components/ui/Select'
import SearchSelect from '@/components/ui/SearchSelect'
import FormatWizard from '@/components/settings/FormatWizard'
import TemplateImportModal from '@/components/settings/TemplateImportModal'
import { downloadSample } from '@/services/formatWizard'

const DEFAULT_FORMAT: Omit<VendorFormat, 'id'> = {
  format_name: '',
  header_row: 1,
  data_start_row: 3,
  lower_limit_row: 2,
  upper_limit_row: 1,
  electrical_start_col: 5,
  wafer_id_col: 1,
  bin_col: 2,
  x_coord_col: null,
  y_coord_col: null,
  product_id_col: null,
  lot_id_col: null,
  fixed_die_count: null,
  product_id_cell: null,
  lot_id_cell: null,
  wafer_id_source: 'column',
}

type FormatDraft = Omit<VendorFormat, 'id'>

/* ── Tooltip wrapper ── */
function FieldTip({ tip }: { tip: string }) {
  return (
    <div className="relative group inline-flex items-center">
      <HelpCircle size={13} className="text-text-muted/50 hover:text-accent cursor-help" />
      <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-1.5 opacity-0 group-hover:opacity-100 transition-opacity duration-150 pointer-events-none z-50">
        <div className="bg-bg-dark-surface text-text-on-dark px-2.5 py-1.5 text-[11px] whitespace-nowrap shadow-lg max-w-[280px]">
          {tip}
        </div>
      </div>
    </div>
  )
}

/* ── Excel-style diagram ── */
function FormatHelpDiagram({ t: tv }: { t: (k: string) => string }) {
  return (
    <div className="border border-accent/20 bg-accent/5 p-5 flex flex-col gap-4">
      <div className="font-heading text-sm font-bold uppercase tracking-[1px] text-accent">
        {tv('helpToggle')}
      </div>

      {/* Excel diagram */}
      <div className="overflow-x-auto">
        <table className="border-collapse font-mono text-sm leading-normal w-full">
          <thead>
            <tr className="text-text-muted text-xs">
              <th className="px-3 py-2 text-right border border-border-light bg-bg-page w-12" />
              <th className="px-3 py-2 border border-border-light bg-bg-page min-w-[90px]">A</th>
              <th className="px-3 py-2 border border-border-light bg-bg-page min-w-[64px]">B</th>
              <th className="px-3 py-2 border border-border-light bg-bg-page min-w-[64px]">C</th>
              <th className="px-3 py-2 border border-border-light bg-bg-page min-w-[64px]">D</th>
              <th className="px-3 py-2 border border-border-light bg-bg-page min-w-[80px]">E</th>
              <th className="px-3 py-2 border border-border-light bg-bg-page min-w-[80px]">F</th>
              <th className="px-3 py-2 border border-border-light bg-bg-page min-w-[80px]">G</th>
              <th className="px-4 py-2 text-left min-w-[200px]" />
            </tr>
          </thead>
          <tbody>
            {/* Row 1 - product/lot */}
            <tr>
              <td className="px-3 py-2 text-right text-text-muted border border-border-light bg-bg-page font-semibold">1</td>
              <td className="px-3 py-2 border border-border-light text-text-muted">Prod01</td>
              <td className="px-3 py-2 border border-border-light text-text-muted">LOT001</td>
              <td className="px-3 py-2 border border-border-light" />
              <td className="px-3 py-2 border border-border-light" />
              <td className="px-3 py-2 border border-border-light" />
              <td className="px-3 py-2 border border-border-light" />
              <td className="px-3 py-2 border border-border-light" />
              <td className="px-4 py-2 text-text-muted/60 italic text-xs">
                &larr; {tv('diagramProductLot')}
              </td>
            </tr>
            {/* Row 2 - lower limits */}
            <tr className="bg-blue-500/5">
              <td className="px-3 py-2 text-right text-text-muted border border-border-light bg-bg-page font-semibold">2</td>
              <td className="px-3 py-2 border border-border-light text-text-muted">{tv('diagramLower')}</td>
              <td className="px-3 py-2 border border-border-light" />
              <td className="px-3 py-2 border border-border-light" />
              <td className="px-3 py-2 border border-border-light" />
              <td className="px-3 py-2 border border-border-light font-bold text-blue-500">0.3</td>
              <td className="px-3 py-2 border border-border-light font-bold text-blue-500">-70</td>
              <td className="px-3 py-2 border border-border-light font-bold text-blue-500">1.0</td>
              <td className="px-4 py-2 text-blue-500 font-semibold text-sm">
                &larr; {tv('diagramLowerRow')}
              </td>
            </tr>
            {/* Row 3 - upper limits */}
            <tr className="bg-orange-500/5">
              <td className="px-3 py-2 text-right text-text-muted border border-border-light bg-bg-page font-semibold">3</td>
              <td className="px-3 py-2 border border-border-light text-text-muted">{tv('diagramUpper')}</td>
              <td className="px-3 py-2 border border-border-light" />
              <td className="px-3 py-2 border border-border-light" />
              <td className="px-3 py-2 border border-border-light" />
              <td className="px-3 py-2 border border-border-light font-bold text-orange-500">5.4</td>
              <td className="px-3 py-2 border border-border-light font-bold text-orange-500">70</td>
              <td className="px-3 py-2 border border-border-light font-bold text-orange-500">50</td>
              <td className="px-4 py-2 text-orange-500 font-semibold text-sm">
                &larr; {tv('diagramUpperRow')}
              </td>
            </tr>
            {/* Row 4 - header row */}
            <tr className="bg-accent/8">
              <td className="px-3 py-2 text-right text-text-muted border border-border-light bg-bg-page font-semibold">4</td>
              <td className="px-3 py-2 border border-border-light font-bold text-accent">WAFER</td>
              <td className="px-3 py-2 border border-border-light font-bold text-accent">BIN</td>
              <td className="px-3 py-2 border border-border-light font-bold text-accent">X</td>
              <td className="px-3 py-2 border border-border-light font-bold text-accent">Y</td>
              <td className="px-3 py-2 border border-border-light font-bold text-green-600">Param1</td>
              <td className="px-3 py-2 border border-border-light font-bold text-green-600">Param2</td>
              <td className="px-3 py-2 border border-border-light font-bold text-green-600">Param3</td>
              <td className="px-4 py-2 text-accent font-semibold text-sm">
                &larr; {tv('diagramHeaderRow')}
              </td>
            </tr>
            {/* Row 5 - data row */}
            <tr className="bg-emerald-500/5">
              <td className="px-3 py-2 text-right text-text-muted border border-border-light bg-bg-page font-semibold">5</td>
              <td className="px-3 py-2 border border-border-light">W01</td>
              <td className="px-3 py-2 border border-border-light">1</td>
              <td className="px-3 py-2 border border-border-light">13</td>
              <td className="px-3 py-2 border border-border-light">2</td>
              <td className="px-3 py-2 border border-border-light">1.05</td>
              <td className="px-3 py-2 border border-border-light">-0.8</td>
              <td className="px-3 py-2 border border-border-light">12.3</td>
              <td className="px-4 py-2 text-emerald-600 font-semibold text-sm">
                &larr; {tv('diagramDataRow')}
              </td>
            </tr>
            {/* Row 6 - data row 2 */}
            <tr>
              <td className="px-3 py-2 text-right text-text-muted border border-border-light bg-bg-page font-semibold">6</td>
              <td className="px-3 py-2 border border-border-light">W01</td>
              <td className="px-3 py-2 border border-border-light">1</td>
              <td className="px-3 py-2 border border-border-light">17</td>
              <td className="px-3 py-2 border border-border-light">2</td>
              <td className="px-3 py-2 border border-border-light">1.02</td>
              <td className="px-3 py-2 border border-border-light">-0.6</td>
              <td className="px-3 py-2 border border-border-light">11.9</td>
              <td className="px-4 py-2 text-text-muted/60 italic text-xs">...</td>
            </tr>
          </tbody>
        </table>
      </div>

      {/* Column annotations */}
      <div className="flex flex-wrap gap-x-6 gap-y-1.5 text-sm text-text-secondary mt-1">
        <span><b className="text-accent">A(1)</b> = {tv('diagramColWafer')}</span>
        <span><b className="text-accent">B(2)</b> = {tv('diagramColBin')}</span>
        <span><b className="text-accent">C(3)</b> = {tv('diagramColX')}</span>
        <span><b className="text-accent">D(4)</b> = {tv('diagramColY')}</span>
        <span><b className="text-green-600">E(5)</b> = {tv('diagramColElec')}</span>
      </div>

      <p className="text-sm text-text-muted mt-1">
        {tv('helpNote')}
      </p>
    </div>
  )
}

/* ── Format row editor ── */
/* Whether a template still reads the file it was built from. Shown here
   because a template is otherwise only exercised at upload time, by which
   point a bad reading looks like a problem with the uploaded file — which is
   how 無錫 lost a round of testing to a 世界先進 template that reported 669
   wafers for a single-wafer file. */
function HealthBadge({ fmt }: { fmt: VendorFormat }) {
  const { t } = useTranslation('settings')
  const status = fmt.health ?? 'unchecked'
  // 'pending': still being checked; say nothing until there is something to say.
  if (status === 'ok' || status === 'pending') return null

  const REASONS: Record<string, string> = {
    no_params: 'healthNoParams', no_wafers: 'healthNoWafers', no_rows: 'healthNoRows',
    parse_failed: 'healthParseFailed', product_is_a_label: 'healthProductLabel',
    lot_is_a_label: 'healthLotLabel', too_many_wafers: 'healthTooManyWafers',
    no_sample: 'healthNoSample', sample_missing: 'healthSampleMissing',
  }
  const tone = status === 'broken'
    ? 'bg-badge-fail text-error'
    : status === 'suspect' ? 'bg-badge-warn text-warning' : 'bg-bg-card text-text-muted'
  const label = t(`vendors.health${status.charAt(0).toUpperCase()}${status.slice(1)}`)
  const reason = fmt.healthReason ? t(`vendors.${REASONS[fmt.healthReason] ?? 'healthUnchecked'}`) : ''
  const d = fmt.healthDetail
  const detail = d && d.sampleName
    ? t('vendors.healthDetail', {
        file: d.sampleName, params: d.params ?? 0, wafers: d.wafers ?? 0, rows: d.rows ?? 0,
      })
    : ''

  // The reason used to live only in the tooltip, so the row said "模板異常"
  // and nothing else — the one thing it needed to say was the one thing you
  // had to hover to find.
  return (
    <span className="flex items-center gap-1.5">
      <span className={`flex items-center gap-1 px-1.5 py-0.5 text-[10px] font-semibold ${tone}`}
            title={[reason, detail, t('vendors.healthHint')].filter(Boolean).join('\n')}>
        {status === 'unchecked' ? <HelpCircle size={11} /> : <AlertTriangle size={11} />}
        {label}
      </span>
      {reason && status !== 'unchecked' && (
        <span className="text-[11px] text-text-muted" title={detail}>{reason}</span>
      )}
    </span>
  )
}

function FormatRow({
  fmt,
  vendorId,
  vendorCode,
  vendorName,
  onSaved,
  onDeleted,
  onCopied,
  onReload,
  onAskImport,
  lastAtSite,
}: {
  fmt: VendorFormat | null
  vendorId: number
  vendorCode: string
  vendorName?: string
  onSaved: (f: VendorFormat) => void
  onDeleted?: () => void
  /** A copy lands as a new row, so the whole list has to be refetched. */
  onCopied?: () => void | Promise<void>
  /** The wizard writes the template itself, under a name this component has
   *  never seen. Refetching is the only way to show what it actually saved. */
  onReload?: () => void | Promise<void>
  /** After the wizard saves a new file: offer to import its specs. */
  onAskImport?: (formatId: number, formatName: string, sampleId: number) => void
  /** The only template this vendor has at the template's 廠區: deleting it
   *  leaves that site unable to read the vendor's CP files. */
  lastAtSite?: boolean
}) {
  const { t } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const { ask, dialog } = useConfirm()
  const userDomain = useAuthStore((s) => s.user?.domain)
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin')
  const [editing, setEditing] = useState(fmt === null)
  // null when not renaming; the pending name while the inline field is open.
  const [renaming, setRenaming] = useState<string | null>(null)
  const [draft, setDraft] = useState<FormatDraft>(
    fmt ?? { ...DEFAULT_FORMAT, domain: isAdmin ? null : (userDomain ?? null) })
  const [saving, setSaving] = useState(false)
  const [showHelp, setShowHelp] = useState(false)
  const [wizardOpen, setWizardOpen] = useState(false)
  const [importOpen, setImportOpen] = useState(false)
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [downloadError, setDownloadError] = useState<string | null>(null)
  const [movingVendor, setMovingVendor] = useState(false)

  const tv = (k: string) => t(`vendors.${k}`)

  const numFields: { key: keyof FormatDraft; labelKey: string; helpKey: string; nullable?: boolean }[] = [
    { key: 'header_row', labelKey: 'headerRow', helpKey: 'helpHeaderRow' },
    { key: 'data_start_row', labelKey: 'dataStartRow', helpKey: 'helpDataStartRow' },
    { key: 'lower_limit_row', labelKey: 'lowerLimitRow', helpKey: 'helpLowerLimitRow' },
    { key: 'upper_limit_row', labelKey: 'upperLimitRow', helpKey: 'helpUpperLimitRow' },
    { key: 'electrical_start_col', labelKey: 'electricalStartCol', helpKey: 'helpElectricalStartCol' },
    { key: 'wafer_id_col', labelKey: 'waferIdCol', helpKey: 'helpWaferIdCol' },
    { key: 'bin_col', labelKey: 'binCol', helpKey: 'helpBinCol' },
    { key: 'x_coord_col', labelKey: 'xCoordCol', helpKey: 'helpXCoordCol', nullable: true },
    { key: 'y_coord_col', labelKey: 'yCoordCol', helpKey: 'helpYCoordCol', nullable: true },
    { key: 'product_id_col', labelKey: 'productIdCol', helpKey: 'helpProductIdCol', nullable: true },
    { key: 'lot_id_col', labelKey: 'lotIdCol', helpKey: 'helpLotIdCol', nullable: true },
    { key: 'fixed_die_count', labelKey: 'fixedDieCount', helpKey: 'helpFixedDieCount', nullable: true },
  ]

  const textFields: { key: keyof FormatDraft; labelKey: string; helpKey: string }[] = [
    { key: 'product_id_cell', labelKey: 'productIdCell', helpKey: 'helpProductIdCell' },
    { key: 'lot_id_cell', labelKey: 'lotIdCell', helpKey: 'helpLotIdCell' },
  ]

  // Descriptors added after the 2026-08 vendor survey. They were only editable
  // in the wizard, so a template using them (禾纳's label-anchored wafer id, for
  // instance) read as unconfigured here — WAFER ID 列 blank with no hint why.
  const advancedNumFields: { key: keyof FormatDraft; labelKey: string }[] = [
    { key: 'id_header_row', labelKey: 'wizard.roleIdHeaderRow' },
    { key: 'unit_row', labelKey: 'wizard.roleUnitRow' },
    // Only 捷芯微 needs these: its bins are tester codes with no 1 among them.
    { key: 'pass_col', labelKey: 'wizard.rolePassCol' },
  ]
  const advancedTextFields: { key: keyof FormatDraft; labelKey: string }[] = [
    { key: 'pass_rule', labelKey: 'wizard.rolePassRule' },
    { key: 'pass_value', labelKey: 'wizard.rolePassValue' },
    { key: 'wafer_id_cell', labelKey: 'wizard.cellAddress' },
    { key: 'wafer_id_label', labelKey: 'wizard.labelText' },
    { key: 'wafer_id_pattern', labelKey: 'wizard.pattern' },
    { key: 'product_id_label', labelKey: 'wizard.productLabel' },
    { key: 'product_id_pattern', labelKey: 'wizard.productPattern' },
    { key: 'product_id_filename_pattern', labelKey: 'wizard.productFilenamePattern' },
    { key: 'lot_id_label', labelKey: 'wizard.lotLabel' },
    { key: 'lot_id_pattern', labelKey: 'wizard.lotPattern' },
    { key: 'lot_id_filename_pattern', labelKey: 'wizard.lotFilenamePattern' },
    { key: 'sheet_selector', labelKey: 'wizard.sheetSelector' },
    { key: 'text_delimiter', labelKey: 'wizard.textDelimiter' },
  ]

  // Badge on the collapsed section, so a template configured through the wizard
  // advertises that it holds settings this form is not showing.
  const advancedCount = [
    ...advancedNumFields.map((f) => f.key),
    ...advancedTextFields.map((f) => f.key),
  ].filter((k) => draft[k] !== null && draft[k] !== undefined && draft[k] !== '').length

  async function save() {
    setSaving(true)
    try {
      const saved = fmt
        ? await updateVendorFormat(vendorId, fmt.id, draft)
        : await createVendorFormat(vendorId, draft, draft.domain ?? '')
      onSaved(saved)
      setEditing(false)
    } finally {
      setSaving(false)
    }
  }

  function cancel() {
    if (fmt === null) {
      onDeleted?.()
    } else {
      setDraft(fmt)
      setEditing(false)
    }
  }

  /** Just the name. The field editor saves the whole template; this does not
   *  touch a single row or column number, which is the point of separating it. */
  async function saveName() {
    if (!fmt || renaming === null) return
    const name = renaming.trim()
    if (!name || name === fmt.format_name) { setRenaming(null); return }
    setSaving(true)
    try {
      const saved = await updateVendorFormat(vendorId, fmt.id, { format_name: name })
      setRenaming(null)
      onSaved(saved)
    } finally {
      setSaving(false)
    }
  }

  function remove() {
    if (!fmt) return
    // Says it is a template, whose, and which 廠區's: the dialog used the
    // vendor's wording, and a template named "JXW" under 晶新微 read as
    // deleting the vendor.
    ask({ title: t('vendors.deleteFormatTitle'), subject: fmt.format_name || vendorCode,
          body: (
            <>
              <p>{t('vendors.deleteFormatBody', {
                site: fmt.domain ? siteLabel(fmt.domain) : t('vendors.sharedTemplate'),
                vendor: `${vendorCode} ${vendorName ?? ''}`.trim(),
              })}</p>
              {lastAtSite && <p className="mt-2 font-semibold text-error">{t('vendors.deleteFormatLast')}</p>}
            </>
          ),
          confirmLabel: tc('actions.delete'), danger: true },
        async () => { await deleteVendorFormat(vendorId, fmt.id); onDeleted?.() })
  }

  // Which 廠區 may use this template. It used to be fixed at creation with no
  // way to change it, so 東部高科's shared template — filed under 徐州 — simply
  // did not exist as far as 無錫's uploads were concerned, and rebuilding a
  // duplicate was the only way out. "" here means every site.
  async function moveSite(domain: string | null) {
    if (!fmt) return
    setSaving(true)
    try {
      onSaved(await updateVendorFormat(vendorId, fmt.id, { domain }))
    } catch (e) {
      setDownloadError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  if (!editing) {
    return (
      <div className="flex items-center gap-3 flex-wrap px-4 py-3 bg-bg-page
                      border border-border-light">
        {dialog}
        {movingVendor && fmt && (
          <MoveFormatVendorDialog
            formatName={fmt.format_name || vendorCode}
            currentVendor={{ id: vendorId, code: vendorCode, name: vendorName ?? '' }}
            onClose={() => setMovingVendor(false)}
            onMove={async (vid) => {
              await updateVendorFormat(vendorId, fmt.id, { vendor_id: vid })
              // It now lives under another vendor: this list no longer has it.
              await onReload?.()
            }}
          />
        )}
        <span className="flex-1 text-sm text-text-primary font-medium">{fmt?.format_name || '—'}</span>
        {!!fmt?.version && (
          <span className="px-1.5 py-0.5 bg-accent/10 text-accent text-[11px] font-heading
                           font-bold rounded" title={t('wizard.versionTip')}>
            v{fmt.version}
          </span>
        )}
        {fmt && <HealthBadge fmt={fmt} />}
        {/* Incomplete: said on the row, in red, with what is missing - an
            incomplete template otherwise only showed at upload. */}
        {fmt && (fmt.gaps?.length ?? 0) > 0 && (
          <span className="flex items-center gap-1 bg-badge-fail px-1.5 py-0.5 text-[10px] font-semibold text-error"
                title={(fmt.gaps ?? []).map((g) => `${g.label}：${g.hint}`).join('\n')}>
            <AlertTriangle size={11} />
            {t('vendors.incomplete', { what: (fmt.gaps ?? []).map((g) => g.label).join('、') })}
          </span>
        )}
        {fmt && (
          // 廠區 is an administrative concept: a site user's own site is
          // implicit in everything they do, so the control is theirs to read,
          // not to operate.
          isAdmin ? (
            <Select
              size="sm"
              align="right"
              className="w-[92px]"
              disabled={saving}
              value={fmt.domain ?? ''}
              onChange={(v) => moveSite(v || null)}
              options={assignableSiteOptions(t('vendors.formatSiteAll'), userDomain, true)}
            />
          ) : (
            <span className={`px-1.5 py-0.5 text-[10px] font-semibold ${siteTone(fmt.domain)}`}>
              {fmt.domain ? siteLabel(fmt.domain) : t('vendors.formatSiteAll')}
            </span>
          )
        )}
        {fmt && (
          <ShareSitesButton
            ownerDomain={fmt.domain}
            shared={fmt.shared_domains ?? []}
            onSave={async (domains) => {
              onSaved(await updateVendorFormat(vendorId, fmt.id, { shared_domains: domains }))
            }}
          />
        )}
        {renaming !== null && (
          <span className="flex w-full items-center gap-2">
            <input
              autoFocus
              value={renaming}
              onChange={(e) => setRenaming(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.nativeEvent.isComposing) void saveName()
                if (e.key === 'Escape') setRenaming(null)
              }}
              placeholder={t('vendors.formatNamePlaceholder')}
              className="flex-1 border border-accent/60 bg-bg-card px-3 py-1.5 text-[13px]
                         text-text-primary outline-none"
            />
            <button onClick={() => void saveName()} disabled={saving}
                    className="bg-accent px-3 py-1.5 text-xs text-white disabled:opacity-50">
              {t('vendors.save')}
            </button>
            <button onClick={() => setRenaming(null)}
                    className="border border-border-light px-3 py-1.5 text-xs text-text-secondary">
              {t('vendors.cancel')}
            </button>
          </span>
        )}
        <button onClick={() => setWizardOpen(true)} title={t('wizard.openSaved')}
                className="flex items-center gap-1.5 px-2.5 py-1 text-xs bg-accent text-white
                           hover:opacity-90 cursor-pointer">
          <Wand2 size={13} /> {t('wizard.openSaved')}
        </button>
        {/* Beside 打開模板, not in the overflow menu: the gap this closes is
            not knowing the step exists. 徐州 finished a template here and then
            did not know how to get its limits into 審核規則. A template with
            no 廠區 cannot say which plant the 型號 belongs to. */}
        {fmt && (
          <button onClick={() => setImportOpen(true)}
                  disabled={!fmt.domain}
                  title={fmt.domain ? t('tplImport.buttonTip') : t('tplImport.needSite')}
                  className="flex items-center gap-1.5 border border-accent/60 px-2.5 py-1 text-xs
                             text-accent hover:bg-accent/5 cursor-pointer
                             disabled:cursor-not-allowed disabled:border-border-light disabled:text-text-muted">
            <ListPlus size={13} /> {t('tplImport.button')}
          </button>
        )}
        {fmt && (
          <CopyToSiteButton
            currentDomain={fmt.domain}
            label={fmt.format_name || vendorCode}
            onCopy={async (domain) => {
              await copyVendorFormat(vendorId, fmt.id, domain)
              await onCopied?.()
            }}
          />
        )}
        <OverflowMenu items={[
          ...(fmt?.sampleToken ? [{
            icon: <Download size={14} />,
            label: t('wizard.downloadSample'),
            onClick: async () => {
              setDownloadError(null)
              const r = await downloadSample(fmt.sampleToken as string,
                                             fmt.sampleName ?? 'sample')
              if (!r.ok) setDownloadError(r.error)
            },
          }] : []),
          // Renaming lived inside the field editor, which is a form about row
          // and column numbers — nothing to do with the name. "Open template"
          // reads as the thing you press to get at the template, so that is
          // what it does, and the name gets its own entry here with the rest
          // of the occasional actions.
          { icon: <Pencil size={14} />, label: t('vendors.renameFormat'),
            onClick: () => setRenaming(fmt?.format_name ?? '') },
          // The owning site moves it; a site it is only shared with cannot.
          ...(fmt && (isAdmin || fmt.domain === userDomain) ? [{
            icon: <ArrowRightLeft size={14} />, label: t('moveVendor.menu'),
            onClick: () => setMovingVendor(true) }] : []),
          { icon: <SlidersHorizontal size={14} />, label: t('vendors.editFields'),
            onClick: () => setEditing(true) },
          // A site a template is only shared with may not delete it: the
          // owning site's uploads would be left with nothing to read them.
          ...(isAdmin || !fmt?.domain || fmt.domain === userDomain ? [{
            icon: <Trash2 size={14} />, label: t('vendors.deleteFormat'),
            onClick: remove, danger: true }] : []),
        ]} />

        {/* A failed download used to be silent: the click fired a promise with
            `void`, so the rejection went nowhere and the button looked dead. */}
        {downloadError && (
          <span className="w-full flex items-center gap-1.5 text-[11px] text-error">
            <AlertTriangle size={11} className="shrink-0" />
            {t('wizard.downloadFailed')}: {downloadError}
          </span>
        )}

        {importOpen && fmt && (
          <TemplateImportModal
            formatId={fmt.id}
            formatName={fmt.format_name || vendorCode}
            onClose={() => setImportOpen(false)}
          />
        )}

        {wizardOpen && (
          <FormatWizard
            vendorId={vendorId}
            vendorCode={vendorCode}
            formatId={fmt?.id ?? null}
            initialTemplate={fmt ?? null}
            site={draft.domain ?? ''}
            onSiteChange={(d) => setDraft((x) => ({ ...x, domain: d }))}
            onClose={() => setWizardOpen(false)}
            onApply={(tpl) => {
              setDraft((d) => ({ ...d, ...tpl }) as FormatDraft)
              setWizardOpen(false)
            }}
            // The wizard saves its own template; `draft` here is whatever the
            // form had before it opened. Passing that back left the row showing
            // the old name — usually none at all — until the page was reloaded.
            onSaved={(id, info) => {
            setWizardOpen(false)
            void onReload?.()
            if (info?.newSample && info.sampleId) onAskImport?.(id, info.formatName, info.sampleId)
          }}
          />
        )}
      </div>
    )
  }

  return (
    <div className="border border-accent/30 bg-bg-page p-4 flex flex-col gap-3">
      {/* Format name + help toggle */}
      <div className="flex gap-3 items-center">
        <label className="text-xs font-semibold text-text-muted uppercase tracking-[1px] w-36 shrink-0">
          {tv('formatName')}
        </label>
        <input
          className="flex-1 bg-bg-card border border-border-light px-2 py-1.5 text-sm text-text-primary outline-none focus:border-accent"
          value={draft.format_name ?? ''}
          onChange={(e) => setDraft((d) => ({ ...d, format_name: e.target.value }))}
        />
        {/* Only while creating, and only for an admin. The site used to come
            from the page's 廠區 filter at save time — a control that reads as
            "what am I looking at" deciding where a new template lands. An
            existing template carries the same control on its own row, so
            repeating it here would be two places to change one thing. */}
        {fmt === null && isAdmin && (
          <>
            <label className="shrink-0 text-xs font-semibold uppercase tracking-[1px] text-text-muted">
              {tv('formatSite')}
            </label>
            <Select
              className="w-32 shrink-0"
              value={draft.domain ?? ''}
              onChange={(v) => setDraft((d) => ({ ...d, domain: v || null }))}
              options={assignableSiteOptions(tv('formatSiteAll'), userDomain, true)}
            />
          </>
        )}
        <button
          onClick={() => setShowHelp((v) => !v)}
          className={`flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-medium cursor-pointer transition-colors ${
            showHelp
              ? 'bg-accent/10 text-accent border border-accent/30'
              : 'text-text-muted hover:text-accent border border-transparent'
          }`}
        >
          <HelpCircle size={14} />
          {tv('helpToggle')}
        </button>
        <button
          onClick={() => setWizardOpen(true)}
          className="flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-medium cursor-pointer
                     bg-accent text-white hover:opacity-90 transition-opacity"
        >
          <Wand2 size={14} />
          {t('wizard.open')}
        </button>
      </div>

      {wizardOpen && (
        <FormatWizard
          vendorId={vendorId}
          vendorCode={vendorCode}
          formatId={fmt?.id ?? null}
          site={draft.domain ?? ''}
          onSiteChange={(d) => setDraft((x) => ({ ...x, domain: d }))}
          onClose={() => setWizardOpen(false)}
          onApply={(tpl) => {
            // The wizard only fills in what it resolved; anything it could not
            // determine keeps whatever the form already had.
            setDraft((d) => ({ ...d, ...tpl }) as FormatDraft)
            setWizardOpen(false)
          }}
          onSaved={(id, info) => {
            setWizardOpen(false)
            void onReload?.()
            if (info?.newSample && info.sampleId) onAskImport?.(id, info.formatName, info.sampleId)
            // A new template saved through the wizard, or the file filed
            // under an existing one: either way this empty row is done.
            if (!fmt) onDeleted?.()
          }}
        />
      )}

      {/* Collapsible help diagram */}
      {showHelp && <FormatHelpDiagram t={tv} />}

      {/* Fields grid */}
      <div className="grid grid-cols-2 gap-3">
        {numFields.map(({ key, labelKey, helpKey, nullable }) => (
          <div key={key} className="flex gap-2 items-center">
            <label className="text-xs font-semibold text-text-muted uppercase tracking-[1px] w-36 shrink-0 flex items-center gap-1.5">
              {tv(labelKey)}
              <FieldTip tip={tv(helpKey)} />
            </label>
            <input
              type="number"
              className="w-24 bg-bg-card border border-border-light px-2 py-1.5 text-sm text-text-primary outline-none focus:border-accent"
              // Narrowed explicitly: FormatDraft now also holds non-numeric
              // descriptors (param_cols, the wafer-id source), but numFields
              // only ever lists numeric keys.
              value={(draft[key] as number | null | undefined) ?? ''}
              onChange={(e) =>
                setDraft((d) => ({
                  ...d,
                  [key]: e.target.value === '' ? null : Number(e.target.value),
                }))
              }
              placeholder={nullable ? '—' : undefined}
            />
          </div>
        ))}
        {textFields.map(({ key, labelKey, helpKey }) => (
          <div key={key} className="flex gap-2 items-center">
            <label className="text-xs font-semibold text-text-muted uppercase tracking-[1px] w-36 shrink-0 flex items-center gap-1.5">
              {tv(labelKey)}
              <FieldTip tip={tv(helpKey)} />
            </label>
            <input
              type="text"
              className="w-24 bg-bg-card border border-border-light px-2 py-1.5 text-sm text-text-primary outline-none focus:border-accent"
              value={(draft[key] as string) ?? ''}
              onChange={(e) =>
                setDraft((d) => ({
                  ...d,
                  [key]: e.target.value === '' ? null : e.target.value,
                }))
              }
              placeholder="—"
            />
          </div>
        ))}
      </div>

      {/* Descriptors the wizard writes. Hidden behind a toggle because the
          click-driven wizard is the intended path, but shown here so a template
          never looks unconfigured just because this form did not render it. */}
      <div className="border-t border-border-light pt-3">
        <button
          onClick={() => setShowAdvanced((v) => !v)}
          className="flex items-center gap-1.5 text-xs font-semibold text-text-muted
                     uppercase tracking-[1px] hover:text-accent cursor-pointer"
        >
          {showAdvanced ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          {t('wizard.advanced')}
          {advancedCount > 0 && (
            <span className="ml-1 px-1.5 bg-accent/15 text-accent text-[10px]">
              {advancedCount}
            </span>
          )}
        </button>

        {showAdvanced && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-2.5 mt-3">
            <div className="flex gap-2 items-center">
              <label className="text-xs font-semibold text-text-muted uppercase
                                tracking-[1px] w-36 shrink-0">
                {t('wizard.waferSource')}
              </label>
              <select
                className="bg-bg-card border border-border-light px-2 py-1.5 text-sm
                           text-text-primary outline-none focus:border-accent"
                value={draft.wafer_id_source ?? ''}
                onChange={(e) =>
                  setDraft((d) => ({
                    ...d,
                    wafer_id_source: (e.target.value || undefined) as
                      VendorFormat['wafer_id_source'],
                  }))
                }
              >
                <option value="">{t('wizard.unset')}</option>
                {(['column', 'cell', 'label', 'filename', 'single'] as const).map((s) => (
                  <option key={s} value={s}>{t(`wizard.src_${s}`)}</option>
                ))}
              </select>
            </div>
            {advancedNumFields.map(({ key, labelKey }) => (
              <div key={key} className="flex gap-2 items-center">
                <label className="text-xs font-semibold text-text-muted uppercase
                                  tracking-[1px] w-36 shrink-0">{t(labelKey)}</label>
                <input
                  type="number"
                  className="w-24 bg-bg-card border border-border-light px-2 py-1.5 text-sm
                             text-text-primary outline-none focus:border-accent"
                  value={(draft[key] as number | null | undefined) ?? ''}
                  onChange={(e) =>
                    setDraft((d) => ({
                      ...d,
                      [key]: e.target.value === '' ? null : Number(e.target.value),
                    }))
                  }
                  placeholder="—"
                />
              </div>
            ))}
            {advancedTextFields.map(({ key, labelKey }) => (
              <div key={key} className="flex gap-2 items-center">
                <label className="text-xs font-semibold text-text-muted uppercase
                                  tracking-[1px] w-36 shrink-0">{t(labelKey)}</label>
                <input
                  type="text"
                  className="flex-1 min-w-0 bg-bg-card border border-border-light px-2 py-1.5
                             text-sm font-mono text-text-primary outline-none focus:border-accent"
                  value={(draft[key] as string) ?? ''}
                  onChange={(e) =>
                    setDraft((d) => ({
                      ...d,
                      [key]: e.target.value === '' ? null : e.target.value,
                    }))
                  }
                  placeholder="—"
                />
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Action buttons */}
      <div className="flex gap-2 justify-end">
        <button onClick={cancel} className="flex items-center gap-1.5 px-4 py-1.5 text-sm border border-border-light text-text-secondary hover:text-text-primary cursor-pointer">
          <X size={13} /> Cancel
        </button>
        <button onClick={save} disabled={saving} className="flex items-center gap-1.5 px-4 py-1.5 text-sm bg-accent text-white hover:bg-accent/90 cursor-pointer disabled:opacity-50">
          <Check size={13} /> {saving ? '...' : 'Save'}
        </button>
      </div>
    </div>
  )
}

function VendorCard({ vendor, siteFilter, onDeleted, onRenamed, onSitesChanged, defaultOpen, matched }: {
  vendor: Vendor
  /** After the 共用廠區 dialog saves, so the row's 共用 tag follows. */
  onSitesChanged?: (linked: string[]) => void
  /** Template ids a search matched: the card opens and marks them. */
  matched?: Set<number>
  siteFilter: string
  onDeleted: () => void
  /** The vendor as the server returned it. Renaming reused onDeleted at first,
   *  and onDeleted drops the row from the list — so the vendor vanished the
   *  moment it was renamed and only a refresh brought it back. */
  onRenamed: (v: Vendor) => void
  defaultOpen?: boolean
}) {
  const { t } = useTranslation('settings')
  // A freshly created vendor opens straight onto its (empty) template list, so
  // the next step is in front of the user rather than one click away.
  const [expanded, setExpanded] = useState(!!defaultOpen)
  // The vendor's display name while it is being edited in place.
  const [editingName, setEditingName] = useState<string | null>(null)
  const [savingName, setSavingName] = useState(false)
  const [nameError, setNameError] = useState('')
  const [formats, setFormats] = useState<VendorFormat[]>([])
  const [loaded, setLoaded] = useState(false)
  // This vendor's templates other 廠區 keep: shown read-only, copied on request.
  const [others, setOthers] = useState<OtherSiteTemplate[]>([])
  const [copying, setCopying] = useState<number | null>(null)
  const [previewing, setPreviewing] = useState<OtherSiteTemplate | null>(null)
  const [copyError, setCopyError] = useState<string | null>(null)
  const myDomain = useAuthStore((s) => s.user?.domain)
  const amAdmin = useAuthStore((s) => s.user?.role === 'admin')
  const [addingNew, setAddingNew] = useState(false)
  // Asked once a template has just been saved with a new file.
  const [askImport, setAskImport] = useState<{ formatId: number; formatName: string; sampleId: number } | null>(null)
  const offerImport = (formatId: number, formatName: string, sampleId: number) =>
    setAskImport({ formatId, formatName, sampleId })
  // The badges now list the sites whose templates this viewer can actually
  // use — the vendor's contents — rather than whoever created it.
  //
  // Once the list below is loaded it becomes the source: the counts came from
  // the page's vendor fetch, which a delete here does not touch, so the row
  // went on claiming "1 份模板" above a list saying there were none until the
  // page was reloaded.
  const templateSites = loaded
    ? Array.from(new Set(formats.map((f) => f.domain ?? ''))).sort()
    : (vendor.templateSites ?? [])
  const formatCount = loaded ? formats.length : (vendor.formatCount ?? 0)
  const blocked = loaded ? formats.length === 0 : cannotUpload(vendor)

  const [confirmDelete, setConfirmDelete] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  // Switched off per 廠區 (2026-12-10): the normal way to retire a vendor.
  // Nothing is deleted; that site just cannot upload its CP until it is back.
  const [offSites, setOffSites] = useState<string[]>(vendor.disabledSites ?? [])
  const { ask: askCard, dialog: cardDialog } = useConfirm()
  const { t: tc } = useTranslation('common')
  const switchSite = amAdmin
    ? (siteFilter || ((vendor.linkedSites ?? []).length === 1 ? vendor.linkedSites![0] : ''))
    : (myDomain ?? '')
  const offHere = !!switchSite && offSites.includes(switchSite)

  async function toggleEnabled() {
    setDeleteError(null)
    try {
      const r = await setVendorEnabled(vendor.id, offHere, switchSite)
      setOffSites((prev) => offHere ? prev.filter((d) => d !== r.site) : [...prev, r.site])
    } catch (e) {
      setDeleteError(e instanceof Error ? e.message : String(e))
    }
  }

  async function remove() {
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteVendor(vendor.id)
      onDeleted()
    } catch (e) {
      // The server refuses while lots exist and says how many; show that
      // rather than a generic failure.
      setDeleteError(e instanceof Error ? e.message : String(e))
      setConfirmDelete(false)
    } finally {
      setDeleting(false)
    }
  }

  // Also when it turns true later: a search's results arrive after the card
  // for the typed text is already on screen.
  useEffect(() => {
    if (defaultOpen) { setExpanded(true); void loadFormats() }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [defaultOpen])

  /** Same name next to same name, so a template and its copies for other 廠區
   *  sit together instead of the copy landing at the bottom of the list. */
  function ordered(list: VendorFormat[]): VendorFormat[] {
    return [...list].sort((a, b) =>
      (a.format_name ?? '').localeCompare(b.format_name ?? '')
      || (a.domain ?? '').localeCompare(b.domain ?? '')
      || a.id - b.id)
  }

  /** Health of the templates the list could not answer for yet, one at a time
   *  so a slow sample does not hold up the others' requests. */
  async function fillHealth(list: VendorFormat[]) {
    for (const f of list.filter((x) => x.health === 'pending')) {
      try {
        const h = await getFormatHealth(vendor.id, f.id)
        setFormats((prev) => prev.map((x) => (x.id === f.id ? { ...x, ...h } : x)))
      } catch { /* left without a badge */ }
    }
  }

  async function loadFormats() {
    if (loaded) return
    const list = ordered(await getVendorFormats(vendor.id, siteFilter))
    setFormats(list)
    setLoaded(true)
    void fillHealth(list)
    getOtherSiteTemplates(vendor.id).then(setOthers).catch(() => setOthers([]))
  }

  async function copyToMine(o: OtherSiteTemplate) {
    setCopying(o.id)
    setCopyError(null)
    try {
      await copyTemplateToMine(vendor.id, o.id)
      await reloadFormats()
    } catch (e) {
      setCopyError(e instanceof Error ? e.message : String(e))
    } finally {
      setCopying(null)
    }
  }

  /** Refetch regardless of `loaded` — a copy adds a row this component did not
   *  create, so patching state in place cannot show it. */
  async function reloadFormats() {
    const list = ordered(await getVendorFormats(vendor.id, siteFilter))
    setFormats(list)
    void fillHealth(list)
  }

  function toggle() {
    if (!expanded) loadFormats()
    setExpanded((v) => !v)
  }

  async function saveVendorName() {
    const name = (editingName ?? '').trim()
    if (!name || name === vendor.name) { setEditingName(null); return }
    setSavingName(true)
    try {
      onRenamed(await renameVendor(vendor.id, name))
      setEditingName(null)
    } catch (e) {
      setNameError(e instanceof Error ? e.message : String(e))
    } finally {
      setSavingName(false)
    }
  }

  return (
    <div className="bg-bg-card border border-border-light">
      <div className="w-full flex items-center gap-3 pr-4 hover:bg-bg-page transition-colors">
      <button
        onClick={toggle}
        className="flex-1 min-w-0 flex items-center gap-3 px-5 py-4 cursor-pointer text-left"
      >
        {expanded ? <ChevronDown size={17} className="text-text-muted" /> : <ChevronRight size={17} className="text-text-muted" />}
        <span className="font-heading text-sm font-bold uppercase tracking-[1px] text-accent">{vendor.code}</span>
        {/* The name, editable in place. 徐州's XSW / JXW / JSX came in under
            their codes while their Chinese names were being confirmed, and
            there was nowhere to put the answer when it arrived. The code is
            left alone: products, templates and the sheets that arrive named
            after it are all filed under it. */}
        {editingName === null ? (
          <span className="text-base text-text-primary">{vendor.name}</span>
        ) : (
          <span
            className="flex items-center gap-2"
            onClick={(e) => { e.stopPropagation(); e.preventDefault() }}
          >
            <input
              autoFocus
              value={editingName}
              onChange={(e) => setEditingName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.nativeEvent.isComposing) void saveVendorName()
                if (e.key === 'Escape') setEditingName(null)
              }}
              className="w-[180px] border border-accent/60 bg-bg-card px-2 py-1 text-[13px]
                         text-text-primary outline-none"
            />
            <button onClick={() => void saveVendorName()} disabled={savingName}
                    className="bg-accent px-2.5 py-1 text-[11px] text-white disabled:opacity-50">
              {t('vendors.save')}
            </button>
            <button onClick={() => setEditingName(null)}
                    className="border border-border-light px-2.5 py-1 text-[11px] text-text-secondary">
              {t('vendors.cancel')}
            </button>
          </span>
        )}
        {templateSites.length > 0 && (
          <span className="flex items-center gap-1">
            {templateSites.map((d) => (
              <span
                key={d || 'shared'}
                title={t('vendors.siteHasTemplate', {
                  site: d ? siteLabel(d) : t('vendors.sharedTemplate'),
                })}
                className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${siteTone(d)}`}
              >
                {d ? siteLabel(d) : t('vendors.sharedTemplate')}
              </span>
            ))}
          </span>
        )}
        {/* The other 廠區 this vendor is shared with. The badges before it only
            say where templates are, so 晶新微 shared with 徐州 looked like
            台灣's alone. */}
        {(() => {
          const others = (vendor.linkedSites ?? [])
            .filter((d) => d !== myDomain && !templateSites.includes(d))
          return others.length > 0 && (
            <span className="flex items-center gap-1 border border-dashed border-border-light px-1.5 py-0.5
                             text-[10px] text-text-muted" title={t('vendors.sharedWithHint')}>
              <Building2 size={10} />
              {t('vendors.sharedWith')}
              {others.map((d) => (
                <span key={d} className={`rounded px-1 font-semibold ${siteTone(d)}`}>{siteLabel(d)}</span>
              ))}
            </span>
          )
        })()}
        {/* How many templates, without expanding. One per vendor is usually
            all that is needed — the uploader tries every template a vendor has
            and keeps whichever reads the file best — so a count above one is
            worth a look: it is either a genuinely different layout or a
            duplicate nobody noticed. */}
        {!blocked && formatCount > 0 && (
          <span className="text-[11px] text-text-muted" title={t('vendors.formatCountHint')}>
            {t('vendors.formatCount', { count: formatCount })}
          </span>
        )}
        {offSites.map((d) => (
          <span key={`off-${d}`} data-testid="vendor-disabled"
                className="flex items-center gap-1 rounded bg-text-muted/15 px-2 py-0.5 text-[10px] font-semibold text-text-secondary"
                title={t('vendors.disabledHint')}>
            <Power size={10} />
            {amAdmin ? t('vendors.disabledAt', { site: siteLabel(d) }) : t('vendors.disabled')}
          </span>
        ))}
        {blocked && (
          <span className="flex items-center gap-1 rounded bg-error/10 px-2 py-0.5
                           text-[10px] font-semibold text-error"
                title={t('vendors.noTemplateHint')}>
            <AlertTriangle size={10} />
            {t('vendors.noTemplateWarning')}
          </span>
        )}
      </button>

      {cardDialog}
      {(
        <span className="flex shrink-0 items-center gap-1">
          <VendorSitesButton
            vendorId={vendor.id}
            onChanged={(linked) => {
              // Left by my own site: it is no longer mine to list.
              if (!amAdmin && myDomain && !linked.includes(myDomain)) onDeleted()
              else onSitesChanged?.(linked)
            }}
          />
          {editingName === null && (
            <button onClick={() => { setEditingName(vendor.name); setNameError('') }}
                    title={t('vendors.renameVendor')}
                    className="p-1.5 text-text-muted hover:text-accent cursor-pointer">
              <Pencil size={14} />
            </button>
          )}
          <button onClick={() => {
                    setDeleteError(null)
                    askCard({ title: t(offHere ? 'vendors.enableTitle' : 'vendors.disableTitle'),
                              subject: `${vendor.code} ${vendor.name}`,
                              body: t(offHere ? 'vendors.confirmEnable' : 'vendors.confirmDisable', { vendor: `${vendor.code} ${vendor.name}` }),
                              confirmLabel: t(offHere ? 'vendors.enable' : 'vendors.disable') },
                            toggleEnabled)
                  }}
                  data-testid="vendor-switch"
                  title={t(offHere ? 'vendors.enable' : 'vendors.disable')}
                  className={`p-1.5 cursor-pointer ${offHere ? 'text-accent hover:opacity-80' : 'text-text-muted hover:text-amber-700'}`}>
            <Power size={14} />
          </button>
          <button onClick={() => {
                    setDeleteError(null)
                    askCard({ title: t('vendors.deleteVendorTitle'), subject: `${vendor.code} ${vendor.name}`,
                              body: t('vendors.confirmDeleteVendor', { vendor: `${vendor.code} ${vendor.name}` }),
                              confirmLabel: tc('actions.delete'), danger: true },
                            remove)
                  }}
                  title={t('vendors.deleteVendor')}
                  className="p-1.5 text-text-muted hover:text-error cursor-pointer">
            <Trash2 size={15} />
          </button>
        </span>
      )}
      </div>

      {nameError && (
        <div className="px-5 py-2 border-t border-error/30 bg-error/5 text-xs text-error">
          {nameError}
        </div>
      )}

      {deleteError && (
        <div className="px-5 py-2 border-t border-error/30 bg-error/5 text-xs text-error">
          {deleteError}
        </div>
      )}

      {expanded && (
        <div className="flex flex-col">
          {/* Sub-header bar — visually separated from vendor row */}
          <div className="flex items-center justify-between px-5 py-2.5 bg-bg-page border-t border-border-light">
            <span className="text-xs font-bold text-text-muted uppercase tracking-[1px]">
              {/* Whose templates these are: with the vendor shared, the list
                  below holds another site's too, so this one says it is mine. */}
              {!amAdmin && myDomain ? (
                <span className="flex items-center gap-1.5 normal-case tracking-normal">
                  <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${siteTone(myDomain)}`}>
                    {siteLabel(myDomain)}
                  </span>
                  {t('vendors.myTemplates')}
                </span>
              ) : t('vendors.formats')}
            </span>
            <button
              onClick={() => setAddingNew(true)}
              className="flex items-center gap-1 text-sm text-accent hover:text-accent/80 cursor-pointer font-medium"
            >
              <Plus size={14} /> {t('vendors.addFormat')}
            </button>
          </div>

          {/* Format rows */}
          <div className="px-5 pb-5 pt-3 flex flex-col gap-2">
            {/* Only once loaded: while the list is on its way it is not empty,
                and "尚無格式模板" over a vendor with two read as a wrong answer. */}
            {!loaded && (
              <p className="text-sm text-text-muted py-1">{t('vendors.loadingFormats')}</p>
            )}
            {loaded && formats.length === 0 && !addingNew && (
              <p className="text-sm text-text-muted py-1">{t('vendors.noFormats')}</p>
            )}

            {formats.map((fmt) => (
              <div key={fmt.id}
                   className={matched?.has(fmt.id) ? 'outline outline-2 outline-accent/60 outline-offset-2' : undefined}>
              <FormatRow
                fmt={fmt}
                vendorId={vendor.id}
                vendorCode={vendor.code}
                vendorName={vendor.name}
                onSaved={(saved) => setFormats((prev) =>
                  ordered(prev.map((f) => (f.id === saved.id ? saved : f))))}
                onDeleted={() => setFormats((prev) => prev.filter((f) => f.id !== fmt.id))}
                onCopied={reloadFormats}
                onReload={reloadFormats}
                onAskImport={offerImport}
                lastAtSite={formats.filter((f) => f.domain === fmt.domain).length === 1}
              />
              </div>
            ))}

            {/* Other 廠區' templates of this vendor: seen, not edited. Copying
                makes this site its own, under this vendor; theirs stays put. */}
            {loaded && others.length > 0 && (
              <div className="mt-3 flex flex-col gap-1.5" data-testid="other-site-templates">
                <div className="flex items-center gap-1.5 text-[11px] font-bold text-text-muted">
                  {Array.from(new Set(others.map((o) => o.domain))).map((d) => (
                    <span key={d} className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${siteTone(d)}`}>
                      {siteLabel(d)}
                    </span>
                  ))}
                  {t('vendors.otherTitle')}
                </div>
                {others.map((o) => (
                  <div key={o.id}
                       className="flex items-center gap-3 border border-dashed border-border-light px-4 py-2.5 text-sm">
                    <span className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold ${siteTone(o.domain)}`}>
                      {siteLabel(o.domain)}
                    </span>
                    <span className="min-w-0 truncate text-text-secondary">{o.format_name}</span>
                    {o.sample && (
                      <span className="hidden min-w-0 truncate text-[11px] text-text-muted md:inline">
                        {t('vendors.otherSample', { file: o.sample })}
                      </span>
                    )}
                    <button
                      onClick={() => setPreviewing(o)}
                      className="ml-auto flex shrink-0 items-center gap-1 border border-border-light px-2.5 py-1
                                 text-[12px] text-text-secondary hover:text-accent hover:border-accent/50 cursor-pointer"
                    >
                      {t('vendors.preview')}
                    </button>
                    <button
                      onClick={() => void copyToMine(o)}
                      disabled={copying !== null}
                      className="flex shrink-0 items-center gap-1 border border-accent/50 px-2.5 py-1
                                 text-[12px] text-accent hover:bg-accent/5 disabled:opacity-50 cursor-pointer"
                    >
                      {t('vendors.copyToMine')}
                    </button>
                  </div>
                ))}
                <p className="text-[11.5px] text-text-muted">{t('vendors.otherHint')}</p>
                {copyError && <p className="text-[12px] text-error">{copyError}</p>}
                {previewing && (
                  <OtherTemplatePreviewModal
                    vendorId={vendor.id}
                    fmtId={previewing.id}
                    onClose={() => setPreviewing(null)}
                    onCopy={() => { const o = previewing; setPreviewing(null); void copyToMine(o) }}
                  />
                )}
              </div>
            )}

            {addingNew && (
              <FormatRow
                fmt={null}
                vendorId={vendor.id}
                vendorCode={vendor.code}
                onSaved={(saved) => {
                  setFormats((prev) => ordered([...prev, saved]))
                  setAddingNew(false)
                }}
                onDeleted={() => setAddingNew(false)}
                onReload={reloadFormats}
                onAskImport={offerImport}
              />
            )}
          </div>
        </div>
      )}

      {askImport && (
        <TemplateImportModal
          formatId={askImport.formatId}
          formatName={askImport.formatName}
          initialSampleId={askImport.sampleId}
          justSaved
          onClose={() => setAskImport(null)}
        />
      )}
    </div>
  )
}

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

export default function VendorsPage() {
  const { t } = useTranslation('settings')
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin')
  const [vendors, setVendors] = useState<Vendor[]>([])
  const [filterSite, setFilterSite] = useState('')
  const [showAddForm, setShowAddForm] = useState(false)
  const [newCode, setNewCode] = useState('')
  const [newName, setNewName] = useState('')
  const [saving, setSaving] = useState(false)
  const [justCreated, setJustCreated] = useState<string | null>(null)
  // Why adding failed — it used to fail silently (the error only reached the
  // console), so a code taken by another site looked like a broken button.
  const [addError, setAddError] = useState('')
  // The code was another site's vendor and this site was linked to it.
  const [linked, setLinked] = useState<{ code: string; name: string } | null>(null)
  const [page, setPage] = useState(1)
  // Search box: vendor code / name, template name, or a sample's file name.
  const [query, setQuery] = useState('')
  const [searched, setSearched] = useState('')
  // One vendor picked from the dropdown ('' = all). Its options are every
  // vendor of the site, not what the search left, so they come separately.
  const [pick, setPick] = useState('')
  const [allVendors, setAllVendors] = useState<Vendor[]>([])
  useEffect(() => {
    getVendors(filterSite).then(setAllVendors)
  }, [filterSite])

  useEffect(() => {
    // Page 1 for a new filter, set here rather than in an effect on
    // `filterSite` — a second effect writing state after this one lands is the
    // cascading-render pattern the linter flags elsewhere in this file.
    setPage(1)
    // Only the answer to the latest search is used: "J" can come back after
    // "JXW" and would put its long list back on screen.
    let current = true
    getVendors(filterSite, searched).then((v) => { if (current) setVendors(v) })
    return () => { current = false }
  }, [filterSite, searched])

  // Typed text is sent a moment after the last key, not on every keystroke.
  useEffect(() => {
    const h = setTimeout(() => { setSearched(query.trim()); setPage(1) }, 300)
    return () => clearTimeout(h)
  }, [query])

  const PER_PAGE = 10
  const listed = pick ? vendors.filter((v) => v.code === pick) : vendors
  const pageCount = Math.max(1, Math.ceil(listed.length / PER_PAGE))
  // A deletion can empty the last page; clamp on read rather than in an effect.
  const current = Math.min(page, pageCount)
  const shown = listed.slice((current - 1) * PER_PAGE, current * PER_PAGE)

  async function addVendor() {
    if (!newCode.trim() || !newName.trim()) return
    setSaving(true)
    setAddError('')
    setLinked(null)
    try {
      const v = await createVendor({ code: newCode.trim(), name: newName.trim() })
      setVendors((prev) => (prev.some((x) => x.id === v.id) ? prev : [...prev, v])
        .sort((a, b) => a.code.localeCompare(b.code)))
      setNewCode('')
      setNewName('')
      setShowAddForm(false)
      if (v.linkedExisting) setLinked({ code: v.code, name: v.name })
      // A vendor with no template cannot receive an upload, and nothing used to
      // say so — one vendor sat half-configured for two months that way.
      setJustCreated(v.code)
    } catch (e) {
      setAddError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="p-9 pl-11 flex flex-col gap-5">
      <div className="flex items-center justify-between">
        <PageHeader
          title={t('vendors.title')}
          subtitle={t('vendors.desc')}
          titleAfter={
            <HelpButton
              title={t('help.vendors.title')}
              label={t('help.vendors.label')}
              steps={pageHelp(t, 'vendors')}
            />
          }
        />
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-2 border border-border-light bg-bg-card px-3 py-2 w-72
                            focus-within:border-accent">
            <Search size={15} className="text-text-muted shrink-0" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t('vendors.searchPlaceholder')}
              className="flex-1 min-w-0 bg-transparent text-sm outline-none placeholder:text-text-muted"
            />
            {query && (
              <button onClick={() => setQuery('')} className="text-text-muted hover:text-text-primary cursor-pointer"
                      aria-label={t('vendors.searchClear')}>
                <X size={14} />
              </button>
            )}
          </label>
          <SearchSelect
            className="w-48"
            value={pick}
            onChange={(v) => { setPick(v); setPage(1) }}
            items={['', ...allVendors.map((v) => v.code)]}
            labels={{ '': t('vendors.filterAll'), ...Object.fromEntries(allVendors.map((v) => [v.code, v.name])) }}
            placeholder={t('vendors.filterAll')}
            searchPlaceholder={t('vendors.filterSearch')}
          />
          {isAdmin && (
            <Select
              className="w-32"
              value={filterSite}
              onChange={setFilterSite}
              options={siteOptions(t('scores.allSites'))}
            />
          )}
          <button
            onClick={() => setShowAddForm(true)}
            className="flex items-center gap-2 px-4 py-2 bg-accent text-white text-sm font-medium hover:bg-accent/90 cursor-pointer"
          >
            <Plus size={16} /> {t('vendors.addVendor')}
          </button>
        </div>
      </div>

      {showAddForm && (
        <div className="bg-bg-card border border-accent/30 p-5 flex gap-3 items-end">
          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-semibold text-text-muted uppercase tracking-[1px]">
              {t('vendors.vendorCode')}
            </label>
            <input
              className="bg-bg-page border border-border-light px-3 py-2 text-sm text-text-primary outline-none focus:border-accent w-28"
              value={newCode}
              onChange={(e) => setNewCode(e.target.value.toUpperCase())}
              maxLength={10}
              placeholder="JJW"
            />
          </div>
          <div className="flex flex-col gap-1.5 flex-1">
            <label className="text-xs font-semibold text-text-muted uppercase tracking-[1px]">
              {t('vendors.vendorName')}
            </label>
            <input
              className="bg-bg-page border border-border-light px-3 py-2 text-sm text-text-primary outline-none focus:border-accent w-full"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="Vendor Full Name"
            />
          </div>
          <button
            onClick={addVendor}
            disabled={saving}
            className="flex items-center gap-1.5 px-4 py-2 text-sm bg-accent text-white hover:bg-accent/90 cursor-pointer disabled:opacity-50"
          >
            <Check size={14} /> Save
          </button>
          <button
            onClick={() => { setShowAddForm(false); setAddError('') }}
            className="flex items-center gap-1.5 px-4 py-2 text-sm border border-border-light text-text-secondary hover:text-text-primary cursor-pointer"
          >
            <X size={14} /> Cancel
          </button>
        </div>
      )}
      {showAddForm && addError && (
        <div className="-mt-3 px-4 py-2.5 border border-error/30 bg-badge-fail text-error text-[13px]">
          {addError}
        </div>
      )}
      {linked && (
        <div className="flex items-center gap-2 px-4 py-2.5 border border-accent/40 bg-accent/5
                        text-text-secondary text-[13px]">
          <span className="flex-1">{t('vendors.linkedExisting', linked)}</span>
          <button onClick={() => setLinked(null)} className="hover:opacity-70 cursor-pointer">
            <X size={14} />
          </button>
        </div>
      )}

      <div className="flex flex-col gap-2">
        {justCreated && (
          <div className="flex items-center gap-2 px-4 py-2.5 border border-amber-500/40
                          bg-amber-500/10 text-amber-700 text-xs">
            <AlertTriangle size={14} className="shrink-0" />
            <span className="flex-1">{t('vendors.createdHint')}</span>
            <button onClick={() => setJustCreated(null)}
                    className="text-amber-700 hover:opacity-70 cursor-pointer">
              <X size={14} />
            </button>
          </div>
        )}
        {(searched || pick) && listed.length === 0 && (
          <p className="px-1 py-6 text-center text-sm text-text-muted">
            {searched ? t('vendors.searchNone', { q: searched }) : t('vendors.filterNone')}
          </p>
        )}
        {shown.map((v) => (
          <VendorCard
            key={v.id}
            vendor={v}
            siteFilter={filterSite}
            matched={v.matchedTemplates?.length ? new Set(v.matchedTemplates.map((m) => m.id)) : undefined}
            defaultOpen={v.code === justCreated || !!v.matchedTemplates?.length || v.code === pick}
            onDeleted={() => setVendors((prev) => prev.filter((x) => x.id !== v.id))}
            onRenamed={(saved) => setVendors((prev) =>
              prev.map((x) => (x.id === saved.id ? { ...x, name: saved.name } : x)))}
            onSitesChanged={(linked) => setVendors((prev) =>
              prev.map((x) => (x.id === v.id ? { ...x, linkedSites: linked } : x)))}
          />
        ))}

        {pageCount > 1 && (
          <div className="flex items-center justify-between border-t border-border-light pt-3">
            <span className="text-[12px] text-text-muted">
              {t('vendors.pageOf', {
                from: (current - 1) * PER_PAGE + 1,
                to: Math.min(current * PER_PAGE, listed.length),
                total: listed.length,
              })}
            </span>
            <div className="flex items-center gap-1">
              <button
                onClick={() => setPage(current - 1)}
                disabled={current <= 1}
                className="flex items-center gap-1 px-2 py-1 text-[12px] text-text-secondary
                           hover:text-accent disabled:opacity-35 disabled:hover:text-text-secondary
                           disabled:cursor-not-allowed cursor-pointer"
              >
                <ChevronLeft size={14} /> {t('vendors.prevPage')}
              </button>
              <span className="px-2 text-[12px] font-semibold tabular-nums text-text-primary">
                {current} / {pageCount}
              </span>
              <button
                onClick={() => setPage(current + 1)}
                disabled={current >= pageCount}
                className="flex items-center gap-1 px-2 py-1 text-[12px] text-text-secondary
                           hover:text-accent disabled:opacity-35 disabled:hover:text-text-secondary
                           disabled:cursor-not-allowed cursor-pointer"
              >
                {t('vendors.nextPage')} <ChevronRight size={14} />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
