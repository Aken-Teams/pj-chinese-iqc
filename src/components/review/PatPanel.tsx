import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronRight } from 'lucide-react'
import { getLotPat, type LotPat } from '@/services/pat'

const badge = (v: 'PASS' | 'FAIL') =>
  `px-2 py-0.5 text-[11px] font-bold ${v === 'PASS' ? 'bg-badge-pass text-success' : 'bg-badge-fail text-error'}`
const pct = (v: number | null | undefined, d = 2) =>
  v === null || v === undefined ? '—' : `${(v * 100).toFixed(d)}%`

/**
 * 強茂 PAT_SYL / PAT_SBL for a lot, against the 型號's latest control values.
 * Nothing at all on a site with PAT off (徐州, 無錫).
 */
export default function PatPanel({ lotId, refreshKey }: { lotId: number; refreshKey: unknown }) {
  const { t } = useTranslation('review')
  const [pat, setPat] = useState<LotPat | null>(null)
  const [open, setOpen] = useState(false)

  useEffect(() => {
    let live = true
    getLotPat(lotId).then((p) => { if (live) setPat(p) }).catch(() => { if (live) setPat(null) })
    return () => { live = false }
  }, [lotId, refreshKey])

  if (!pat || pat.status === 'off') return null

  return (
    <div className="mt-5 bg-bg-card p-6">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="font-heading font-bold">{t('pat.title')}</h3>
        {pat.status === 'judged' && (
          <>
            <span className="text-[12px] text-text-secondary">PAT_SYL</span>
            <span className={badge(pat.syl)}>{pat.syl}</span>
            <span className="text-[12px] text-text-secondary">PAT_SBL</span>
            <span className={badge(pat.sbl)}>{pat.sbl}</span>
            <span className="text-[12px] text-text-muted">
              {t('pat.version', { v: pat.version, syl: pct(pat.sylLimit) })}
            </span>
            <button type="button" onClick={() => setOpen(!open)}
                    className="ml-auto flex items-center gap-1 text-[12px] text-text-secondary hover:text-accent">
              <ChevronRight size={14} className={open ? 'rotate-90' : ''} />{t('pat.byWafer')}
            </button>
          </>
        )}
      </div>
      {pat.status === 'waiting' && (
        <p className="mt-2 text-[13px] text-text-secondary">
          {t('pat.waiting', { lots: pat.lots, needLots: pat.needLots, wafers: pat.wafers, needWafers: pat.needWafers })}
        </p>
      )}
      {pat.status === 'not_run' && (
        <p className="mt-2 text-[13px] text-text-secondary">{t('pat.notRun')}</p>
      )}
      {pat.status === 'judged' && open && (
        <table className="mt-3 w-full text-[12px]">
          <thead>
            <tr className="text-text-muted">
              <th className="py-1 text-left font-medium">{t('groups.wafer')}</th>
              <th className="px-2 text-right font-medium">{t('pat.yield')}</th>
              <th className="px-2 text-right font-medium">{t('pat.fail')}</th>
              <th className="px-2 font-medium">PAT_SYL</th>
              <th className="px-2 font-medium">PAT_SBL</th>
              {Object.keys(pat.sblLimit).map((c) => (
                <th key={c} className="px-2 text-right font-medium" title={`SBL ${pct(pat.sblLimit[c], 3)}`}>{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pat.wafers.map((w) => (
              <tr key={w.waferId} className="border-t border-border-light">
                <td className="py-1">{w.waferId}</td>
                <td className="px-2 text-right">{pct(w.yield)}</td>
                <td className="px-2 text-right">{w.patFail}</td>
                <td className="px-2 text-center"><span className={badge(w.syl)}>{w.syl}</span></td>
                <td className="px-2 text-center"><span className={badge(w.sbl)}>{w.sbl}</span></td>
                {Object.keys(pat.sblLimit).map((c) => {
                  const over = (pat.sblLimit[c] ?? Infinity) < (w.categories[c] ?? 0)
                  return (
                    <td key={c} className={`px-2 text-right ${over ? 'font-semibold text-error' : ''}`}>
                      {pct(w.categories[c] ?? 0, 3)}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
