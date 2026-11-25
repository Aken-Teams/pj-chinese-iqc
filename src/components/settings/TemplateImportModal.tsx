import { useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { AlertTriangle, FileUp, Loader2, X } from 'lucide-react'
import {
  confirmTemplateImport, previewTemplateImport,
  type TemplateImportPreview, type TemplateImportRow,
} from '@/services/rules'
import { siteLabel } from '@/config/sites'

/**
 * Bring a CP file's own limits into 審核規則, read through this template.
 *
 * 徐州 set up vendors and templates and then did not know which rules to
 * write; the numbers were already in the file they had uploaded. This reads
 * them out — the file's own spec rows, under the 型號 the file names — and
 * shows what would change before anything does.
 *
 * Only Q1 is brought in. A rule that already exists and differs is left
 * unticked: that number may be one someone corrected by hand.
 */
export default function TemplateImportModal({
  formatId, formatName, sampleName, onClose,
}: {
  formatId: number
  formatName: string
  /** The template's own sample, offered as the source when there is one. */
  sampleName: string | null
  onClose: () => void
}) {
  const { t } = useTranslation('settings')
  const navigate = useNavigate()
  const fileRef = useRef<HTMLInputElement>(null)

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [preview, setPreview] = useState<TemplateImportPreview | null>(null)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [saving, setSaving] = useState(false)
  const [done, setDone] = useState<{ created: number; updated: number; version: number } | null>(null)

  async function load(file?: File) {
    setLoading(true)
    setError('')
    try {
      const p = await previewTemplateImport(formatId, file)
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
      const res = await confirmTemplateImport({
        format_id: formatId,
        file_token: preview.file_token,
        create: selectable.filter((r) => r.status === 'new' && picked.has(r.param_name)).map((r) => r.param_name),
        update: selectable.filter((r) => r.status === 'changed' && picked.has(r.param_name)).map((r) => r.param_name),
      })
      setDone(res)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  const fmt = (v: number | null) => (v == null ? '—' : String(v))
  const productLabel = preview?.display_name || preview?.product_code

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-6" onClick={onClose}>
      <div className="flex max-h-[88vh] w-full max-w-[860px] flex-col bg-bg-card" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between border-b border-border-light px-6 py-4">
          <div>
            <h3 className="font-heading text-base font-bold text-text-primary">
              {t('tplImport.title', { name: formatName })}
            </h3>
            <p className="mt-0.5 text-xs text-text-muted">{t('tplImport.desc')}</p>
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

        {/* ---------------------------------------------------- source */}
        {!preview && !done && (
          <div className="flex flex-col gap-3 px-6 py-6">
            <p className="text-[13px] text-text-secondary">{t('tplImport.pickSource')}</p>
            {sampleName && (
              <button
                onClick={() => void load()}
                disabled={loading}
                className="flex items-center justify-between border border-border-light px-4 py-3 text-left text-[13px] hover:border-accent/60 hover:bg-bg-page disabled:opacity-50 cursor-pointer"
              >
                <span>
                  <span className="font-semibold text-text-primary">{t('tplImport.useSample')}</span>
                  <span className="ml-2 text-text-muted">{sampleName}</span>
                </span>
                {loading && <Loader2 size={14} className="animate-spin text-accent" />}
              </button>
            )}
            <button
              onClick={() => fileRef.current?.click()}
              disabled={loading}
              className="flex items-center gap-2 border border-dashed border-border-light px-4 py-3 text-left text-[13px] text-text-secondary hover:border-accent/60 hover:bg-bg-page disabled:opacity-50 cursor-pointer"
            >
              <FileUp size={15} className="text-accent" />
              <span>{t('tplImport.upload')}</span>
              {loading && !sampleName && <Loader2 size={14} className="ml-auto animate-spin text-accent" />}
            </button>
            <input
              ref={fileRef}
              type="file"
              accept=".xlsx,.xlsm,.xls,.csv,.txt"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0]
                e.target.value = ''
                if (f) void load(f)
              }}
            />
            <p className="text-[11.5px] text-text-muted">{t('tplImport.sourceHint')}</p>
          </div>
        )}

        {/* ---------------------------------------------------- preview */}
        {preview && !done && (
          <>
            <div className="border-b border-border-light px-6 py-3">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="text-text-muted">{t('tplImport.product')}</span>
                <span className="font-semibold text-text-primary">{productLabel}</span>
                {preview.display_name && (
                  <span className="font-mono text-[11px] text-text-muted">{preview.product_code}</span>
                )}
                {preview.domain && (
                  <span className="bg-bg-page px-1.5 py-0.5 text-[11px] text-text-secondary">
                    {siteLabel(preview.domain)}
                  </span>
                )}
                {/* Said before the click: a 型號 is site-scoped and everything
                    else hangs off it. */}
                {!preview.product_exists && (
                  <span className="bg-badge-warn px-1.5 py-0.5 text-[11px] font-semibold text-warning">
                    {t('tplImport.productNew')}
                  </span>
                )}
              </div>
              <p className="mt-1 text-[11.5px] text-text-muted">
                {t('tplImport.fromFile', { file: preview.file_name })}
                <span className="ml-3">{t('tplImport.onlyQ1')}</span>
              </p>
            </div>

            <div className="flex-1 overflow-auto">
              <table className="w-full text-[12.5px]">
                <thead className="sticky top-0 bg-bg-page">
                  <tr className="border-b border-border-light text-left text-[11px] text-text-tertiary">
                    <th className="w-9 py-2 pl-6">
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
                  onClick={() => { setPreview(null); setError('') }}
                  className="border border-border-light px-4 py-1.5 text-sm text-text-secondary hover:bg-bg-page cursor-pointer"
                >
                  {t('tplImport.back')}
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

        {/* ---------------------------------------------------- done */}
        {done && (
          <div className="flex flex-col gap-3 px-6 py-7">
            <p className="text-sm text-text-primary">
              {t('tplImport.done', {
                product: productLabel, create: done.created, update: done.updated, version: done.version,
              })}
            </p>
            <p className="text-[12px] text-text-muted">{t('tplImport.doneNext')}</p>
            <div className="mt-2 flex justify-end gap-2">
              <button onClick={onClose}
                      className="border border-border-light px-4 py-1.5 text-sm text-text-secondary hover:bg-bg-page cursor-pointer">
                {t('tplImport.close')}
              </button>
              <button onClick={() => navigate('/settings/rules')}
                      className="bg-accent px-4 py-1.5 text-sm text-white hover:opacity-90 cursor-pointer">
                {t('tplImport.goRules')}
              </button>
            </div>
          </div>
        )}
      </div>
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
      <td className="py-2 pl-6">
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
