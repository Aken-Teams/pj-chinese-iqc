import { createPortal } from 'react-dom'
import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { useLevelNames } from '@/i18n/levels'
import { applySpecProposal, getSpecProposal, uploadPjSpecs, type PjSpecUploadRow, type SpecProposal } from '@/services/pjSpecs'
import { forgetPatSettings, getProductPat, recalculatePat, savePatSettings, type PatSettings, type ProductPat } from '@/services/pat'
import { CheckCircle2, ChevronDown, ChevronRight, Loader2, Upload, X, AlertTriangle } from 'lucide-react'
import {
  adoptCpSpecs, confirmVba, getCpLibrary, getErpSummary, importErpBom, previewVba,
  type CpLibraryParam, type ErpImportResult, type ErpSummary, type VbaPreviewFile,
} from '@/services/specSources'

/** Shared frame: title, scrolling body, footer. */
function Frame({ title, subtitle, onClose, children, footer, wide }: {
  title: string; subtitle?: string; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean
}) {
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={onClose}>
      <div className={`flex max-h-[88vh] w-full flex-col bg-bg-card shadow-xl ${wide ? 'max-w-[980px]' : 'max-w-[560px]'}`}
           onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3 border-b border-border-light px-5 py-3.5">
          <div>
            <div className="text-[15px] font-semibold text-text-primary">{title}</div>
            {subtitle && <div className="mt-0.5 text-[12px] text-text-muted">{subtitle}</div>}
          </div>
          <button onClick={onClose} className="text-text-muted hover:text-text-primary"><X size={17} /></button>
        </div>
        <div className="flex-1 overflow-auto px-5 py-4">{children}</div>
        {footer && <div className="flex items-center justify-end gap-2 border-t border-border-light px-5 py-2.5">{footer}</div>}
      </div>
    </div>,
    document.body,
  )
}

const btn = 'px-4 py-1.5 text-[13px] font-medium cursor-pointer disabled:cursor-not-allowed disabled:opacity-50'
const primary = `${btn} bg-accent text-white hover:bg-accent/90`
const ghost = `${btn} text-text-secondary hover:text-text-primary`

function ErrorBox({ text }: { text: string }) {
  return <div className="mt-3 bg-badge-fail px-3 py-2 text-[12.5px] font-medium text-error">{text}</div>
}

const fmtLim = (lo: number | null | undefined, hi: number | null | undefined) =>
  lo == null && hi == null ? '—' : `${lo ?? '−∞'} ~ ${hi ?? '∞'}`

// ---------------------------------------------------------------------------
// ERP 用料表

