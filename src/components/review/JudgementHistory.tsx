import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { History, Check, ChevronDown } from 'lucide-react'
import { getJudgementHistory, type JudgementHistoryRow } from '@/services/review'

/**
 * A version picker for the verdicts this lot has carried.
 *
 * Limits legitimately change — one read wrong from a vendor sheet has to be
 * correctable, and the lot re-judged afterwards. What was missing is that the
 * re-judge erased the verdict before it, so a lot that failed under v1 and
 * passed under v2 looked, afterwards, like a lot that had always passed.
 *
 * It sits in the header rather than as a table at the foot of the page because
 * of what it is: the current verdict is the answer, and the older ones are
 * there to be checked when someone wonders. Collapsed it states which ruleset
 * version is in force; opened it lists every judgement with the version that
 * produced it. Picking an older one shows that record — it does not re-run
 * anything, and the cards below always read the latest.
 */
export default function JudgementHistory({ lotId }: { lotId: number }) {
  const { t } = useTranslation('review')
  const [rows, setRows] = useState<JudgementHistoryRow[]>([])
  const [open, setOpen] = useState(false)
  const [picked, setPicked] = useState(0)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let stale = false
    getJudgementHistory(lotId)
      .then((r) => { if (!stale) { setRows(r); setPicked(0) } })
      .catch(() => { if (!stale) setRows([]) })
    return () => { stale = true }
  }, [lotId])

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  if (rows.length === 0) return null

  const current = rows[0]
  const selected = rows[picked] ?? current
  const viewingOld = picked > 0

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        // Same frame as the other header controls so it does not read as an
        // afterthought, but the label stays sentence-case while they are
        // uppercase — this reports a state, the others do things.
        className={`flex items-center gap-2 border px-3 py-2.5 text-[12px] hover:bg-bg-page ${
          viewingOld
            ? 'border-warning/50 bg-badge-warn text-warning'
            : 'border-border-light bg-bg-card text-text-secondary'
        }`}
      >
        <History size={14} className="opacity-70" />
        <span className="font-semibold">{t('history.title')}</span>
        {/* The version is the point of the control, so it carries the weight. */}
        <span className="bg-bg-page px-1.5 py-0.5 font-mono text-[11.5px] font-bold tabular-nums text-text-primary">
          {version(selected)}
        </span>
        {rows.length > 1 && (
          <span className="tabular-nums text-text-muted">
            {t('history.count', { n: rows.length })}
          </span>
        )}
        <ChevronDown size={13} className="opacity-50" />
      </button>

      {open && (
        <div className="absolute right-0 top-full z-40 mt-1 w-[420px] border border-border-light bg-bg-card shadow-lg">
          <div className="border-b border-border-light px-4 py-2 text-[11px] uppercase tracking-[0.5px] text-text-tertiary">
            {t('history.count', { n: rows.length })}
          </div>

          <ul className="max-h-[300px] overflow-y-auto">
            {rows.map((r, i) => (
              <li key={`${r.at}-${i}`}>
                <button
                  type="button"
                  onClick={() => { setPicked(i); setOpen(false) }}
                  className={`flex w-full items-start gap-2.5 px-4 py-2.5 text-left hover:bg-bg-page
                              ${i === picked ? 'bg-bg-page' : ''}`}
                >
                  <span className="w-9 shrink-0 pt-0.5 font-mono text-[12px] font-bold tabular-nums text-text-secondary">
                    {version(r)}
                  </span>
                  <span className={`shrink-0 px-1.5 py-0.5 text-[11px] font-bold ${verdictStyle(r.judgement)}`}>
                    {r.judgement ? t(`judge.${r.judgement}`) : '—'}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-[12px] text-text-secondary">
                      {r.judgedYield === null ? '—' : `${(r.judgedYield * 100).toFixed(2)}%`}
                      {' · '}
                      {r.by ?? '—'}
                      {' · '}
                      <span className="tabular-nums">{when(r.at)}</span>
                    </span>
                    {r.note && (
                      <span className="mt-0.5 block text-[11.5px] leading-snug text-text-muted">
                        {r.note}
                      </span>
                    )}
                  </span>
                  {i === 0 && (
                    <span className="shrink-0 pt-0.5 text-[10px] font-bold text-text-muted">
                      {t('history.current')}
                    </span>
                  )}
                  {i === picked && <Check size={13} className="mt-0.5 shrink-0 text-accent" />}
                </button>
              </li>
            ))}
          </ul>

          <div className="border-t border-border-light px-4 py-2.5 text-[11.5px] leading-relaxed text-text-muted">
            {/* Said plainly, because the alternative reading — that picking v1
                shows the whole page as it was under v1 — is one the data cannot
                support: only the verdict and its bands were kept, not the
                per-wafer matrix. */}
            {t('history.readOnly')}
          </div>
        </div>
      )}

      {/* Shown only while an older record is selected, next to the trigger, so
          the detail never competes with the current verdict for attention. */}
      {viewingOld && !open && (
        <div className="absolute right-0 top-full z-30 mt-1 w-[420px] border border-warning/40 bg-badge-warn px-4 py-3">
          <div className="flex items-center justify-between">
            <span className="font-heading text-[12px] font-bold uppercase tracking-[0.5px] text-warning">
              {t('history.viewing', { v: version(selected) })}
            </span>
            <button
              type="button"
              onClick={() => setPicked(0)}
              className="text-[11.5px] text-warning underline-offset-2 hover:underline"
            >
              {t('history.backToCurrent')}
            </button>
          </div>
          <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-[12px] text-text-secondary">
            <Pair label={t('history.verdict')}
                  value={selected.judgement ? t(`judge.${selected.judgement}`) : '—'} />
            <Pair label={t('history.yield')}
                  value={selected.judgedYield === null
                    ? '—' : `${(selected.judgedYield * 100).toFixed(2)}%`} />
            <Pair label={t('history.bands')}
                  value={selected.passMin === null || selected.warnMin === null
                    ? '—'
                    : `${(selected.passMin * 100).toFixed(0)} / ${(selected.warnMin * 100).toFixed(0)}%`} />
            <Pair label={t('history.by')} value={selected.by ?? '—'} />
          </dl>
          {selected.note && (
            <p className="mt-2 text-[11.5px] leading-snug text-text-muted">{selected.note}</p>
          )}
        </div>
      )}
    </div>
  )
}

function Pair({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-2">
      <dt className="text-text-muted">{label}</dt>
      <dd className="font-semibold tabular-nums">{value}</dd>
    </div>
  )
}

function version(r: JudgementHistoryRow): string {
  return r.ruleVersion ? `v${r.ruleVersion}` : '—'
}

function when(at: string): string {
  return at ? at.replace('T', ' ').slice(0, 16) : '—'
}

function verdictStyle(v: string | null): string {
  if (v === 'PASS') return 'bg-badge-pass text-success'
  if (v === 'WARN') return 'bg-badge-warn text-warning'
  if (v === 'HOLD' || v === 'FAIL') return 'bg-badge-fail text-error'
  return 'bg-bg-page text-text-muted'
}
