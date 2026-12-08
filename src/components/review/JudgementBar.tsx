import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CheckCircle, AlertTriangle, XCircle, Loader2, Undo2 } from 'lucide-react'
import InfoHint from '@/components/ui/InfoHint'
import { useLevelNames } from '@/i18n/levels'
import { confirmJudgement, type LotReviewSummary } from '@/services/review'

interface JudgementBarProps {
  lotId: number
  summary: LotReviewSummary
  onChange: () => void
}

const TONE: Record<string, { text: string; bg: string; border: string }> = {
  PASS: { text: 'text-success', bg: 'bg-badge-pass', border: 'border-success/40' },
  WARN: { text: 'text-warning', bg: 'bg-badge-warn', border: 'border-warning/40' },
  HOLD: { text: 'text-error', bg: 'bg-badge-fail', border: 'border-error/40' },
}

function Icon({ verdict, size = 20 }: { verdict: string; size?: number }) {
  if (verdict === 'PASS') return <CheckCircle size={size} className="text-success" />
  if (verdict === 'WARN') return <AlertTriangle size={size} className="text-warning" />
  return <XCircle size={size} className="text-error" />
}

/**
 * The lot's verdict, and where a person signs off on it.
 *
 * Both sites asked for the same thing in different words: the system judges
 * against a yield threshold and flags, a person makes the final call. The
 * computed verdict and the confirmed one therefore sit side by side rather than
 * one replacing the other — re-running the review moves the left half and
 * leaves the right half alone.
 *
 * Kept to one line: the numbers behind it are already in the cards below, so
 * this only has to say the verdict and offer the sign-off. The threshold and
 * the advisory note live in the hint instead of taking two rows of their own.
 */
