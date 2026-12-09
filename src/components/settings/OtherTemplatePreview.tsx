import { createPortal } from 'react-dom'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Loader2, X } from 'lucide-react'
import { siteLabel, siteTone } from '@/config/sites'
import {
  previewOtherSiteTemplate, type OtherTemplatePreview, type VendorFormat,
} from '@/services/vendors'

/**
 * Another 廠區' template, opened to look at before copying it.
 *
 * Everything it is set to, the top of its newest sample with the rows it uses
 * marked, and what it reads from that sample - wafers, tests, lot, 型號. View
 * only: there is no save, no edit, and the sample cannot be downloaded from
 * here. Copying is the one action, and it leaves the original alone.
 */
export default function OtherTemplatePreviewModal({ vendorId, fmtId, onCopy, onClose }: {
  vendorId: number
  fmtId: number
  onCopy: () => void
  onClose: () => void
}) {
  const { t } = useTranslation('settings')
  const [data, setData] = useState<OtherTemplatePreview | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    previewOtherSiteTemplate(vendorId, fmtId).then(setData)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
  }, [vendorId, fmtId])

  const f = data?.format
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-6" onClick={onClose}>
      <div className="flex max-h-[90vh] w-full max-w-[1200px] flex-col bg-bg-card shadow-xl"
           onClick={(e) => e.stopPropagation()} data-testid="other-template-preview">
        <div className="flex items-center gap-3 border-b border-border-light px-5 py-3.5">
          <span className="font-heading text-[13px] font-bold">{t('vendors.pvTitle')}</span>
          {f && <span className="truncate text-[13px] text-text-secondary">{f.format_name}</span>}
          {f?.domain && (
            <span className={`shrink-0 px-1.5 py-0.5 text-[11px] font-semibold ${siteTone(f.domain)}`}>
              {siteLabel(f.domain)}
            </span>
          )}
          <span className="ml-auto shrink-0 text-[11.5px] text-text-muted">{t('vendors.pvReadOnly')}</span>
          <button onClick={onClose} className="shrink-0 text-text-muted hover:text-text-primary"><X size={17} /></button>
        </div>

        {!data && !error && <div className="p-8"><Loader2 size={18} className="animate-spin text-text-muted" /></div>}
        {error && <div className="m-5 bg-badge-fail px-3 py-2 text-[13px] text-error">{error}</div>}

        {data && f && (
          <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-auto p-5 lg:flex-row">
            <div className="flex w-full shrink-0 flex-col gap-4 lg:w-[340px]">
              <Section title={t('vendors.pvReads')}>
                {data.reads ? (
                  <dl className="grid grid-cols-[88px_1fr] gap-x-3 gap-y-1.5 text-[12.5px]">
                    <dt className="text-text-muted">{t('vendors.pvSample')}</dt><dd className="break-all">{data.sample}</dd>
                    <dt className="text-text-muted">{t('vendors.pvWafers')}</dt>
                    <dd>{data.reads.wafers ?? '-'}{data.reads.waferIds.length > 0 && (
                      <span className={`ml-1 px-1 ${ID_TONE.wafer.bg} ${ID_TONE.wafer.text}`}>
                        {data.reads.waferIds.slice(0, 8).join('、')}{data.reads.waferIds.length > 8 ? '…' : ''}
                      </span>)}</dd>
                    <dt className="text-text-muted">{t('vendors.pvRows')}</dt><dd>{data.reads.rows ?? '-'}</dd>
                    <dt className="text-text-muted">{t('vendors.pvLot')}</dt>
                    <dd>{data.reads.lot ? <span className={`px-1 ${ID_TONE.lot.bg} ${ID_TONE.lot.text}`}>{data.reads.lot}</span> : '-'}</dd>
                    <dt className="text-text-muted">{t('vendors.pvProduct')}</dt>
                    <dd>{data.reads.product ? <span className={`px-1 ${ID_TONE.product.bg} ${ID_TONE.product.text}`}>{data.reads.product}</span> : '-'}</dd>
                    <dt className="text-text-muted">{t('vendors.pvTests', { count: data.reads.params.length })}</dt>
                    <dd className="flex flex-wrap gap-1">
                      {data.reads.params.map((p) => (
                        <span key={p} className="border border-accent/30 bg-accent/5 px-1.5 py-0.5 text-[11px] text-accent">{p}</span>
                      ))}
                    </dd>
                  </dl>
                ) : (
                  <p className="text-[12.5px] text-text-muted">{t('vendors.pvNoSample')}</p>
                )}
              </Section>
              <Section title={t('vendors.pvSettings')}>
                <Settings f={f} />
              </Section>
            </div>

            <div className="min-w-0 flex-1">
              <Section title={t('vendors.pvGrid')}>
                {data.grid ? <Grid grid={data.grid} f={f} /> : (
                  <p className="text-[12.5px] text-text-muted">{t('vendors.pvNoSample')}</p>
                )}
                <Legend />
              </Section>
            </div>
          </div>
        )}

        <div className="flex items-center justify-end gap-2 border-t border-border-light px-5 py-2.5">
          <span className="mr-auto text-[11.5px] text-text-muted">{t('vendors.otherHint')}</span>
          <button onClick={onClose} className="px-3 py-1.5 text-[13px] text-text-secondary hover:text-text-primary">
            {t('vendors.pvClose')}
          </button>
          <button onClick={onCopy} disabled={!data}
                  className="bg-accent px-4 py-1.5 text-[12.5px] font-semibold text-white hover:bg-accent/90 disabled:opacity-50">
            {t('vendors.copyToMine')}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-2">
      <div className="text-[11px] font-bold uppercase tracking-[1px] text-text-muted">{title}</div>
      {children}
    </div>
  )
}

