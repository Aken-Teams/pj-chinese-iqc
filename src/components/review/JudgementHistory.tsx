import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { History, ChevronDown, ChevronUp } from 'lucide-react'
import { getJudgementHistory, type JudgementHistoryRow } from '@/services/review'

/**
 * Every verdict this lot has carried, and what each was measured against.
 *
 * Limits legitimately change — a limit read wrong from a vendor sheet has to be
 * correctable, and the lot re-judged afterwards. What was missing is that the
 * re-judge used to erase the verdict before it, so from the outside a lot that
 * had failed under V1 and passed under V2 looked like a lot that had always
 * passed. Two rows, two ruleset versions, two verdicts: the change is now a
 * thing you can see rather than a thing you have to already suspect.
 *
 * Collapsed to the latest two by default. A lot judged once has nothing to
 * compare and should not be made to look like it does.
 */
export default function JudgementHistory({ lotId }: { lotId: number }) {
  const { t } = useTranslation('review')
  const [rows, setRows] = useState<JudgementHistoryRow[]>([])
  const [expanded, setExpanded] = useState(false)

  useEffect(() => {
    let stale = false
    getJudgementHistory(lotId)
      .then((r) => { if (!stale) setRows(r) })
      .catch(() => { if (!stale) setRows([]) })
    return () => { stale = true }
  }, [lotId])

  if (rows.length === 0) return null

  const shown = expanded ? rows : rows.slice(0, 2)
  // Only worth pointing out when the ruleset actually moved underneath.
  const versions = new Set(rows.map((r) => r.ruleVersion))
  const ruleChanged = versions.size > 1

  return (
    <div className="mt-6 bg-bg-card">
      <div className="flex items-center justify-between border-b border-border-light px-5 py-3">
        <div className="flex items-center gap-2">
          <History size={15} className="text-text-muted" />
          <h3 className="font-heading text-[13px] font-bold uppercase tracking-[0.5px] text-text-primary">
            {t('history.title')}
          </h3>
          <span className="text-[12px] text-text-muted">{t('history.count', { n: rows.length })}</span>
        </div>
        {rows.length > 2 && (
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="flex items-center gap-1 text-[12px] text-text-muted hover:text-accent"
          >
            {expanded ? t('history.collapse') : t('history.expandAll')}
            {expanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
          </button>
        )}
      </div>

      {ruleChanged && (
        <div className="border-b border-border-light bg-badge-warn px-5 py-2 text-[12.5px] text-warning">
          {t('history.rulesChanged')}
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="w-full text-[12.5px]">
          <thead>
            <tr className="border-b border-border-light text-left text-[11px] uppercase tracking-[0.5px] text-text-tertiary">
              <th className="px-5 py-2 font-bold">{t('history.at')}</th>
              <th className="px-3 py-2 font-bold">{t('history.verdict')}</th>
              <th className="px-3 py-2 text-right font-bold tabular-nums">{t('history.yield')}</th>
              <th className="px-3 py-2 font-bold">{t('history.ruleVersion')}</th>
              <th className="px-3 py-2 font-bold">{t('history.bands')}</th>
              <th className="px-3 py-2 font-bold">{t('history.by')}</th>
              <th className="px-5 py-2 font-bold">{t('history.note')}</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((r, i) => (
              <tr
                key={`${r.at}-${i}`}
                className={`border-b border-border-light/60 last:border-0 ${
                  i === 0 && !expanded ? '' : 'text-text-secondary'
                }`}
              >
                <td className="whitespace-nowrap px-5 py-2.5 tabular-nums text-text-secondary">
                  {r.at ? r.at.replace('T', ' ').slice(0, 16) : '—'}
                  {i === 0 && (
                    <span className="ml-2 bg-bg-page px-1.5 py-0.5 text-[10px] font-bold text-text-secondary">
                      {t('history.current')}
                    </span>
                  )}
                </td>
                <td className="px-3 py-2.5">
                  <span className={`px-1.5 py-0.5 text-[11px] font-bold ${verdictStyle(r.judgement)}`}>
                    {r.judgement ? t(`judge.${r.judgement}`) : '—'}
                  </span>
                </td>
                <td className="px-3 py-2.5 text-right tabular-nums">
                  {r.judgedYield === null ? '—' : `${(r.judgedYield * 100).toFixed(2)}%`}
                </td>
                <td className="px-3 py-2.5 tabular-nums">
                  {r.ruleVersion ? `v${r.ruleVersion}` : '—'}
                </td>
                <td className="whitespace-nowrap px-3 py-2.5 tabular-nums text-text-muted">
                  {r.passMin === null || r.warnMin === null
                    ? '—'
                    : `${(r.passMin * 100).toFixed(0)} / ${(r.warnMin * 100).toFixed(0)}%`}
                </td>
                <td className="px-3 py-2.5">{r.by ?? '—'}</td>
                <td className="px-5 py-2.5 text-text-muted">{r.note ?? ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function verdictStyle(v: string | null): string {
  if (v === 'PASS') return 'bg-badge-pass text-success'
  if (v === 'WARN') return 'bg-badge-warn text-warning'
  if (v === 'HOLD' || v === 'FAIL') return 'bg-badge-fail text-error'
  return 'bg-bg-page text-text-muted'
}