export default function JudgementBar({ lotId, summary, onChange }: JudgementBarProps) {
  const { t } = useTranslation('review')
  const [pending, setPending] = useState<string | null>(null)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  // CP / TMTT / 特規, the same names the rest of the app uses.
  const L = useLevelNames()
  const levelName = (lv: string) =>
    ({ q1: L.cp, q2: L.tmtt, q3: L.special } as Record<string, string>)[lv] ?? lv

  const system = summary.judgement
  const confirmed = summary.confirmedJudgement
  if (!system && !confirmed) return null

  const shown = confirmed ?? system ?? 'HOLD'
  const tone = TONE[shown] ?? TONE.HOLD
  const pct = (v: number | null | undefined) =>
    v === null || v === undefined ? '—' : (v * 100).toFixed(2)

  // 強茂: an abnormal call needs its reason. Holding a lot, or overruling the
  // system either way, is exactly what a later reader will ask about.
  const needReason = pending !== null && (pending !== 'PASS' || (system ?? 'PASS') !== 'PASS')
  const missingReason = needReason && !note.trim()

  const submit = async (verdict: string | null) => {
    setBusy(true); setError('')
    try {
      await confirmJudgement(lotId, verdict, note || undefined)
      setPending(null); setNote('')
      onChange()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally { setBusy(false) }
  }

  // Bars that actually read something. One with no limits at that grade was
  // skipped, not failed, and listing it as "—" invites a hunt for a problem
  // that is not there.
  const gates = (summary.gates ?? []).filter((g) => g.value !== null && g.value !== undefined)

  /**
   * Which reading produced the verdict, and so which number belongs beside it.
   *
   * The site band and every vendor bar are judged separately and the worst one
   * stands, so on 徐州's lots the verdict regularly comes from a different
   * measurement than the headline figure: 祥瑞微 reads 100% on the site basis
   * and is held at 57% on 特規. Printing "異常 · 100.00%" states the verdict
   * and then the one number that does not support it — exactly the figure a
   * reader would quote back when asking why the lot was held.
   *
   * The site band wins a tie because it is the primary judgement; a bar only
   * takes the headline when it alone is the reason.
   */
  const RANK: Record<string, number> = { PASS: 0, WARN: 1, HOLD: 2 }
  const siteVerdict = system
  const decided = gates.reduce(
    (worst, g) =>
      RANK[g.verdict ?? 'PASS'] > RANK[worst.verdict ?? 'PASS']
        ? { label: levelName(g.level), level: g.level,
            value: g.value ?? null, verdict: g.verdict, gate: true }
        : worst,
    {
      label: levelName(summary.basis ?? 'q1'),
      level: summary.basis ?? 'q1',
      value: summary.judgedYield ?? null,
      verdict: siteVerdict,
      gate: false,
    },
  )

  // The bar measured at the headline's grade, whether or not it is what
  // produced the verdict: it shares the number, so it shares the hint rather
  // than repeating the figure in a chip.
  const decidingGate = gates.find((g) => g.level === decided.level) ?? null

  return (
    <div className={`mt-5 border ${tone.border} ${tone.bg}`}>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 px-4 py-2.5">
        <Icon verdict={shown} size={20} />
        <span className={`font-heading text-[18px] font-bold ${tone.text}`}>
          {t(`judge.${shown}`)}
          {' · '}
          {/* The grade is named whenever it is not CP — whether it got there
              as the site's own basis or as a vendor bar. 無錫 judge on CP, so
              their bar stays a bare percentage exactly as before; 徐州 judge
              on 特規, and an unlabelled 56.92% would read as a CP figure. */}
          {decided.level !== 'q1' && <span className="text-[14px]">{decided.label} </span>}
          {pct(decided.value)}%
        </span>

        {/* The site judges on 特規 but this lot has none, so the figure above
            is a CP one. Said plainly: a 特規 label over a CP number would be
            the wrong kind of wrong. */}
        {summary.basisFellBack && !decided.gate && (
          <span className="bg-bg-card px-2 py-0.5 text-[11px] font-semibold text-text-secondary">
            {t('judge.basisFellBack')}
          </span>
        )}

        <span className="flex items-center gap-1.5 text-[12px] text-text-secondary">
          {t('judge.systemSays')} <b>{system ? t(`judge.${system}`) : '—'}</b>
          <InfoHint
            title={t('judge.title')}
            lines={[
              t('judge.threshold', { pass: pct(summary.passMin), warn: pct(summary.warnMin) }),
              // The bands the headline was measured against, when a vendor bar
              // took it. Its own chip is gone from the row — it would be the
              // same figure twice — so the bands move here with it.
              ...(decidingGate ? [t('judge.gateBands', {
                level: levelName(decidingGate.level),
                pass: pct(decidingGate.passMin),
                warn: pct(decidingGate.warnMin),
              })] : []),
              `— ${summary.reviewed === false ? t('judge.notReviewed') : t('judge.advisory')}`,
            ]}
          />
        </span>

        {/* Readings at a grade other than the headline's. Same-grade ones are
            left out: once 徐州 judge on 特規, their 特規 vendor bar reads the
            very same number the headline already shows, and printing
            "異常 · 特規 56.92%   XRW 特規 56.92%" says one thing twice while
            the figure a reader actually wants next to it — CP — is missing. */}
        {decided.level !== 'q1' && (
          <span className="flex items-center gap-1.5 text-[12px] text-text-secondary">
            {levelName('q1')} {pct(summary.cpYield ?? summary.judgedYield)}%
          </span>
        )}

        {gates.filter((g) => g.level !== decided.level).map((g) => (
          <span
            key={`${g.vendorCode}-${g.level}`}
            className={`flex items-center gap-1.5 px-2 py-0.5 text-[12px] ${
              g.verdict && g.verdict !== 'PASS'
                ? 'bg-bg-card font-semibold text-error'
                : 'text-text-secondary'}`}
          >
            {t('judge.gate', {
              vendor: g.vendorCode ?? '',
              level: levelName(g.level),
              value: pct(g.value),
            })}
            <InfoHint
              title={t('judge.gateTitle')}
              lines={[
                t('judge.gateBands', { level: levelName(g.level),
                                       pass: pct(g.passMin), warn: pct(g.warnMin) }),
                `— ${t('judge.gateWorst')}`,
              ]}
            />
          </span>
        ))}

        {/* A confirmed verdict that differs from the computed one is the whole
            reason this step exists, so say so rather than showing one number. */}
        {confirmed && confirmed !== system && (
          <span className="bg-bg-card px-2 py-0.5 text-[11px] font-semibold text-text-secondary">
            {t('judge.overridden', { from: t(`judge.${system ?? 'HOLD'}`) })}
          </span>
        )}

        <div className="ml-auto flex items-center gap-3">
          {confirmed ? (
            <>
              <span className="text-[12px] text-text-secondary">
                {summary.confirmedBy ?? '—'}
                <span className="text-text-muted">
                  {' · '}{(summary.confirmedAt ?? '').replace('T', ' ').slice(5, 16)}
                </span>
                {summary.confirmNote && (
                  <span className="text-text-muted">{' · 「'}{summary.confirmNote}{'」'}</span>
                )}
              </span>
              <button
                type="button"
                onClick={() => submit(null)}
                disabled={busy}
                title={t('judge.withdraw')}
                aria-label={t('judge.withdraw')}
                className="flex h-7 w-7 items-center justify-center text-text-muted hover:bg-bg-card hover:text-accent disabled:opacity-50"
              >
                {busy ? <Loader2 size={14} className="animate-spin" /> : <Undo2 size={14} />}
              </button>
            </>
          ) : pending === null ? (
            <>
              <span className="text-[12px] text-text-muted">{t('judge.notConfirmed')}</span>
              <button
                type="button"
                onClick={() => setPending(system ?? 'HOLD')}
                className="bg-accent px-3.5 py-1.5 font-heading text-[11px] font-bold uppercase tracking-[1px] text-white hover:bg-accent/90"
              >
                {t('judge.confirmAction')}
              </button>
            </>
          ) : null}
        </div>
      </div>

      {pending !== null && !confirmed && (
        <div className="flex flex-wrap items-center gap-2.5 border-t border-border-light px-4 py-2.5">
          {(['PASS', 'WARN', 'HOLD'] as const).map((v) => (
            <button
              key={v}
              type="button"
              onClick={() => setPending(v)}
              className={`flex items-center gap-1.5 border px-2.5 py-1 text-[12px] font-semibold ${
                pending === v
                  ? `${TONE[v].border} ${TONE[v].bg} ${TONE[v].text}`
                  : 'border-border-light bg-bg-card text-text-secondary hover:bg-bg-page'
              }`}
            >
              <Icon verdict={v} size={13} />
              {t(`judge.${v}`)}
            </button>
          ))}
          <input
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder={needReason ? t('judge.noteRequired') : t('judge.note')}
            aria-required={needReason}
            className={`min-w-[200px] flex-1 border bg-bg-card px-3 py-1 text-[13px] outline-none focus:border-accent/60 ${
              missingReason ? 'border-error/60' : 'border-border-light'}`}
          />
          <button
            type="button"
            onClick={() => submit(pending)}
            disabled={busy || missingReason}
            title={missingReason ? t('judge.noteRequired') : undefined}
            className="bg-accent px-3.5 py-1 font-heading text-[11px] font-bold uppercase tracking-[1px] text-white hover:bg-accent/90 disabled:opacity-50"
          >
            {busy ? <Loader2 size={12} className="animate-spin" /> : t('judge.save')}
          </button>
          <button
            type="button"
            onClick={() => { setPending(null); setNote('') }}
            className="px-2 py-1 text-[12px] text-text-muted hover:text-text-primary"
          >
            {t('judge.cancel')}
          </button>
        </div>
      )}

      {error && (
        <div className="border-t border-border-light px-4 py-1.5 text-[12px] text-error">
          {error}
        </div>
      )}
    </div>
  )
}