const colName = (c: number) => {
  let s = ''
  for (let n = c; n > 0; n = Math.floor((n - 1) / 26)) s = String.fromCharCode(65 + ((n - 1) % 26)) + s
  return s
}

function rowRole(r: number, f: VendorFormat): string | null {
  if (r === f.header_row) return 'header'
  if (r === f.upper_limit_row || r === f.lower_limit_row) return 'limit'
  if (r === f.unit_row) return 'unit'
  if (r >= f.data_start_row) return 'data'
  return null
}

const ROW_TONE: Record<string, string> = {
  header: 'bg-[#E3EDF2]', limit: 'bg-amber-100', unit: 'bg-[#EFEDE8]', data: 'bg-emerald-50',
}

// Where the lot, 型號, wafer and bin come from: the same colour on the left
// (setting and value read) as on the cell or column in the sample.
const ID_TONE = {
  lot: { bg: 'bg-violet-100', text: 'text-violet-700', ring: 'outline outline-2 -outline-offset-2 outline-violet-500' },
  product: { bg: 'bg-pink-100', text: 'text-pink-700', ring: 'outline outline-2 -outline-offset-2 outline-pink-500' },
  wafer: { bg: 'bg-sky-100', text: 'text-sky-700', ring: 'outline outline-2 -outline-offset-2 outline-sky-500' },
  bin: { bg: 'bg-teal-100', text: 'text-teal-700', ring: 'outline outline-2 -outline-offset-2 outline-teal-500' },
} as const
type IdKind = keyof typeof ID_TONE

/** "8,3" -> row 8, column 3. A cell on another sheet ("Summary!A5") is not on this grid. */
function cellAt(ref?: string | null): [number, number] | null {
  const m = /^\s*(\d+)\s*,\s*(\d+)\s*$/.exec(ref ?? '')
  return m ? [Number(m[1]), Number(m[2])] : null
}

function idMarks(f: VendorFormat) {
  const cells = new Map<string, IdKind>()
  const cols = new Map<number, IdKind>()
  const put = (kind: IdKind, cell?: string | null, col?: number | null) => {
    const at = cellAt(cell)
    if (at) cells.set(at.join(','), kind)
    if (col) cols.set(col, kind)
  }
  put('lot', f.lot_id_cell, f.lot_id_col)
  put('product', f.product_id_cell, f.product_id_col)
  put('wafer', f.wafer_id_cell, f.wafer_id_col)
  if (!f.pass_rule || f.pass_rule === 'bin1') put('bin', null, f.bin_col)
  else put('bin', null, f.pass_col ?? f.bin_col)
  return { cells, cols }
}

// The grid's tints are kept light so the values stay readable; the swatch
// beside a setting is small, so it carries a stronger border of the same hue.
const SWATCH_EDGE: Record<string, string> = {
  [ROW_TONE.header]: 'border-[#7FA3B5]', [ROW_TONE.data]: 'border-emerald-400',
  [ROW_TONE.limit]: 'border-amber-400', [ROW_TONE.unit]: 'border-stone-400',
  [ID_TONE.lot.bg]: 'border-violet-500', [ID_TONE.product.bg]: 'border-pink-500',
  [ID_TONE.wafer.bg]: 'border-sky-500', [ID_TONE.bin.bg]: 'border-teal-500', 'bg-accent': 'border-accent',
}

function Swatch({ tone }: { tone: string }) {
  return <span className={`mr-1.5 inline-block h-3 w-3 shrink-0 border-2 align-middle ${tone} ${SWATCH_EDGE[tone] ?? 'border-border-light'}`} />
}

