import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Loader2, Search } from 'lucide-react'
import PageHeader from '@/components/layout/PageHeader'
import { useLevelNames } from '@/i18n/levels'
import { apiFetch } from '@/services/api'

interface Rule { group: string | null; param: string; cp: (number | null)[]; inner: (number | null)[]; qc: (number | null)[]; scale: number | null }
interface PatV { version: number; calculatedAt: string | null; trigger: string | null; lots: number; wafers: number; syl: number | null; sbl: Record<string, number | null>; limits: Record<string, { lower: number; upper: number; category: string }> }
interface Hit {
  productId: number | null; productCode: string; domain?: string; vendor?: string | null; vendorName?: string | null
  waferPartNo: string | null; totalDie?: number | null; edgeBins?: string | null; acceptYield?: number | null
  lots?: number; erpOnly?: boolean
  groups?: { id: number; name: string; pjTypes: string[] }[]
  rules?: Rule[]
  erp?: { productPartNo: string; pjType: string | null; package: string | null; docNo: string | null }[]
  pat?: PatV[]
}

const num = (v: number | null | undefined) =>
  v === null || v === undefined ? '' : Math.abs(v) >= 1e4 || (v !== 0 && Math.abs(v) < 1e-3) ? v.toExponential(3) : String(+v.toFixed(4))
const range = (r: (number | null)[]) => (r[0] === null && r[1] === null ? '—' : `${num(r[0])} ~ ${num(r[1])}`)
const pct = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? '—' : `${(v * 100).toFixed(d)}%`)

/**
 * 規格查詢 (強茂: 可依 Wafer Type 查詢產品測規、審核規格、PAT / SYL / SBL 規格與歷史紀錄):
 * type a WAF number or a 型號, see everything the system holds for that chip.
 */
