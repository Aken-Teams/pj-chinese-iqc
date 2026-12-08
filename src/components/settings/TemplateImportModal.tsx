import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { AlertTriangle, CheckCircle, ChevronRight, Loader2, X } from 'lucide-react'
import {
  confirmTemplateImport, listTemplateSamples, previewTemplateImport,
  type TemplateImportPreview, type TemplateImportResult, type TemplateImportRow,
  type TemplateSample,
} from '@/services/rules'
import { siteLabel } from '@/config/sites'
import SearchSelect from '@/components/ui/SearchSelect'
import { getProducts, type Product } from '@/services/vendors'

/**
 * Bring a CP file's own limits into 審核規則, read through this template.
 *
 * 徐州 set up vendors and templates and then did not know which rules to
 * write; the numbers were already in the files they had uploaded. This reads
 * them out — the file's own spec rows, under the 型號 the file names — and
 * shows what would change before anything does.
 *
 * The file is one the template already holds. Nothing is uploaded here: CP
 * files come in through the template wizard, the one place a file is checked
 * against the layout, so a near-miss format cannot slip in and import the
 * wrong numbers under the wrong names.
 *
 * Where the limits will land is spelled out in full — vendor, the 型號's name
 * as 審核規則 shows it, its code, its site — because 型號 can now be renamed
 * and "4845" alone is no longer what anyone sees on that page.
 */