function Grid({ grid, f }: { grid: NonNullable<OtherTemplatePreview['grid']>; f: VendorFormat }) {
  const params = new Set(f.param_cols ?? [])
  const firstParam = f.electrical_start_col
  const isParam = (c: number) => (params.size ? params.has(c) : c >= firstParam)
  const nCols = Math.max(...grid.rows.map((r) => r.length), 0)
  const marks = idMarks(f)
  return (
    <div className="max-h-[60vh] overflow-auto border border-border-light">
      <table className="border-collapse text-[11.5px]">
        <thead className="sticky top-0 bg-bg-page">
          <tr>
            <th className="w-9 border border-border-light px-1 text-text-muted" />
            {Array.from({ length: nCols }, (_, i) => (
              <th key={i} className={`border border-border-light px-2 font-normal ${
                marks.cols.has(i + 1) ? `${ID_TONE[marks.cols.get(i + 1)!].bg} ${ID_TONE[marks.cols.get(i + 1)!].text} font-semibold`
                  : isParam(i + 1) ? 'text-accent font-semibold' : 'text-text-muted'}`}>
                {colName(i + 1)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {grid.rows.map((row, ri) => {
            const role = rowRole(ri + 1, f)
            return (
              <tr key={ri} className={role ? ROW_TONE[role] : undefined}>
                <td className="border border-border-light px-1 text-right text-text-muted">{ri + 1}</td>
                {Array.from({ length: nCols }, (_, ci) => {
                  const id = marks.cells.get(`${ri + 1},${ci + 1}`)
                  return (
                    <td key={ci} className={`max-w-[160px] truncate whitespace-nowrap border border-border-light px-2 py-0.5 ${
                      id ? `${ID_TONE[id].bg} ${ID_TONE[id].ring} font-semibold` : ''}`}>
                      {row[ci] ?? ''}
                    </td>
                  )
                })}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Legend() {
  const { t } = useTranslation('settings')
  return (
    <div className="flex flex-wrap gap-3 text-[11px] text-text-muted">
      {(['header', 'limit', 'unit', 'data'] as const).map((k) => (
        <span key={k} className="flex items-center gap-1">
          <Swatch tone={ROW_TONE[k]} />
          {t(`vendors.pvRole_${k}`)}
        </span>
      ))}
      {(['lot', 'product', 'wafer', 'bin'] as const).map((k) => (
        <span key={k} className="flex items-center gap-1">
          <Swatch tone={ID_TONE[k].bg} />
          {t(`vendors.pvRole_${k}`)}
        </span>
      ))}
      <span className="font-semibold text-accent">{t('vendors.pvRole_param')}</span>
    </div>
  )
}

function Settings({ f }: { f: VendorFormat }) {
  const { t } = useTranslation('settings')
  const cols = f.param_cols?.length
    ? f.param_cols.map(colName).join('、')
    : t('vendors.pvFromCol', { col: colName(f.electrical_start_col) })
  const src = (cell?: string | null, col?: number | null, label?: string | null, pattern?: string | null,
               file?: string | null) =>
    [cell && t('vendors.pvCell', { cell }), col && t('vendors.pvCol', { col: colName(col) }),
     label && t('vendors.pvLabel', { label }), file && t('vendors.pvFile', { pattern: file }),
     pattern && t('vendors.pvPattern', { pattern })].filter(Boolean).join('，') || '-'
  const rows: [string, string, string | null][] = [
    [t('vendors.pvHeaderRow'), String(f.header_row), ROW_TONE.header],
    [t('vendors.pvDataRow'), String(f.data_start_row), ROW_TONE.data],
    [t('vendors.pvLimitRows'), [f.upper_limit_row, f.lower_limit_row].map((x) => x ?? '-').join(' / '), ROW_TONE.limit],
    [t('vendors.pvUnitRow'), String(f.unit_row ?? '-'), f.unit_row ? ROW_TONE.unit : null],
    [t('vendors.pvParamCols'), cols, 'bg-accent'],
    [t('vendors.pvWaferSrc'), `${f.wafer_id_source ?? '-'}：${src(f.wafer_id_cell, f.wafer_id_col, f.wafer_id_label, f.wafer_id_pattern)}`, ID_TONE.wafer.bg],
    [t('vendors.pvLotSrc'), src(f.lot_id_cell, f.lot_id_col, f.lot_id_label, f.lot_id_pattern, f.lot_id_filename_pattern), ID_TONE.lot.bg],
    [t('vendors.pvProductSrc'), src(f.product_id_cell, f.product_id_col, f.product_id_label, f.product_id_pattern, f.product_id_filename_pattern), ID_TONE.product.bg],
    [t('vendors.pvPass'), f.pass_rule ? `${f.pass_rule} ${f.pass_value ?? ''}` : t('vendors.pvBin1', { col: colName(f.bin_col) }), ID_TONE.bin.bg],
    [t('vendors.pvSheet'), f.sheet_selector || '-', null],
  ]
  return (
    <dl className="grid grid-cols-[100px_1fr] gap-x-3 gap-y-1.5 text-[12.5px]">
      {rows.map(([k, v, tone]) => (
        <div key={k} className="contents">
          <dt className="flex items-center text-text-muted">{tone ? <Swatch tone={tone} /> : <span className="mr-1.5 inline-block w-2.5" />}{k}</dt>
          <dd className="break-all">{v}</dd>
        </div>
      ))}
    </dl>
  )
}
