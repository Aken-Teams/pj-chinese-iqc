import { Fragment, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronRight } from 'lucide-react'
import { useLevelNames } from '@/i18n/levels'
import { getGroupResults, type GroupResults as Data } from '@/services/review'

/**
 * 內規 / QC yield per 成品群組 — 強茂's Yield Result sheet.
 *
 * One chip feeds several finished products, each with its own limits, so a
 * lot is judged once per product. Renders nothing for a product without
 * groups, which is every 徐州 and 無錫 product.
 */
export default function GroupResults({ lotId, refreshKey }: { lotId: number; refreshKey: unknown }) {
  const { t } = useTranslation('review')
  const L = useLevelNames()
  const [data, setData] = useState<Data | null>(null)
  const [open, setOpen] = useState<number | null>(null)

  useEffect(() => {
    let live = true
    getGroupResults(lotId).then((d) => { if (live) setData(d) }).catch(() => { if (live) setData(null) })
    return () => { live = false }
  }, [lotId, refreshKey])

  if (!data || data.groups.length === 0) return null

  // 強茂's report: 70–95% yellow, below 70% orange.
  const tone = (v: number | null) =>
    v === null ? 'text-text-muted' : v < 70 ? 'bg-[#f6c9a8] text-text-primary' : v < 95 ? 'bg-[#fbeea0] text-text-primary' : 'text-text-primary'
  const pct = (v: number | null) => (v === null ? '—' : `${v.toFixed(2)}%`)

  return (
    <div className="mt-5 bg-bg-card p-6">
      <h3 className="mb-1 font-heading font-bold">{t('groups.title')}</h3>
      <p className="mb-4 text-[12px] text-text-muted">
        {t('groups.hint', { accept: data.acceptYield?.toFixed(0) ?? '—', qc: L.special, inner: L.tmtt })}
      </p>
      <table className="w-full text-[13px]">
        <thead>
          <tr className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
            <th className="w-6 pb-2" />
            <th className="pb-2 text-left">{t('groups.product')}</th>
            <th className="pb-2 text-right">{L.tmtt}</th>
            <th className="pb-2 text-right">{L.special}</th>
            <th className="pb-2 pl-4 text-left">{t('groups.verdict')}</th>
          </tr>
        </thead>
        <tbody>
          {data.groups.map((g) => (
            <Fragment key={g.groupId}>
              <tr className="cursor-pointer border-t border-border-light hover:bg-bg-page"
                  onClick={() => setOpen(open === g.groupId ? null : g.groupId)}>
                <td className="py-2 text-text-muted">
                  <ChevronRight size={14} className={open === g.groupId ? 'rotate-90' : ''} />
                </td>
                <td className="max-w-[520px] truncate py-2 font-semibold" title={g.name}>{g.name}</td>
                <td className={`px-2 py-2 text-right ${tone(g.q2Yield)}`}>{pct(g.q2Yield)}</td>
                <td className={`px-2 py-2 text-right ${tone(g.q3Yield)}`}>{pct(g.q3Yield)}</td>
                <td className="py-2 pl-4">
                  {g.verdict && (
                    <span className={`px-2 py-0.5 text-[11px] font-bold ${
                      g.verdict === 'PASS' ? 'bg-badge-pass text-success' : 'bg-badge-fail text-error'}`}>
                      {g.verdict}
                    </span>
                  )}
                  {g.acceptYield != null && g.acceptYield !== data.acceptYield && (
                    <span className="ml-2 text-[11px] text-text-muted">{t('groups.ownAccept', { accept: g.acceptYield.toFixed(0) })}</span>
                  )}
                </td>
              </tr>
              {open === g.groupId && (
                <tr className="bg-bg-page">
                  <td />
                  <td colSpan={4} className="py-2">
                    <div className="grid items-start gap-4 md:grid-cols-2">
                      <table className="text-[12px]">
                        <thead>
                          <tr className="text-text-muted">
                            <th className="pr-4 text-left font-medium">{t('groups.param')}</th>
                            <th className="px-2 text-right font-medium">{L.tmtt}</th>
                            <th className="px-2 text-right font-medium">{L.special}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {g.params.map((p) => (
                            <tr key={p.param}>
                              <td className="pr-4">{p.param}</td>
                              <td className={`px-2 text-right ${tone(p.q2Yield)}`}>{pct(p.q2Yield)}</td>
                              <td className={`px-2 text-right ${tone(p.q3Yield)}`}>{pct(p.q3Yield)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      <table className="text-[12px]">
                        <thead>
                          <tr className="text-text-muted">
                            <th className="pr-4 text-left font-medium">{t('groups.wafer')}</th>
                            <th className="px-2 text-right font-medium">{L.tmtt}</th>
                            <th className="px-2 text-right font-medium">{L.special}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {g.wafers.map((w) => (
                            <tr key={w.waferId}>
                              <td className="pr-4">{w.waferId}</td>
                              <td className={`px-2 text-right ${tone(w.q2Yield)}`}>{pct(w.q2Yield)}</td>
                              <td className={`px-2 text-right ${tone(w.q3Yield)}`}>{pct(w.q3Yield)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </td>
                </tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  )
}