export default function SpecLookupPage() {
  const { t } = useTranslation('specLookup')
  const L = useLevelNames()
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<Hit[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function run(e?: React.FormEvent) {
    e?.preventDefault()
    if (q.trim().length < 2) return
    setBusy(true); setError('')
    try {
      const r = await apiFetch<{ results: Hit[] }>(`/spec-lookup?q=${encodeURIComponent(q.trim())}`)
      setHits(r.results)
    } catch (err) { setError(err instanceof Error ? err.message : String(err)) } finally { setBusy(false) }
  }

  const th = 'py-1.5 pr-3 text-left text-[11px] font-semibold text-text-muted'
  return (
    <div className="flex flex-col gap-5 p-9 pl-11">
      <PageHeader title={t('title')} subtitle={t('subtitle')} />
      <form onSubmit={run} className="flex items-center gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('placeholder')}
               className="w-[360px] border border-border-light bg-white px-3 py-2 text-[13px] outline-none focus:border-accent/60" />
        <button type="submit" disabled={busy || q.trim().length < 2}
                className="flex items-center gap-1.5 bg-accent px-4 py-2 text-[12px] font-bold text-white disabled:opacity-50">
          {busy ? <Loader2 size={13} className="animate-spin" /> : <Search size={13} />}{t('search')}
        </button>
      </form>
      {error && <div className="bg-badge-fail px-4 py-2 text-sm text-error">{error}</div>}
      {hits && hits.length === 0 && <p className="text-[13px] text-text-muted">{t('none')}</p>}
      {(hits ?? []).map((h) => (
        <section key={`${h.productCode}-${h.waferPartNo}`} className="bg-bg-card p-5">
          <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <h3 className="font-heading text-[17px] font-bold">{h.productCode}</h3>
            {h.waferPartNo && <span className="font-mono text-[13px] text-text-secondary">{h.waferPartNo}</span>}
            {h.vendor && <span className="text-[13px] text-text-secondary">{h.vendor} {h.vendorName}</span>}
            {h.lots !== undefined && <span className="text-[12px] text-text-muted">{t('lots', { n: h.lots })}</span>}
          </div>
          {h.erpOnly ? <p className="mt-2 text-[13px] text-text-muted">{t('erpOnly')}</p> : (
            <div className="mt-3 flex flex-col gap-5 text-[12.5px]">
              <div className="flex flex-wrap gap-x-6 gap-y-1 text-text-secondary">
                <span>{t('totalDie')}：{h.totalDie ?? '—'}</span>
                <span>Edge Die Bin：{h.edgeBins || '—'}</span>
                <span>{t('accept')}：{pct(h.acceptYield, 0)}</span>
              </div>

              <div>
                <h4 className="mb-1 font-semibold">{t('rules')}</h4>
                {(h.rules ?? []).length === 0 ? <p className="text-text-muted">{t('noRules')}</p> : (
                  <table className="w-full">
                    <thead><tr className="border-b border-border-light">
                      {(h.groups ?? []).length > 0 && <th className={th}>{t('group')}</th>}
                      <th className={th}>{t('param')}</th><th className={th}>{L.cp}</th>
                      <th className={th}>{L.tmtt}</th><th className={th}>{L.special}</th><th className={th}>{t('scale')}</th>
                    </tr></thead>
                    <tbody>
                      {(h.rules ?? []).map((r, i) => (
                        <tr key={i} className="border-b border-border-light tabular-nums">
                          {(h.groups ?? []).length > 0 && <td className="max-w-[260px] truncate py-1 pr-3" title={r.group ?? ''}>{r.group ?? t('own')}</td>}
                          <td className="py-1 pr-3 font-mono">{r.param}</td>
                          <td className="pr-3">{range(r.cp)}</td><td className="pr-3">{range(r.inner)}</td>
                          <td className="pr-3">{range(r.qc)}</td><td className="pr-3">{r.scale ? `×${r.scale}` : ''}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>

              <div>
                <h4 className="mb-1 font-semibold">{t('pat')}</h4>
                {(h.pat ?? []).length === 0 ? <p className="text-text-muted">{t('noPat')}</p> : (
                  <table className="w-full">
                    <thead><tr className="border-b border-border-light">
                      <th className={th}>{t('version')}</th><th className={th}>{t('date')}</th><th className={th}>{t('basis')}</th>
                      <th className={th}>SYL</th><th className={th}>SBL</th><th className={th}>{t('patLimits')}</th>
                    </tr></thead>
                    <tbody>
                      {(h.pat ?? []).map((v) => (
                        <tr key={v.version} className="border-b border-border-light align-top tabular-nums">
                          <td className="py-1 pr-3 font-semibold">V{v.version}</td>
                          <td className="pr-3">{(v.calculatedAt ?? '').replace('T', ' ').slice(0, 16)}</td>
                          <td className="pr-3">{t('basisText', { lots: v.lots, wafers: v.wafers })}</td>
                          <td className="pr-3">{pct(v.syl)}</td>
                          <td className="pr-3">{Object.entries(v.sbl).map(([c, x]) => `${c} ${pct(x, 2)}`).join('、')}</td>
                          <td className="pr-3 text-text-secondary">
                            {Object.entries(v.limits).map(([p, l]) => `${p} ${num(l.lower)}~${num(l.upper)}`).join('；')}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>

              {(h.erp ?? []).length > 0 && (
                <div>
                  <h4 className="mb-1 font-semibold">{t('erp', { n: (h.erp ?? []).length })}</h4>
                  <div className="max-h-[220px] overflow-auto">
                    <table className="w-full">
                      <thead><tr className="border-b border-border-light">
                        <th className={th}>PJ Type</th><th className={th}>{t('productPart')}</th>
                        <th className={th}>Package</th><th className={th}>{t('docNo')}</th>
                      </tr></thead>
                      <tbody>
                        {(h.erp ?? []).map((e, i) => (
                          <tr key={i} className="border-b border-border-light">
                            <td className="py-1 pr-3">{e.pjType}</td><td className="pr-3 font-mono">{e.productPartNo}</td>
                            <td className="pr-3">{e.package}</td><td className="pr-3">{e.docNo}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}
        </section>
      ))}
    </div>
  )
}