export function ErpImportModal({ onClose, onDone }: { onClose: () => void; onDone?: () => void }) {
  const { t } = useTranslation('settings')
  const [summary, setSummary] = useState<ErpSummary | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<ErpImportResult | null>(null)
  const [error, setError] = useState('')

  useEffect(() => { getErpSummary().then(setSummary).catch(() => setSummary(null)) }, [])

  async function run() {
    if (!file) return
    setBusy(true)
    setError('')
    try {
      setResult(await importErpBom(file))
      onDone?.()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Frame title={t('specSrc.erpTitle')} subtitle={t('specSrc.erpSub')} onClose={() => !busy && onClose()}
           footer={result
             ? <button className={primary} onClick={onClose}>{t('specSrc.done')}</button>
             : <>
                 <button className={ghost} onClick={onClose} disabled={busy}>{t('specSrc.cancel')}</button>
                 <button className={primary} onClick={run} disabled={!file || busy}>
                   {busy && <Loader2 size={13} className="mr-1.5 inline animate-spin" />}{t('specSrc.erpImport')}
                 </button>
               </>}>
      {summary && summary.lines > 0 && !result && (
        <p className="mb-3 text-[12.5px] text-text-muted">
          {t('specSrc.erpCurrent', { chips: summary.chips, lines: summary.lines,
                                     at: summary.importedAt ? summary.importedAt.slice(0, 16).replace('T', ' ') : '—' })}
        </p>
      )}
      {!result ? (
        <>
          <label className="flex cursor-pointer items-center gap-3 border border-dashed border-border-light px-4 py-5 hover:border-accent">
            <Upload size={18} className="text-text-muted" />
            <span className="text-[13px] text-text-secondary">{file ? file.name : t('specSrc.erpPick')}</span>
            <input id="erp-file" type="file" accept=".xlsx,.xlsm" className="hidden"
                   onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
          <p className="mt-2 text-[12px] text-text-muted">{t('specSrc.erpNote')}</p>
          {busy && <p className="mt-2 text-[12px] text-accent">{t('specSrc.erpBusy')}</p>}
        </>
      ) : (
        <div className="flex flex-col gap-3">
          <div className="flex items-center gap-2 text-[14px] font-medium text-success">
            <CheckCircle2 size={18} />{t('specSrc.erpOk')}
          </div>
          <div className="grid grid-cols-3 gap-2">
            {[['specSrc.erpChips', result.chips], ['specSrc.erpLines', result.lines], ['specSrc.erpLinked', result.linked.length]].map(([k, v]) => (
              <div key={k as string} className="border border-border-light px-3 py-2">
                <div className="text-[11px] text-text-muted">{t(k as string)}</div>
                <div className="text-[18px] font-semibold tabular-nums">{v as number}</div>
              </div>
            ))}
          </div>
          {result.linked.length > 0 && (
            <p className="text-[12px] text-text-muted">
              {result.linked.slice(0, 8).map((l) => `${l.product_code} → ${l.wafer_part_no}`).join('、')}
              {result.linked.length > 8 ? ' …' : ''}
            </p>
          )}
        </div>
      )}
      {error && <ErrorBox text={error} />}
    </Frame>
  )
}

// ---------------------------------------------------------------------------
// VBA 規格轉入

const STATUS_TONE: Record<string, string> = {
  new: 'bg-badge-pass text-success', changed: 'bg-badge-warn text-warning', same: 'bg-bg-page text-text-muted',
}

function VbaFileCard({ f, checked, onCheck, code, onCode }: {
  f: VbaPreviewFile; checked: boolean; onCheck: (v: boolean) => void; code: string; onCode: (v: string) => void
}) {
  const { t } = useTranslation('settings')
  const [open, setOpen] = useState(false)
  const needsCode = !f.product_code && f.rules.length > 0
  const usable = f.ready || (needsCode && !!code.trim())
  const quiet = f.up_to_date && !f.problems.length
  const counts = f.rules.reduce((a, r) => ({ ...a, [r.status]: (a[r.status] ?? 0) + 1 }), {} as Record<string, number>)
  return (
    <div className={`border ${usable || quiet ? 'border-border-light' : 'border-warning/40 bg-badge-warn/30'} ${quiet ? 'opacity-70' : ''}`}>
      <div className="flex flex-wrap items-center gap-2 px-3 py-2">
        <input id={`vba-${f.token}`} type="checkbox" checked={checked && usable} disabled={!usable}
               onChange={(e) => onCheck(e.target.checked)} />
        <button onClick={() => setOpen((v) => !v)} className="text-text-muted">
          {open ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
        </button>
        <span className="min-w-0 flex-1 truncate text-[13px] font-medium" title={f.file_name}>{f.file_name}</span>
        <span className="font-mono text-[12px] text-text-secondary">{f.wafer_part_no ?? '—'}</span>
        <span className="text-[12px] text-text-muted">→</span>
        {needsCode ? (
          <input id={`vba-code-${f.token}`} value={code} onChange={(e) => onCode(e.target.value)}
                 placeholder={t('specSrc.vbaCodePlaceholder')}
                 className="w-[150px] border border-warning/60 bg-bg-page px-2 py-0.5 font-mono text-[12px]" />
        ) : (
          <span className="font-mono text-[12.5px] font-semibold">{f.product_code ?? '—'}</span>
        )}
        {f.product_code && !f.product_exists && (
          <span className="bg-bg-page px-1.5 py-0.5 text-[10px] text-text-muted">{t('specSrc.vbaNewProduct')}</span>
        )}
        {f.vendor_code && (
          <span className={`px-1.5 py-0.5 text-[11px] font-semibold ${f.vendor_guessed ? 'bg-badge-warn text-warning' : 'bg-accent/10 text-accent'}`}
                title={f.vendor_guessed ? t('specSrc.vbaVendorGuessed') : undefined}>
            {f.vendor_code}{f.vendor_guessed ? '?' : ''}
          </span>
        )}
        <span className="text-[11.5px] text-text-muted">
          {f.up_to_date
            ? t('specSrc.vbaUpToDate')
            : t('specSrc.vbaCounts', { n: counts.new ?? 0, c: counts.changed ?? 0, s: counts.same ?? 0 })}
        </span>
      </div>
      {f.problems.length > 0 && (
        <div className="flex items-start gap-1.5 px-3 pb-2 text-[12px] text-warning">
          <AlertTriangle size={13} className="mt-0.5 shrink-0" />{f.problems.join('；')}
        </div>
      )}
      {Object.keys(f.settings ?? {}).length > 0 && (
        <div className="px-3 pb-2 text-[12px] text-text-secondary">
          {t('specSrc.vbaSettings')}
          {Object.entries(f.settings ?? {}).map(([k, v]) => (
            <span key={k} className="ml-2 bg-bg-page px-1.5 py-0.5 text-[11px]">
              {t(`specSrc.vbaSetting_${k}`)}{' '}
              {k.endsWith('accept_yield') ? `${(Number(v.after) * 100).toFixed(0)}%` : v.after}
              {v.before !== null && v.before !== undefined && (
                <span className="text-text-muted">
                  {' '}({t('specSrc.vbaWas')} {k.endsWith('accept_yield') ? `${(Number(v.before) * 100).toFixed(0)}%` : v.before})
                </span>
              )}
            </span>
          ))}
        </div>
      )}
      {open && (
        <div className="grid gap-3 border-t border-border-light px-3 py-2.5 md:grid-cols-[1fr_1.6fr]">
          <div>
            <div className="mb-1 text-[11px] font-semibold text-text-muted">{t('specSrc.vbaItems')}</div>
            <table className="w-full text-[12px]">
              <tbody>
                {f.items.map((m, i) => (
                  <tr key={i} className="border-b border-border-light/60">
                    <td className="py-1 pr-2 font-mono">{m.item}</td>
                    <td className="py-1 pr-2 text-text-muted tabular-nums">{m.column ?? ''}</td>
                    <td className={`py-1 font-mono ${m.param ? '' : 'text-warning'}`}>
                      {m.param ?? t('specSrc.vbaUnmapped')}{m.param && !m.sure ? ' ?' : ''}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="overflow-auto">
            <div className="mb-1 text-[11px] font-semibold text-text-muted">{t('specSrc.vbaRules')}</div>
            <table className="w-full text-[12px]">
              <thead>
                <tr className="text-left text-[11px] text-text-muted">
                  {(f.groups ?? []).length > 0 && <th className="pr-2">{t('specSrc.vbaGroup')}</th>}
                  <th className="pr-2">{t('specSrc.vbaParam')}</th><th className="pr-2">{t('specSrc.vbaInner')}</th>
                  <th className="pr-2">{t('specSrc.vbaQc')}</th><th className="pr-2">{t('specSrc.vbaScale')}</th><th />
                </tr>
              </thead>
              <tbody>
                {f.rules.map((r, i) => (
                  <tr key={i} className="border-b border-border-light/60">
                    {(f.groups ?? []).length > 0 && <td className="max-w-[160px] truncate py-1 pr-2" title={r.group ?? ''}>{r.group}</td>}
                    <td className="py-1 pr-2 font-mono">{r.param}</td>
                    <td className="py-1 pr-2 tabular-nums">{fmtLim(r.q2[0], r.q2[1])}</td>
                    <td className="py-1 pr-2 tabular-nums">{fmtLim(r.q3[0], r.q3[1])}</td>
                    <td className="py-1 pr-2 tabular-nums">{r.scale ?? ''}</td>
                    <td className="py-1"><span className={`px-1.5 py-0.5 text-[10px] ${STATUS_TONE[r.status]}`}>{t(`specSrc.st_${r.status}`)}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

export function VbaImportModal({ onClose, onDone }: { onClose: () => void; onDone?: () => void }) {
  const { t } = useTranslation('settings')
  const [files, setFiles] = useState<File[]>([])
  const [preview, setPreview] = useState<VbaPreviewFile[] | null>(null)
  const [picked, setPicked] = useState<Record<string, boolean>>({})
  const [codes, setCodes] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState<string | null>(null)

  async function runPreview() {
    setBusy(true)
    setError('')
    try {
      const rows = await previewVba(files)
      setPreview(rows)
      setPicked(Object.fromEntries(rows.filter((r) => r.token).map((r) => [r.token as string, r.ready])))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const chosen = (preview ?? []).filter((f) => f.token && picked[f.token]
    && (f.ready || (!f.product_code && (codes[f.token] ?? '').trim())))

  async function runConfirm() {
    setBusy(true)
    setError('')
    try {
      const out = await confirmVba(chosen.map((f) => ({
        token: f.token as string, file_name: f.file_name,
        product_code: f.product_code ? null : (codes[f.token as string] ?? '').trim() })))
      const ok = out.results.filter((r) => !r.skipped)
      setDone(t('specSrc.vbaDone', {
        files: ok.length, created: ok.reduce((a, r) => a + (r.created ?? 0), 0),
        updated: ok.reduce((a, r) => a + (r.updated ?? 0), 0), version: out.version }))
      onDone?.()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const readyCount = (preview ?? []).filter((f) => f.ready).length
  return (
    <Frame wide title={t('specSrc.vbaTitle')} subtitle={t('specSrc.vbaSub')} onClose={() => !busy && onClose()}
           footer={done
             ? <button className={primary} onClick={onClose}>{t('specSrc.done')}</button>
             : preview
               ? <>
                   <span className="mr-auto text-[12px] text-text-muted">
                     {t('specSrc.vbaSummary', { total: preview.length, ready: readyCount, chosen: chosen.length })}
                   </span>
                   <button className={ghost} onClick={() => setPreview(null)} disabled={busy}>{t('specSrc.back')}</button>
                   <button className={primary} onClick={runConfirm} disabled={busy || chosen.length === 0}>
                     {busy && <Loader2 size={13} className="mr-1.5 inline animate-spin" />}{t('specSrc.vbaConfirm', { n: chosen.length })}
                   </button>
                 </>
               : <>
                   <button className={ghost} onClick={onClose} disabled={busy}>{t('specSrc.cancel')}</button>
                   <button className={primary} onClick={runPreview} disabled={busy || files.length === 0}>
                     {busy && <Loader2 size={13} className="mr-1.5 inline animate-spin" />}{t('specSrc.vbaPreview')}
                   </button>
                 </>}>
      {done ? (
        <div className="flex items-center gap-2 text-[14px] font-medium text-success"><CheckCircle2 size={18} />{done}</div>
      ) : !preview ? (
        <>
          <label className="flex cursor-pointer items-center gap-3 border border-dashed border-border-light px-4 py-5 hover:border-accent">
            <Upload size={18} className="text-text-muted" />
            <span className="text-[13px] text-text-secondary">
              {files.length ? t('specSrc.vbaPicked', { n: files.length }) : t('specSrc.vbaPick')}
            </span>
            <input id="vba-files" type="file" accept=".xlsm,.xlsx" multiple className="hidden"
                   onChange={(e) => setFiles(Array.from(e.target.files ?? []))} />
          </label>
          <p className="mt-2 text-[12px] leading-relaxed text-text-muted">{t('specSrc.vbaNote')}</p>
        </>
      ) : (
        <div className="flex flex-col gap-2">
          {preview.map((f, i) => (
            <VbaFileCard key={f.token ?? i} f={f}
                         checked={!!(f.token && picked[f.token])}
                         onCheck={(v) => f.token && setPicked((p) => ({ ...p, [f.token as string]: v }))}
                         code={(f.token && codes[f.token]) || ''}
                         onCode={(v) => {
                           if (!f.token) return
                           setCodes((c) => ({ ...c, [f.token as string]: v }))
                           setPicked((p) => ({ ...p, [f.token as string]: true }))
                         }} />
          ))}
        </div>
      )}
      {error && <ErrorBox text={error} />}
    </Frame>
  )
}

// ---------------------------------------------------------------------------
// CP 規格庫

export function CpLibraryModal({ productId, label, onClose, onDone }: {
  productId: number; label: string; onClose: () => void; onDone?: () => void
}) {
  const { t } = useTranslation('settings')
  const [params, setParams] = useState<CpLibraryParam[] | null>(null)
  const [choice, setChoice] = useState<Record<string, number>>({})
  const [take, setTake] = useState<Record<string, boolean>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    getCpLibrary(productId)
      .then((r) => {
        setParams(r.params)
        // Most lots first; take the ones not yet adopted.
        setChoice(Object.fromEntries(r.params.map((p) => [p.param, 0])))
        setTake(Object.fromEntries(r.params.map((p) => [p.param, !p.adopted && !p.conflict])))
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
  }, [productId])

  const items = (params ?? []).filter((p) => take[p.param]).map((p) => {
    const v = p.variants[choice[p.param] ?? 0]
    return { param: p.param, lower: v.lower, upper: v.upper }
  })

  async function run() {
    setBusy(true)
    setError('')
    try {
      await adoptCpSpecs(productId, items)
      onDone?.()
      onClose()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Frame wide title={t('specSrc.cpTitle', { name: label })} subtitle={t('specSrc.cpSub')} onClose={() => !busy && onClose()}
           footer={<>
             <button className={ghost} onClick={onClose} disabled={busy}>{t('specSrc.cancel')}</button>
             <button className={primary} onClick={run} disabled={busy || items.length === 0}>
               {busy && <Loader2 size={13} className="mr-1.5 inline animate-spin" />}{t('specSrc.cpAdopt', { n: items.length })}
             </button>
           </>}>
      {!params ? (
        error ? null : <Loader2 size={16} className="animate-spin text-text-muted" />
      ) : params.length === 0 ? (
        <p className="text-[13px] text-text-muted">{t('specSrc.cpEmpty')}</p>
      ) : (
        <table className="w-full text-[12.5px]">
          <thead>
            <tr className="border-b-2 border-border-light text-left text-[11px] text-text-muted">
              <th className="w-8 py-1.5" /><th className="py-1.5 pr-2">{t('specSrc.vbaParam')}</th>
              <th className="py-1.5 pr-2">{t('specSrc.cpVariants')}</th><th className="py-1.5">{t('specSrc.cpCurrent')}</th>
            </tr>
          </thead>
          <tbody>
            {params.map((p) => (
              <tr key={p.param} className="border-b border-border-light align-top">
                <td className="py-1.5">
                  <input id={`cp-${p.param}`} type="checkbox" checked={!!take[p.param]}
                         onChange={(e) => setTake((x) => ({ ...x, [p.param]: e.target.checked }))} />
                </td>
                <td className="py-1.5 pr-2 font-mono">
                  {p.param}
                  {p.conflict && <span className="ml-1.5 bg-badge-warn px-1 text-[10px] text-warning">{t('specSrc.cpConflict')}</span>}
                </td>
                <td className="py-1.5 pr-2">
                  <div className="flex flex-col gap-0.5">
                    {p.variants.map((v, i) => (
                      <label key={i} className="flex cursor-pointer items-center gap-1.5">
                        <input type="radio" name={`cpv-${p.param}`} checked={(choice[p.param] ?? 0) === i}
                               onChange={() => { setChoice((c) => ({ ...c, [p.param]: i })); setTake((x) => ({ ...x, [p.param]: true })) }} />
                        <span className="tabular-nums">{fmtLim(v.lower, v.upper)} {v.unit ?? ''}</span>
                        <span className="text-[11px] text-text-muted">
                          {t('specSrc.cpLots', { n: v.lots, lot: v.latest_lot ?? '—' })}
                        </span>
                      </label>
                    ))}
                  </div>
                </td>
                <td className="py-1.5 tabular-nums text-text-secondary">
                  {p.current ? fmtLim(p.current[0], p.current[1]) : '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {error && <ErrorBox text={error} />}
    </Frame>
  )
}

/**
 * 強茂 PAT 管制值 for one 型號: the site's settings, how far the next
 * calculation is, and every version with its limits, SYL and SBL.
 */
export function PatModal({ productId, label, site, onClose }: {
  productId: number; label: string; site: string; onClose: () => void
}) {
  const { t } = useTranslation('settings')
  const [data, setData] = useState<ProductPat | null>(null)
  const [form, setForm] = useState<PatSettings | null>(null)
  const [open, setOpen] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const load = () => getProductPat(productId)
    .then((d) => { setData(d); setForm(d.settings); setOpen(d.versions[0]?.version ?? null) })
    .catch((e) => setError(e instanceof Error ? e.message : String(e)))
  useEffect(() => { void load() }, [productId]) // eslint-disable-line react-hooks/exhaustive-deps

  async function save() {
    if (!form) return
    setBusy(true); setError('')
    try {
      await savePatSettings({ site, enabled: form.enabled, minLots: form.minLots, minWafers: form.minWafers,
                              patSigma: form.patSigma, limitSigma: form.limitSigma })
      forgetPatSettings()
      await load()
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) } finally { setBusy(false) }
  }
  async function recalc() {
    setBusy(true); setError('')
    try { await recalculatePat(productId); await load() } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally { setBusy(false) }
  }
  const num = (v: number) => (Math.abs(v) >= 1e4 || (v !== 0 && Math.abs(v) < 1e-3) ? v.toExponential(3) : v.toFixed(4))
  const pct = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? '—' : `${(v * 100).toFixed(d)}%`)
  const field = 'w-16 border border-border-light bg-white px-1.5 py-0.5 text-[12px]'

  return (
    <Frame wide title={t('pat.title', { name: label })} subtitle={t('pat.sub')} onClose={() => !busy && onClose()}
           footer={<button className={ghost} onClick={onClose} disabled={busy}>{t('specSrc.cancel')}</button>}>
      {!data || !form ? (error ? null : <Loader2 size={16} className="animate-spin text-text-muted" />) : (
        <div className="flex flex-col gap-4 text-[12.5px]">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border border-border-light bg-bg-page px-3 py-2">
            <label className="flex items-center gap-1.5 font-semibold">
              <input type="checkbox" checked={form.enabled} onChange={(e) => setForm({ ...form, enabled: e.target.checked })} />
              {t('pat.enabled')}
            </label>
            <span>{t('pat.every')}
              <input className={`${field} mx-1`} type="number" value={form.minLots}
                     onChange={(e) => setForm({ ...form, minLots: Number(e.target.value) })} />{t('pat.lots')}
              <input className={`${field} mx-1`} type="number" value={form.minWafers}
                     onChange={(e) => setForm({ ...form, minWafers: Number(e.target.value) })} />{t('pat.wafers')}
            </span>
            <span>PAT ±<input className={`${field} mx-1`} type="number" step="0.5" value={form.patSigma}
                     onChange={(e) => setForm({ ...form, patSigma: Number(e.target.value) })} />σ</span>
            <span>SYL / SBL<input className={`${field} mx-1`} type="number" step="0.5" value={form.limitSigma}
                     onChange={(e) => setForm({ ...form, limitSigma: Number(e.target.value) })} />σ</span>
            <button className={primary} onClick={save} disabled={busy}>{t('pat.save')}</button>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <span>{t('pat.pending', { lots: data.pending.lots, wafers: data.pending.wafers,
                                      needLots: data.settings.minLots, needWafers: data.settings.minWafers })}</span>
            <button className={ghost} onClick={recalc} disabled={busy || data.pending.lots === 0}
                    title={t('pat.recalcHint')}>
              {busy && <Loader2 size={13} className="mr-1.5 inline animate-spin" />}{t('pat.recalc')}
            </button>
          </div>
          {data.versions.length === 0 ? (
            <p className="text-text-muted">{t('pat.none')}</p>
          ) : data.versions.map((v) => (
            <div key={v.id} className="border border-border-light">
              <button type="button" onClick={() => setOpen(open === v.version ? null : v.version)}
                      className="flex w-full flex-wrap items-center gap-3 px-3 py-2 text-left hover:bg-bg-page">
                {open === v.version ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                <b>V{v.version}</b>
                <span className="text-text-secondary">{(v.calculatedAt ?? '').replace('T', ' ').slice(0, 16)}</span>
                <span className="text-text-secondary">{t('pat.basis', { lots: v.lots, wafers: v.wafers })}</span>
                <span className="text-text-muted">{v.trigger === 'manual' ? t('pat.manual') : t('pat.auto')}</span>
                <span className="ml-auto">SYL <b>{pct(v.syl)}</b></span>
              </button>
              {open === v.version && (
                <div className="grid gap-4 border-t border-border-light px-3 py-2.5 md:grid-cols-[1.6fr_1fr]">
                  <table className="w-full">
                    <thead><tr className="text-left text-[11px] text-text-muted">
                      <th className="py-1">{t('specSrc.vbaParam')}</th><th>{t('pat.category')}</th>
                      <th className="text-right">PAT {t('pat.lower')}</th><th className="text-right">PAT {t('pat.upper')}</th>
                      <th className="text-right">n</th>
                    </tr></thead>
                    <tbody>
                      {Object.entries(v.limits).map(([p, l]) => (
                        <tr key={p} className="border-t border-border-light tabular-nums">
                          <td className="py-1 font-mono">{p}</td><td>{l.category}</td>
                          <td className="text-right">{num(l.lower)}</td><td className="text-right">{num(l.upper)}</td>
                          <td className="text-right text-text-muted">{l.n}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <div className="flex flex-col gap-2">
                    <table>
                      <thead><tr className="text-left text-[11px] text-text-muted"><th className="py-1">SBL</th><th className="text-right" /></tr></thead>
                      <tbody>
                        {Object.entries(v.sbl).map(([c, x]) => (
                          <tr key={c} className="border-t border-border-light"><td className="py-1">{c}</td>
                            <td className="text-right tabular-nums">{pct(x, 3)}</td></tr>
                        ))}
                      </tbody>
                    </table>
                    <div className="text-[11px] text-text-muted">
                      {t('pat.lotsUsed')}{(v.lotCodes ?? []).join('、')}
                    </div>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {error && <ErrorBox text={error} />}
    </Frame>
  )
}

// ---------------------------------------------------------------------------
// PJ Type 測規 PDF
// ---------------------------------------------------------------------------

/** Upload 測規 PDFs into the 測規庫. */
export function PjSpecUploadModal({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation('settings')
  const [files, setFiles] = useState<File[]>([])
  const [rows, setRows] = useState<PjSpecUploadRow[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function run() {
    setBusy(true); setError('')
    try { setRows(await uploadPjSpecs(files)) } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally { setBusy(false) }
  }
  return (
    <Frame title={t('pjSpec.uploadTitle')} subtitle={t('pjSpec.uploadSub')} onClose={() => !busy && onClose()} wide
           footer={<>
             <button className={ghost} onClick={onClose} disabled={busy}>{rows ? t('pjSpec.close') : t('specSrc.cancel')}</button>
             {!rows && (
               <button className={primary} onClick={run} disabled={busy || !files.length}>
                 {busy && <Loader2 size={13} className="mr-1.5 inline animate-spin" />}{t('pjSpec.upload', { n: files.length })}
               </button>
             )}
           </>}>
      {!rows ? (
        <label className="flex cursor-pointer flex-col items-center gap-2 border-2 border-dashed border-border-light py-8 text-[13px] text-text-secondary hover:border-accent">
          <Upload size={22} />
          {files.length ? files.map((f) => f.name).join('、') : t('pjSpec.pick')}
          <input id="pj-spec-files" type="file" accept=".pdf" multiple className="hidden"
                 onChange={(e) => setFiles(Array.from(e.target.files ?? []))} />
        </label>
      ) : (
        <table className="w-full text-[12.5px]">
          <thead><tr className="border-b-2 border-border-light text-left text-[11px] text-text-muted">
            <th className="py-1.5 pr-2">{t('pjSpec.file')}</th><th className="pr-2">{t('pjSpec.docNo')}</th>
            <th className="pr-2">PJ Type</th><th className="pr-2">{t('pjSpec.package')}</th>
            <th className="pr-2">{t('pjSpec.items')}</th><th>{t('pjSpec.erp')}</th>
          </tr></thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} className="border-b border-border-light">
                <td className="max-w-[260px] truncate py-1.5 pr-2" title={r.fileName}>{r.fileName}</td>
                {r.error ? <td colSpan={5} className="text-error">{r.error}</td> : (<>
                  <td className="pr-2 font-mono">{r.docNo}{r.revision ? ` rev ${r.revision}` : ''}{r.section ? ` · ${r.section}` : ''}</td>
                  <td className="pr-2">{r.pjType}</td><td className="pr-2">{r.package}</td>
                  <td className="pr-2">{r.items}</td>
                  <td className={r.erpTypes ? '' : 'text-warning'}>{r.erpTypes ? t('pjSpec.erpLinked', { n: r.erpTypes }) : t('pjSpec.erpNone')}</td>
                </>)}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {error && <ErrorBox text={error} />}
    </Frame>
  )
}

/**
 * Review the rules proposed from the 測規 of a chip's finished products:
 * set each PJ Type's 封裝阻抗, check the groups, confirm.
 */
export function SpecProposalModal({ productId, label, onClose, onDone }: {
  productId: number; label: string; onClose: () => void; onDone?: () => void
}) {
  const { t } = useTranslation('settings')
  const L = useLevelNames()
  const [prop, setProp] = useState<SpecProposal | null>(null)
  const [imp, setImp] = useState<Record<string, number>>({})
  const [skip, setSkip] = useState<Record<string, boolean>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState('')

  const load = (impedance?: Record<string, number>) => {
    setBusy(true); setError('')
    getSpecProposal(productId, impedance)
      .then((p) => { setProp(p); setImp(p.impedance) })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setBusy(false))
  }
  useEffect(() => { load() }, [productId]) // eslint-disable-line react-hooks/exhaustive-deps

  const chosen = (prop?.groups ?? []).filter((g) => !skip[g.name] && g.rules.length)
  async function apply() {
    setBusy(true); setError('')
    try {
      const r = await applySpecProposal(productId, imp, chosen.map((g) => ({
        name: g.name, pjTypes: g.pjTypes,
        rules: g.rules.map((x) => ({ param: x.param, q2: x.q2, q3: x.q3, scale: x.scale })),
      })))
      setDone(t('pjSpec.applied', { v: r.version, c: r.created, u: r.updated }))
      onDone?.()
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) } finally { setBusy(false) }
  }
  const rng = (r: (number | null)[]) => fmtLim(r[0], r[1])

  return (
    <Frame wide title={t('pjSpec.proposalTitle', { name: label })} subtitle={t('pjSpec.proposalSub')}
           onClose={() => !busy && onClose()}
           footer={<>
             <button className={ghost} onClick={onClose} disabled={busy}>{done ? t('pjSpec.close') : t('specSrc.cancel')}</button>
             {!done && (
               <button className={primary} onClick={apply} disabled={busy || !chosen.length}>
                 {busy && <Loader2 size={13} className="mr-1.5 inline animate-spin" />}{t('pjSpec.apply', { n: chosen.length })}
               </button>
             )}
           </>}>
      {!prop ? (error ? null : <Loader2 size={16} className="animate-spin text-text-muted" />) : (
        <div className="flex flex-col gap-4 text-[12.5px]">
          {done && <div className="bg-badge-pass px-3 py-2 text-success">{done}</div>}
          <div>
            <div className="mb-1 font-semibold">{t('pjSpec.impedance')}</div>
            <div className="flex flex-wrap gap-x-4 gap-y-1.5">
              {Object.keys(prop.packages).filter((pj) => pj in prop.impedance).map((pj) => (
                <label key={pj} className="flex items-center gap-1.5">
                  <span>{pj}</span><span className="text-text-muted">{prop.packages[pj]}</span>
                  <input type="number" value={imp[pj] ?? 0} step="1"
                         onChange={(e) => setImp({ ...imp, [pj]: Number(e.target.value) })}
                         className="w-16 border border-border-light bg-white px-1.5 py-0.5 text-right" />
                  <span className="text-text-muted">mΩ</span>
                </label>
              ))}
              <button className={ghost} onClick={() => load(imp)} disabled={busy}>{t('pjSpec.recalc')}</button>
            </div>
          </div>
          {prop.cpTests.length === 0 && <div className="bg-badge-warn px-3 py-2 text-warning">{t('pjSpec.noCpTests')}</div>}
          {prop.groups.map((g) => (
            <div key={g.name} className="border border-border-light">
              <label className="flex items-start gap-2 bg-bg-page px-3 py-2">
                <input type="checkbox" className="mt-0.5" checked={!skip[g.name] && g.rules.length > 0}
                       disabled={!g.rules.length}
                       onChange={(e) => setSkip({ ...skip, [g.name]: !e.target.checked })} />
                <span>
                  <b>{g.pjTypes.join('、')}</b>
                  <span className="ml-2 text-[11px] text-text-muted">{t('pjSpec.parts', { n: g.parts.length })}</span>
                </span>
              </label>
              {g.rules.length === 0 ? <p className="px-3 py-2 text-text-muted">{t('pjSpec.noMatch')}</p> : (
                <table className="w-full">
                  <thead><tr className="text-left text-[11px] text-text-muted">
                    <th className="px-3 py-1">{t('pjSpec.cpTest')}</th><th className="pr-2">{t('pjSpec.specItem')}</th>
                    <th className="pr-2">{L.tmtt}</th><th className="pr-2">{L.special}</th>
                    <th className="pr-2">{t('pjSpec.unit')}</th><th className="pr-2">{t('specSrc.vbaScale')}</th>
                  </tr></thead>
                  <tbody>
                    {g.rules.map((r) => (
                      <tr key={r.param} className="border-t border-border-light tabular-nums">
                        <td className="px-3 py-1 font-mono">{r.param}</td>
                        <td className="pr-2 text-text-secondary">{r.item}</td>
                        <td className="pr-2">{rng(r.q2)}</td><td className="pr-2">{rng(r.q3)}</td>
                        <td className="pr-2">{r.unit}</td><td className="pr-2">{r.scale ? `×${r.scale}` : ''}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          ))}
          {prop.missing.length > 0 && (
            <div className="bg-badge-warn px-3 py-2 text-warning">
              {t('pjSpec.missing')}{prop.missing.map((m) => `${m.pjType}${m.docNos.length ? `（${m.docNos.join('、')}）` : ''}`).join('、')}
            </div>
          )}
          {prop.unmatched.length > 0 && (
            <details className="text-text-secondary">
              <summary className="cursor-pointer">{t('pjSpec.unmatched', { n: prop.unmatched.length })}</summary>
              <div className="mt-1 text-[12px]">{prop.unmatched.map((u) => `${u.pjType}：${u.item}`).join('；')}</div>
            </details>
          )}
        </div>
      )}
      {error && <ErrorBox text={error} />}
    </Frame>
  )
}