export default function TemplateImportModal({
  formatId, formatName, initialSampleId, justSaved = false, onClose,
}: {
  formatId: number
  formatName: string
  /** Open straight on this sample — the file a template was just saved with. */
  initialSampleId?: number
  /** Asked right after saving: closing means "not now", not "go back". */
  justSaved?: boolean
  onClose: () => void
}) {
  const { t } = useTranslation('settings')
  const navigate = useNavigate()

  const [samples, setSamples] = useState<TemplateSample[] | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [preview, setPreview] = useState<TemplateImportPreview | null>(null)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [saving, setSaving] = useState(false)
  const [done, setDone] = useState<TemplateImportResult | null>(null)
  // For a file that names no 型號 (广闳): which one the limits go to. The
  // vendor's products in the template's site, or a new code.
  const [chosen, setChosen] = useState('')
  const [products, setProducts] = useState<Product[]>([])
  const asking = !!preview?.needs_product
  useEffect(() => {
    if (!asking || !preview?.domain) return
    let stale = false
    getProducts(preview.domain)
      .then((list) => { if (!stale) setProducts(list.filter((p) => p.vendor_code === preview.vendor_code)) })
      .catch(() => { if (!stale) setProducts([]) })
    return () => { stale = true }
  }, [asking, preview?.domain, preview?.vendor_code])

  useEffect(() => {
    if (initialSampleId) {
      void load(initialSampleId)
      return
    }
    let stale = false
    listTemplateSamples(formatId)
      .then((s) => { if (!stale) setSamples(s) })
      .catch((e) => {
        if (stale) return
        setSamples([])
        setError(e instanceof Error ? e.message : String(e))
      })
    return () => { stale = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- load is stable for one mount
  }, [formatId, initialSampleId])

  async function load(sampleId: number, productCode?: string) {
    setLoading(true)
    setError('')
    try {
      const p = await previewTemplateImport(formatId, sampleId, productCode)
      setPreview(p)
      // New ones ticked; differing ones not — they may be hand corrections.
      setPicked(new Set(p.rows.filter((r) => r.status === 'new').map((r) => r.param_name)))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }

  const selectable = useMemo(
    () => (preview?.rows ?? []).filter((r) => r.status === 'new' || r.status === 'changed'),
    [preview],
  )
  const creating = selectable.filter((r) => r.status === 'new' && picked.has(r.param_name)).length
  const updating = selectable.filter((r) => r.status === 'changed' && picked.has(r.param_name)).length
  const allPicked = selectable.length > 0 && selectable.every((r) => picked.has(r.param_name))

  function toggle(name: string) {
    setPicked((prev) => {
      const next = new Set(prev)
      if (next.has(name)) next.delete(name)
      else next.add(name)
      return next
    })
  }

  async function confirm() {
    if (!preview) return
    setSaving(true)
    setError('')
    try {
      setDone(await confirmTemplateImport({
        format_id: formatId,
        sample_id: preview.sample_id,
        product_code: preview.product_from_file === false ? preview.product_code : null,
        create: selectable.filter((r) => r.status === 'new' && picked.has(r.param_name)).map((r) => r.param_name),
        update: selectable.filter((r) => r.status === 'changed' && picked.has(r.param_name)).map((r) => r.param_name),
      }))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  // Twelve significant digits: enough for any limit, and 0.043 stays 0.043
  // rather than showing the float's 0.043000000000000003.
  const fmt = (v: number | null) => (v == null ? '—' : String(Number(v.toPrecision(12))))

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-6" onClick={onClose}>
      <div className="flex max-h-[88vh] w-full max-w-[860px] flex-col bg-bg-card" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between border-b border-border-light px-6 py-4">
          <div>
            <h3 className="font-heading text-base font-bold text-text-primary">
              {justSaved ? t('tplImport.askTitle') : t('tplImport.title')}
            </h3>
            <p className="mt-0.5 text-xs text-text-muted">{t('tplImport.desc', { name: formatName })}</p>
          </div>
          <button onClick={onClose} className="cursor-pointer p-1.5 text-text-muted hover:text-text-primary">
            <X size={18} />
          </button>
        </div>

        {error && (
          <div className="flex items-start gap-2 bg-badge-fail px-6 py-3 text-sm text-error">
            <AlertTriangle size={15} className="mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* ---------------------------------------------- choose a sample */}
        {!preview && !done && initialSampleId && (
          <div className="flex flex-col items-center gap-3 px-6 py-8 text-sm text-text-muted">
            {loading ? (
              <span className="flex items-center gap-2">
                <Loader2 size={16} className="animate-spin text-accent" /> {t('tplImport.loadingSamples')}
              </span>
            ) : (
              <button onClick={onClose}
                      className="border border-border-light px-4 py-1.5 text-sm text-text-secondary hover:bg-bg-page cursor-pointer">
                {t('tplImport.close')}
              </button>
            )}
          </div>
        )}

        {!preview && !done && !initialSampleId && (
          // Its own vertical scroll: a template with many samples (绿星's has
          // dozens) pushed the dialog past the screen, hint and all.
          <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto px-6 py-5">
            {samples === null ? (
              <div className="flex items-center justify-center gap-2 py-8 text-sm text-text-muted">
                <Loader2 size={16} className="animate-spin text-accent" /> {t('tplImport.loadingSamples')}
              </div>
            ) : samples.length === 0 ? (
              <p className="py-6 text-center text-[13px] text-text-muted">{t('tplImport.noSamples')}</p>
            ) : (
              <>
                <p className="mb-1 text-[13px] text-text-secondary">{t('tplImport.pickSample')}</p>
                {samples.map((s) => (
                  <button
                    key={s.sample_id}
                    onClick={() => void load(s.sample_id)}
                    disabled={loading || (!s.product_code && !s.needs_product)}
                    title={s.product_code || s.needs_product ? undefined : t('tplImport.sampleNoProduct')}
                    className="flex items-center gap-3 border border-border-light px-4 py-3 text-left text-[13px]
                               hover:border-accent/60 hover:bg-bg-page cursor-pointer
                               disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <span className="min-w-0 flex-1">
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-text-primary">
                          {s.display_name || s.product_code
                            || (s.needs_product ? t('tplImport.sampleChooseProduct') : t('tplImport.sampleNoProduct'))}
                        </span>
                        {s.display_name && (
                          <span className="font-mono text-[11px] text-text-muted">{s.product_code}</span>
                        )}
                        {s.product_code && !s.product_exists && (
                          <span className="bg-badge-warn px-1.5 py-0.5 text-[10px] font-semibold text-warning">
                            {t('tplImport.productNew')}
                          </span>
                        )}
                      </span>
                      <span className="mt-0.5 block truncate text-[11.5px] text-text-muted">
                        {s.file_name}
                        {s.uploaded_at && <> · {s.uploaded_at.replace('T', ' ').slice(0, 16)}</>}
                      </span>
                    </span>
                    {loading ? <Loader2 size={14} className="animate-spin text-accent" />
                             : <ChevronRight size={15} className="text-text-muted" />}
                  </button>
                ))}
              </>
            )}
            <p className="mt-2 text-[11.5px] text-text-muted">{t('tplImport.sourceHint')}</p>
          </div>
        )}

        {/* ------------------------------- which 型號, for a file naming none */}
        {asking && preview && !done && (
          <div className="flex flex-col gap-3 px-6 py-5">
            <p className="text-[13px] text-text-secondary">{t('tplImport.askProduct')}</p>
            <p className="text-[11.5px] text-text-muted">{t('tplImport.fromFile', { file: preview.file_name })}</p>
            <div className="w-[320px]">
              <SearchSelect
                items={products.map((p) => p.product_code)}
                labels={Object.fromEntries(products.filter((p) => p.display_name)
                  .map((p) => [p.product_code, p.display_name as string]))}
                value={chosen}
                onChange={setChosen}
                allowCustom
                customLabel={(q) => t('tplImport.useNewProduct', { code: q })}
                placeholder={t('tplImport.pickProduct')}
              />
            </div>
            <div className="mt-2 flex justify-end gap-2">
              <button
                onClick={() => {
                  if (initialSampleId) { onClose(); return }
                  setPreview(null); setChosen(''); setError('')
                }}
                className="border border-border-light px-4 py-1.5 text-sm text-text-secondary hover:bg-bg-page cursor-pointer"
              >
                {initialSampleId ? t('tplImport.skip') : t('tplImport.back')}
              </button>
              <button
                onClick={() => void load(preview.sample_id, chosen)}
                disabled={!chosen || loading}
                className="flex items-center gap-2 bg-accent px-4 py-1.5 text-sm text-white hover:opacity-90 disabled:opacity-40 cursor-pointer"
              >
                {loading && <Loader2 size={14} className="animate-spin" />}
                {t('tplImport.next')}
              </button>
            </div>
          </div>
        )}

        {/* ---------------------------------------------- preview */}
        {preview && !asking && !done && (
          <>
            <Destination
              vendor={preview.vendor_code} name={preview.display_name}
              code={preview.product_code ?? ''} site={preview.domain}
              isNew={!preview.product_exists}
            />
            <p className="border-b border-border-light px-6 pb-3 text-[11.5px] text-text-muted">
              {t('tplImport.fromFile', { file: preview.file_name })}
              <span className="ml-3">{t('tplImport.onlyQ1')}</span>
            </p>

            <div className="flex-1 overflow-auto">
              <table className="w-full text-[12.5px]">
                <thead className="sticky top-0 bg-bg-page">
                  <tr className="border-b border-border-light text-left text-[11px] text-text-tertiary">
                    <th className="w-12 py-2 pl-6 pr-3">
                      <input
                        type="checkbox"
                        checked={allPicked}
                        disabled={selectable.length === 0}
                        onChange={() => setPicked(allPicked ? new Set()
                          : new Set(selectable.map((r) => r.param_name)))}
                      />
                    </th>
                    <th className="py-2 pr-3">{t('tplImport.colParam')}</th>
                    <th className="py-2 pr-3 text-right">{t('tplImport.colLower')}</th>
                    <th className="py-2 pr-3 text-right">{t('tplImport.colUpper')}</th>
                    <th className="py-2 pr-3 text-right">{t('tplImport.colCurrent')}</th>
                    <th className="py-2 pr-6 text-right">{t('tplImport.colStatus')}</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.rows.map((r) => (
                    <ImportRow key={r.param_name} row={r} fmt={fmt}
                               checked={picked.has(r.param_name)}
                               onToggle={() => toggle(r.param_name)} />
                  ))}
                </tbody>
              </table>
            </div>

            <div className="flex items-center gap-3 border-t border-border-light px-6 py-3">
              <span className="text-xs text-text-muted">
                {t('tplImport.summary', { create: creating, update: updating })}
              </span>
              <div className="ml-auto flex gap-2">
                <button
                  onClick={() => {
                    if (initialSampleId) { onClose(); return }
                    setPreview(null); setChosen(''); setError('')
                  }}
                  className="border border-border-light px-4 py-1.5 text-sm text-text-secondary hover:bg-bg-page cursor-pointer"
                >
                  {initialSampleId ? t('tplImport.skip') : t('tplImport.back')}
                </button>
                <button
                  onClick={() => void confirm()}
                  disabled={saving || creating + updating === 0}
                  className="flex items-center gap-2 bg-accent px-4 py-1.5 text-sm text-white hover:opacity-90 disabled:opacity-40 cursor-pointer"
                >
                  {saving && <Loader2 size={14} className="animate-spin" />}
                  {t('tplImport.confirm')}
                </button>
              </div>
            </div>
          </>
        )}

        {/* ---------------------------------------------- done */}
        {done && (
          <div className="flex flex-col gap-3 pb-6">
            <Destination vendor={done.vendor_code} name={done.display_name}
                         code={done.product_code} site={done.domain} isNew={false} />
            <div className="flex flex-col gap-3 px-6">
              {/* The outcome, at a size it can be read at a glance. It was one
                  line of body text, easy to miss under the destination above. */}
              <div className="flex items-center gap-2 text-success">
                <CheckCircle size={18} className="shrink-0" />
                <span className="font-heading text-[15px] font-bold">{t('tplImport.doneTitle')}</span>
              </div>
              <div className="grid grid-cols-3 gap-3">
                {[
                  { label: t('tplImport.statCreated'), value: done.created, strong: done.created > 0 },
                  { label: t('tplImport.statUpdated'), value: done.updated, strong: done.updated > 0 },
                  { label: t('tplImport.statVersion'), value: `v${done.version}`, strong: false },
                ].map((s) => (
                  <div key={s.label} className="border border-border-light bg-bg-page px-4 py-3">
                    <div className="text-[11.5px] text-text-muted">{s.label}</div>
                    <div className={`mt-1 font-heading text-[26px] font-bold leading-none tabular-nums ${
                      s.strong ? 'text-accent' : 'text-text-primary'}`}>
                      {s.value}
                    </div>
                  </div>
                ))}
              </div>
              <p className="text-[12px] text-text-muted">{t('tplImport.doneNext')}</p>
              <div className="mt-2 flex justify-end gap-2">
                <button onClick={onClose}
                        className="border border-border-light px-4 py-1.5 text-sm text-text-secondary hover:bg-bg-page cursor-pointer">
                  {t('tplImport.close')}
                </button>
                {/* To this 型號, opened, not to the page in general: the next
                    step is filling in TMTT and 特規 for exactly these rules. */}
                <button
                  onClick={() => navigate(`/settings/rules?vendor=${encodeURIComponent(done.vendor_code ?? '')}`
                    + `&product=${encodeURIComponent(done.product_code)}&open=${done.product_id}`)}
                  className="bg-accent px-4 py-1.5 text-sm text-white hover:opacity-90 cursor-pointer"
                >
                  {t('tplImport.goProduct', { name: done.display_name || done.product_code })}
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

/** Where the limits land, as 審核規則 will show it. */
function Destination({ vendor, name, code, site, isNew }: {
  vendor: string | null
  name: string | null
  code: string
  site: string | null
  isNew: boolean
}) {
  const { t } = useTranslation('settings')
  return (
    <div className="flex flex-wrap items-center gap-1.5 px-6 pt-4 pb-2 text-sm">
      <span className="text-text-muted">{t('tplImport.destination')}</span>
      <span className="text-text-secondary">{t('tplImport.rulesPage')}</span>
      <ChevronRight size={13} className="text-text-muted" />
      {vendor && (
        <>
          <span className="text-text-secondary">{vendor}</span>
          <ChevronRight size={13} className="text-text-muted" />
        </>
      )}
      <span className="font-semibold text-text-primary">{name || code}</span>
      {name && <span className="font-mono text-[11px] text-text-muted">{code}</span>}
      {site && (
        <span className="bg-bg-page px-1.5 py-0.5 text-[11px] text-text-secondary">{siteLabel(site)}</span>
      )}
      {/* Said before the click: a 型號 is site-scoped and everything else
          hangs off it. */}
      {isNew && (
        <span className="bg-badge-warn px-1.5 py-0.5 text-[11px] font-semibold text-warning">
          {t('tplImport.productNew')}
        </span>
      )}
    </div>
  )
}

function ImportRow({ row, fmt, checked, onToggle }: {
  row: TemplateImportRow
  fmt: (v: number | null) => string
  checked: boolean
  onToggle: () => void
}) {
  const { t } = useTranslation('settings')
  const selectable = row.status === 'new' || row.status === 'changed'
  return (
    <tr className={`border-b border-border-light ${selectable ? '' : 'opacity-55'}`}>
      <td className="py-2 pl-6 pr-3">
        {selectable && <input type="checkbox" checked={checked} onChange={onToggle} />}
      </td>
      <td className="py-2 pr-3 font-medium text-text-primary">
        {row.param_name}
        {row.unit && <span className="ml-1.5 text-[11px] text-text-muted">{row.unit}</span>}
      </td>
      <td className="py-2 pr-3 text-right tabular-nums">{fmt(row.lower)}</td>
      <td className="py-2 pr-3 text-right tabular-nums">{fmt(row.upper)}</td>
      <td className="py-2 pr-3 text-right tabular-nums text-text-muted">
        {row.status === 'changed' || row.status === 'same'
          ? `${fmt(row.current_lower)} ~ ${fmt(row.current_upper)}` : '—'}
      </td>
      <td className="py-2 pr-6 text-right">
        {row.status === 'equivalent' ? (
          <span className="text-[11px] text-text-muted" title={t('tplImport.equivalentTip')}>
            {t('tplImport.status_equivalent', { name: row.existing })}
          </span>
        ) : (
          <span className={`px-1.5 py-0.5 text-[10px] font-semibold ${
            row.status === 'new' ? 'bg-accent/10 text-accent'
            : row.status === 'changed' ? 'bg-badge-warn text-warning'
            : 'text-text-muted'}`}>
            {t(`tplImport.status_${row.status}`)}
          </span>
        )}
      </td>
    </tr>
  )
}
