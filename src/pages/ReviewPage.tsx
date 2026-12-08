import { useState, useEffect, useCallback, Fragment, useRef } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { useLevelNames } from '@/i18n/levels'
import { useNavigate, useLocation } from 'react-router-dom'
import { ChevronRight, Loader2, FileText, AlertTriangle, Info, Layers, X, Check } from 'lucide-react'
import PageHeader from '@/components/layout/PageHeader'
import InfoHint from '@/components/ui/InfoHint'
import Tip from '@/components/ui/Tip'
import { getLotResults, getReviewMatrix, executeReview, executeBatchReview, type LotReviewSummary, type ReviewMatrix, type ParamLimits, type MatrixCell } from '@/services/review'
import { ApiError } from '@/services/api'
import { getHistory, lotCode, type HistoryRow, type LotFilter } from '@/services/history'

const EMPTY_FILTER: LotFilter = { vendor: '', product: '', lot: '', judgement: '' }
import { downloadCsv } from '@/utils/exportCsv'
import { printToPdf } from '@/utils/exportPdf'
import LotSearchSelect from '@/components/ui/LotSearchSelect'
import LotFilterBar, { FilterField } from '@/components/ui/LotFilterBar'
import JudgementBar from '@/components/review/JudgementBar'
import GroupResults from '@/components/review/GroupResults'
import PatPanel from '@/components/review/PatPanel'
import { downloadYieldReport } from '@/services/pat'
import JudgementHistory from '@/components/review/JudgementHistory'
import OverflowMenu from '@/components/ui/OverflowMenu'
import { useAuthStore } from '@/store/authStore'

type WaferStatus = 'PASS' | 'WARN' | 'FAIL'

/**
 * Colour a yield by the site's own PASS / WARN cut-offs.
 *
 * These were the literals 99 and 97, while the verdict beside them came from
 * the site's thresholds — 90 / 80 at both plants. A wafer at 96.85% therefore
 * printed in red next to a PASS badge, which reads as a contradiction and
 * invites someone to distrust the verdict rather than the colour.
 *
 * The fallback is only for a lot whose summary has not loaded yet.
 */
function yieldColor(
  value: number | null,
  passMin?: number | null,
  warnMin?: number | null,
): string {
  if (value === null) return 'text-text-muted'
  // The fallback matches the seeded default, for the moment before a lot's
  // summary has loaded.
  const pass = (passMin ?? 0.9) * 100
  const warn = (warnMin ?? 0.8) * 100
  if (value >= pass) return 'text-success'
  if (value >= warn) return 'text-warning'
  return 'text-error'
}

function formatYield(value: number | null): string {
  return value === null ? 'N/A' : `${value.toFixed(2)}%`
}

// Matrix cell styling: a cell WITH data is bold + colored so it stands out; an
// N/A cell (no rule for that Q level) is dimmed so it clearly recedes.
function matrixCellClass(
  value: number | null,
  passMin?: number | null,
  warnMin?: number | null,
): string {
  if (value === null) return 'text-text-muted opacity-40'
  return `font-semibold ${yieldColor(value, passMin, warnMin)}`
}

/**
 * What a yield in the matrix was measured against, for the cell's tooltip.
 *
 * A column reading 39% says nothing about whether the parts drifted or the
 * limit is wrong. 無錫's IDSS_Post_H is judged against a rule of ±400 while the
 * CP file states ±800, and over half the parts sit between the two — the
 * number on its own cannot tell those apart, and that is exactly the question
 * someone asks when they see it.
 */
/** 8e-8 is a number nobody can check against a datasheet. Rendered with an SI
 *  prefix it is 80 n, which is what the file said in the first place. */
function si(v?: number | null, unit?: string): string {
  if (v === null || v === undefined) return '—'
  const a = Math.abs(v)
  if (a !== 0 && (a < 1e-3 || a >= 1e6)) {
    const steps: [number, string][] = [
      [1e9, 'G'], [1e6, 'M'], [1e3, 'k'], [1, ''],
      [1e-3, 'm'], [1e-6, 'u'], [1e-9, 'n'], [1e-12, 'p'],
    ]
    for (const [scale, prefix] of steps) {
      if (a >= scale) {
        const n = v / scale
        return `${Number(n.toPrecision(4))} ${prefix}${unit ?? ''}`.trim()
      }
    }
  }
  return `${Number(v.toPrecision(6))}${unit ? ` ${unit}` : ''}`
}

function limitTip(
  lim: ParamLimits | undefined,
  level: 'q1' | 'q2' | 'q3',
  t: (k: string, o?: Record<string, unknown>) => string,
  levelName: string,
  cell?: MatrixCell,
): string[] {
  if (!lim) return []
  const lo = lim[`${level}Lower` as const]
  const hi = lim[`${level}Upper` as const]
  if (lo === null && hi === undefined) return []
  const n = (v?: number | null) => si(v, clean)
  if (lo === null && hi === null) return [t('matrix.noLimit', { level: levelName })]

  // JXW's template points its unit row at the file's Average row, so the
  // "unit" comes through as 0.881V. A unit has no digits in it; anything
  // that does is a value that wandered in, and printing it beside the
  // limits makes the limits look wrong.
  const clean = lim.unit && !/[0-9]/.test(lim.unit) ? lim.unit : ''
  const unit = clean ? ` ${clean}` : ''
  const lines = [`${lim.param} · ${levelName} · ${n(lo)} ~ ${n(hi)}${unit}`]
  if (level === 'q1') {
    lines.push(lim.q1Source === 'rule' ? t('matrix.fromRule') : t('matrix.fromFile'))
    // The file's own figures, when the rule in force says something else.
    const differs = lim.q1Source === 'rule'
      && (lim.fileLower !== null || lim.fileUpper !== null)
      && (lim.fileLower !== lo || lim.fileUpper !== hi)
    if (differs) {
      lines.push(t('matrix.fileSays', {
        range: `${n(lim.fileLower)} ~ ${n(lim.fileUpper)}${unit}`,
      }))
    }
  }
  // What was measured, so the yield can be checked rather than only read.
  if (cell && cell.avg !== null && cell.avg !== undefined) {
    lines.push(t('matrix.measured', {
      avg: si(cell.avg, clean),
      min: si(cell.minVal, clean),
      max: si(cell.maxVal, clean),
    }))
  }
  return lines
}

function StatusBadge({ status }: { status: string }) {
  // HOLD is what the judgement engine actually returns for a failing lot;
  // FAIL is what the per-level compliance cards say. Both are the same news
  // and both must read as such — HOLD used to miss this map and fall through
  // to the muted default, so the gravest verdict was the quietest thing on
  // screen.
  const styles: Record<string, string> = {
    PASS: 'bg-badge-pass text-success',
    WARN: 'bg-badge-warn text-warning',
    FAIL: 'bg-badge-fail text-error',
    HOLD: 'bg-badge-fail text-error',
    'N/A': 'bg-bg-page text-text-muted',
  }
  return (
    <span className={`inline-block px-2.5 py-0.5 text-[11px] font-bold ${styles[status] || 'bg-bg-page text-text-muted'}`}>
      {status}
    </span>
  )
}

/* One Q-level compliance tile — CP, TMTT or 特規. The three read the same way,
   so they are one component: a third hand-copied block was how CP ended up
   painting "N/A" in failure red, when N/A only means the product has no rule
   at that level. */
/** How a compliance card was decided: every wafer at or above the site's PASS
 *  cut-off at that grade, or it fails. */
function complianceTip(
  t: (k: string, o?: Record<string, unknown>) => string,
  levelName: string,
  summary: LotReviewSummary,
): string[] {
  const pass = summary.passMin == null ? null : (summary.passMin * 100).toFixed(1)
  if (pass === null) return []
  return [
    t('summary.tipCompliance', { level: levelName, pass }),
    t('summary.tipComplianceNote'),
  ]
}

function QComplianceCard({ label, status, hint, tip }: {
  label: string; status: string; hint?: string
  /** The band this PASS / FAIL was decided on. A verdict with no number
   *  beside it cannot be checked, and this is the first place anyone looks
   *  when a lot they expected to pass does not. */
  tip?: string[]
}) {
  const tone =
    status === 'PASS' ? 'text-success' :
    status === 'N/A' ? 'text-text-muted' : 'text-error'
  return (
    <div className="bg-bg-card p-4">
      <Tip lines={tip} className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">{label}</Tip>
      <div className={`mt-1 font-heading text-2xl font-bold ${tone}`}>{status}</div>
      <StatusBadge status={status} />
      {status === 'N/A' && hint && (
        <div className="mt-2 text-[11px] text-text-muted leading-tight">{hint}</div>
      )}
    </div>
  )
}


export default function ReviewPage() {
  const { t } = useTranslation('review')
  const L = useLevelNames()
  const navigate = useNavigate()
  const location = useLocation()
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin')
  const [lots, setLots] = useState<HistoryRow[]>([])
  const [filter, setFilter] = useState<LotFilter>(EMPTY_FILTER)
  const [selectedLotId, setSelectedLotId] = useState<number | null>(null)
  // Held separately from `lots` so the not-reviewed banner survives even after a
  // server-side search replaces the list with a subset that excludes it.
  const [selectedLot, setSelectedLot] = useState<HistoryRow | null>(null)
  const [summary, setSummary] = useState<LotReviewSummary | null>(null)
  // Per-electrical-item yield matrix (每片 × 每參數 × CP/TMTT/特規) — the 徐州 layout.
  const [matrix, setMatrix] = useState<ReviewMatrix | null>(null)
  const [loading, setLoading] = useState(true)
  const [reviewing, setReviewing] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  // Set when the server refuses to re-judge a confirmed lot without `force`.
  // Holds what would be undone, so the dialog can name it.
  // `verdict` is the confirmation that would be withdrawn, or null when the
  // lot was judged but never signed off — both are re-reviews and both ask
  // first, but only one of them undoes someone's decision.
  const [rejudge, setRejudge] = useState<{ verdict: string | null } | null>(null)
  // Bumped after every run so the history panel refetches rather than showing
  // the list as it was before this review added to it.
  const [historyKey, setHistoryKey] = useState(0)
  // Batch review (批量審核)
  const [batchOpen, setBatchOpen] = useState(false)
  const [batchLots, setBatchLots] = useState<HistoryRow[]>([])
  const [batchSelected, setBatchSelected] = useState<Set<number>>(new Set())
  const [batchRunning, setBatchRunning] = useState(false)
  const [batchDone, setBatchDone] = useState<{ reviewed: number; failed: number } | null>(null)
  // Set when 執行審核 is pressed on a selection that contains lots already
  // judged. Holds the breakdown the warning needs to be specific.
  const [batchWarn, setBatchWarn] = useState<{ rejudge: HistoryRow[]; confirmed: HistoryRow[] } | null>(null)

  const restoredRef = useRef(false)
  useEffect(() => {
    const restoredLotId: number | undefined = location.state?.lotId
    getHistory({ ...filter, pageSize: 50 })
      .then(res => {
        setLots(res.items)
        const restored = restoredRef.current || !restoredLotId
          ? undefined
          : res.items.find(l => l.id === restoredLotId)
        restoredRef.current = true
        // Narrowing to a single lot IS picking it. 批號 and 批次 name the same
        // thing, so asking the user to choose again from a one-item list reads
        // as the filter having found nothing — the dropdown opens on one row
        // they already chose, and the page below still says "select a lot".
        const only = res.items.length === 1 ? res.items[0] : undefined
        const pick = restored ?? only
        if (pick) {
          setSelectedLot(pick)
          loadResults(pick.id)
        } else {
          setLoading(false)
        }
      })
      .catch(() => setLoading(false))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filter])

  function clearSelection() {
    setSelectedLotId(null)
    setSelectedLot(null)
    setSummary(null)
    setMatrix(null)
  }

  // Server-side lot search: fetch from the API as the user types so the picker
  // reaches every lot, not just the initial page. Debounced inside the select.
  const handleLotSearch = useCallback((query: string) => {
    getHistory({ ...filter, search: query, pageSize: 50 })
      .then(res => setLots(res.items))
      .catch(() => { /* keep the current list on a failed search */ })
  }, [filter])

  // Review is run manually via the "執行審核" button — selecting a lot only
  // loads whatever results already exist. Un-reviewed lots show N/A yields and
  // a banner prompting the user to run the review.
  const loadResults = async (lotDbId: number) => {
    setSelectedLotId(lotDbId)
    setError('')
    setLoading(true)
    try {
      const data = await getLotResults(lotDbId)
      setSummary(data)
      const m = await getReviewMatrix(lotDbId).catch(() => null)
      setMatrix(m)
    } catch {
      setSummary(null)
      setMatrix(null)
    } finally {
      setLoading(false)
    }
  }

  /**
   * Run the review, and handle the one refusal the page is expected to resolve.
   *
   * A lot nobody has signed off re-judges freely — that is ordinary work. A lot
   * someone confirmed comes back 409 with their verdict in the body, and the
   * dialog states what would be undone before anything is. Either way the run
   * lands in the lot's judgement history with the ruleset version behind it.
   */
  const handleRunReview = async (opts: { force?: boolean; reason?: string } = {}) => {
    if (selectedLotId === null) return
    setReviewing(true)
    setError('')
    setNotice('')
    try {
      const res = await executeReview(selectedLotId, opts)
      setLots(prev => prev.map(l => l.id === selectedLotId ? { ...l, reviewed: true } : l))
      setSelectedLot(prev => prev && prev.id === selectedLotId ? { ...prev, reviewed: true } : prev)
      setRejudge(null)
      if (res.withdrewConfirmation) {
        setNotice(t('rejudge.withdrew', { verdict: t(`judge.${res.withdrewConfirmation}`) }))
      }
      setHistoryKey(k => k + 1)
      await loadResults(selectedLotId)
    } catch (err: unknown) {
      if (err instanceof ApiError && err.code() === 'confirmed_lot_rejudge') {
        // Reached when the lot was confirmed in another tab between the page
        // loading and the button being pressed; the usual path is the check
        // below, before anything is sent.
        const d = err.detail as { confirmedJudgement: string }
        setRejudge({ verdict: d.confirmedJudgement })
      } else {
        setError(err instanceof Error ? err.message : 'Review failed')
      }
    } finally {
      setReviewing(false)
    }
  }

  /**
   * The gate in front of 執行審核.
   *
   * A first review has nothing to overwrite and runs straight away. A second
   * one replaces the verdict on record, so it says so first — and if someone
   * had signed the lot off, it says that their sign-off goes with it. Both
   * cases want the same thing from the user: a reason, which is the only part
   * of "why did this lot start passing" that the system cannot work out later.
   */
  const askThenRun = () => {
    if (selectedLotId === null) return
    // Only a stored verdict is something to overwrite. `summary.judgement` is
    // filled in for an unreviewed lot too — a live reading so the bar is not
    // blank — so its presence says nothing about whether a judgement is on
    // record, and reading it as one put the "this replaces the verdict"
    // dialog in front of every first review.
    const alreadyJudged = !!summary?.confirmedJudgement
      || (summary?.reviewed ?? selectedLot?.reviewed ?? false)
    if (!alreadyJudged) {
      handleRunReview()
      return
    }
    setRejudge({ verdict: summary?.confirmedJudgement ?? null })
  }

  const handleRowClick = (waferId: string) => {
    if (selectedLotId !== null) {
      navigate(`/review/${selectedLotId}/wafer/${waferId}`)
    }
  }

  // --- Batch review (批量審核) ---
  const openBatch = async () => {
    setBatchOpen(true)
    setBatchDone(null)
    try {
      const res = await getHistory({ pageSize: 500 })
      setBatchLots(res.items)
      // Pre-select every un-reviewed lot — the common "review everything" case.
      setBatchSelected(new Set(res.items.filter(l => l.reviewed === false).map(l => l.id)))
    } catch {
      setBatchLots([])
      setBatchSelected(new Set())
    }
  }

  const toggleBatch = (id: number) => setBatchSelected(prev => {
    const n = new Set(prev)
    if (n.has(id)) n.delete(id); else n.add(id)
    return n
  })

  const selectAllUnreviewed = () =>
    setBatchSelected(new Set(batchLots.filter(l => l.reviewed === false).map(l => l.id)))

  /**
   * The same gate as the single-lot button, applied to a selection.
   *
   * A bulk run is where a changed limit is most likely to move verdicts
   * nobody is looking at, so the warning names how many are re-judges and
   * which ruleset version they currently stand on. Confirmed lots are counted
   * separately because the server skips them outright — withdrawing someone's
   * sign-off is not something a bulk convenience should do.
   */
  const askThenRunBatch = () => {
    const chosen = batchLots.filter(l => batchSelected.has(l.id))
    const rejudge = chosen.filter(l => l.reviewed !== false && !l.confirmed)
    const confirmed = chosen.filter(l => !!l.confirmed)
    if (rejudge.length === 0 && confirmed.length === 0) {
      runBatch()
      return
    }
    setBatchWarn({ rejudge, confirmed })
  }

  const runBatch = async () => {
    const ids = [...batchSelected]
    if (ids.length === 0) return
    setBatchWarn(null)
    setBatchRunning(true)
    setBatchDone(null)
    try {
      const res = await executeBatchReview(ids)
      setBatchDone({ reviewed: res.reviewed, failed: res.failed })
      const reviewedIds = new Set(res.results.filter(r => r.success).map(r => r.lotId))
      const markReviewed = (l: HistoryRow) => reviewedIds.has(l.id) ? { ...l, reviewed: true } : l
      setBatchLots(prev => prev.map(markReviewed))
      setLots(prev => prev.map(markReviewed))
      setSelectedLot(prev => prev && reviewedIds.has(prev.id) ? { ...prev, reviewed: true } : prev)
      if (selectedLotId !== null && reviewedIds.has(selectedLotId)) await loadResults(selectedLotId)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Batch review failed')
    } finally {
      setBatchRunning(false)
    }
  }

  const wafers = summary?.wafers || []
  const notReviewed = selectedLot?.reviewed === false
  const hasMatrix = !!(matrix && matrix.params.length > 0)

  // Export the per-electrical-item matrix (每片 × 每參數 × CP/TMTT/特規) — the data
  // that lets a supplier see exactly which item drifted.
  const handleExportCsv = () => {
    if (!matrix) return
    const headers = [t('table.waferId'), t('table.bin1Yield')]
    matrix.params.forEach((p) =>
      headers.push(`${p} ${L.cp}`, `${p} ${L.tmtt}`, `${p} ${L.special}`))
    const rows = matrix.wafers.map((w) => {
      const row: (string | number)[] = [w.waferId, `${w.bin1Yield.toFixed(2)}%`]
      w.cells.forEach((c) => row.push(formatYield(c.q1), formatYield(c.q2), formatYield(c.q3)))
      return row
    })
    downloadCsv(`review_${summary?.lotId ?? 'lot'}.csv`, [headers, ...rows])
  }

  // 強茂's 「<lot>批良率結果.xlsx」 (CP Yield / CP ELEC Summary / Yield Result).
  const handleExportReport = async () => {
    if (selectedLotId === null) return
    try { await downloadYieldReport(selectedLotId) } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const handleExportPdf = () => {
    if (!matrix) return
    const topHeader = matrix.params
      .map((p) => `<th colspan="3">${p}</th>`)
      .join('')
    const subHeader = matrix.params
      .map(() => `<th>${L.cp}</th><th>${L.tmtt}</th><th>${L.special}</th>`).join('')
    const body = matrix.wafers.map((w) => {
      const cells = w.cells
        .map((c) => `<td>${formatYield(c.q1)}</td><td>${formatYield(c.q2)}</td><td>${formatYield(c.q3)}</td>`)
        .join('')
      return `<tr><td>${w.waferId}</td><td>${w.bin1Yield.toFixed(2)}%</td>${cells}</tr>`
    }).join('')
    const html = `<table>
      <thead>
        <tr><th rowspan="2">${t('table.waferId')}</th><th rowspan="2">${t('table.bin1Yield')}</th>${topHeader}</tr>
        <tr>${subHeader}</tr>
      </thead>
      <tbody>${body}</tbody>
    </table>`
    printToPdf(`${t('title')} - ${summary?.lotId ?? ''}`, html)
  }

  return (
    <div className="p-12">
      <PageHeader
        titleAfter={
          <InfoHint
            title={t('specSource.title')}
            lines={t('specSource.lines', { returnObjects: true }) as string[]}
          />
        }
        title={t('title')}
        actions={
          <>
            {/* Five same-weight buttons read as a list of equals, and only one
                of them is what the page is for. Three now: what this lot was
                judged against, the occasional actions, and the action.

                批量審核 sits in the overflow with the exports rather than beside
                執行審核 on purpose — it is the one control here that does not
                act on the selected lot at all. */}
            {selectedLotId !== null && (
              <JudgementHistory key={historyKey} lotId={selectedLotId} />
            )}
            <OverflowMenu
              size="trigger"
              label={t('more')}
              items={[
                { icon: <FileText size={14} />, label: t('exportCsv'),
                  onClick: handleExportCsv, disabled: !hasMatrix },
                { icon: <FileText size={14} />, label: t('exportPdf'),
                  onClick: handleExportPdf, disabled: !hasMatrix },
                { icon: <FileText size={14} />, label: t('exportReport'),
                  onClick: handleExportReport, disabled: !hasMatrix || selectedLotId === null },
                { icon: <Layers size={14} />, label: t('batch.button'),
                  onClick: openBatch },
              ]}
            />
            <button
              type="button"
              onClick={askThenRun}
              disabled={reviewing || selectedLotId === null}
              className="bg-accent px-5 py-2.5 font-heading text-[11px] font-bold uppercase tracking-[1px] text-white hover:bg-accent/90 disabled:opacity-50"
            >
              {reviewing ? t('running') : t('runReview')}
            </button>
          </>
        }
      />

      {/* Batch review modal (批量審核) */}
      {batchOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={() => !batchRunning && setBatchOpen(false)}>
          <div className="w-[520px] max-h-[80vh] flex flex-col bg-bg-card shadow-xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between px-5 py-3.5 border-b border-border-light">
              <h3 className="font-heading font-bold">{t('batch.title')}</h3>
              <button onClick={() => !batchRunning && setBatchOpen(false)} className="text-text-muted hover:text-text-primary"><X size={18} /></button>
            </div>
            <div className="flex items-center justify-between px-5 py-2.5 bg-bg-page text-[12px]">
              <button onClick={selectAllUnreviewed} className="text-accent font-semibold hover:underline">{t('batch.selectUnreviewed')}</button>
              <span className="text-text-muted">{t('batch.selectedCount', { count: batchSelected.size })}</span>
            </div>
            <ul className="flex-1 overflow-y-auto">
              {batchLots.length === 0 ? (
                <li className="px-5 py-6 text-center text-text-muted text-sm">{t('batch.noLots')}</li>
              ) : batchLots.map(lot => (
                <li
                  key={lot.id}
                  onClick={() => toggleBatch(lot.id)}
                  className="flex items-center gap-3 px-5 py-2.5 border-t border-border-light cursor-pointer hover:bg-bg-page text-[13px]"
                >
                  <span className={`flex h-4 w-4 items-center justify-center border ${batchSelected.has(lot.id) ? 'bg-accent border-accent text-white' : 'border-border-light'}`}>
                    {batchSelected.has(lot.id) && <Check size={12} />}
                  </span>
                  <span className="flex-1 truncate">{lot.vendor} / {lot.product} / {lotCode(lot)}</span>
                  {/* Which ruleset this lot currently stands judged against.
                      A bulk re-review should say what it is about to measure
                      against before it runs, not afterwards. */}
                  {lot.ruleVersion != null && (
                    <span className="flex-shrink-0 font-mono text-[11px] tabular-nums text-text-muted">
                      v{lot.ruleVersion}
                    </span>
                  )}
                  {lot.rulesChanged && (
                    <span className="flex-shrink-0 bg-badge-warn px-1.5 py-0.5 text-[10px] font-bold text-warning"
                          title={t('rulesChangedBadgeTip')}>
                      {t('rulesChangedBadge')}
                    </span>
                  )}
                  {lot.confirmed && (
                    <span className="flex-shrink-0 border border-border-light px-1.5 py-0.5 text-[10px] font-bold text-text-secondary">
                      {t('batch.confirmedBadge')}
                    </span>
                  )}
                  {lot.reviewed === false
                    ? <span className="flex-shrink-0 bg-badge-warn px-1.5 py-0.5 text-[10px] font-bold text-warning">{t('notReviewedBadge')}</span>
                    : <StatusBadge status={lot.status} />}
                </li>
              ))}
            </ul>
            <div className="flex items-center justify-between gap-3 px-5 py-3.5 border-t border-border-light">
              <span className="text-[12px] text-text-secondary">
                {batchDone && t('batch.result', { reviewed: batchDone.reviewed, failed: batchDone.failed })}
              </span>
              <button
                onClick={askThenRunBatch}
                disabled={batchRunning || batchSelected.size === 0}
                className="flex items-center gap-1.5 bg-accent px-5 py-2 font-heading text-[11px] font-bold uppercase tracking-[1px] text-white hover:bg-accent/90 disabled:opacity-50"
              >
                {batchRunning ? <Loader2 size={14} className="animate-spin" /> : <Layers size={14} />}
                {batchRunning ? t('batch.running') : t('batch.run', { count: batchSelected.size })}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Over the batch modal, not instead of it: cancelling goes back to the
          selection the user built rather than throwing it away. */}
      {batchWarn && (
        <BatchRejudgeDialog
          rejudge={batchWarn.rejudge}
          confirmed={batchWarn.confirmed}
          onCancel={() => setBatchWarn(null)}
          onConfirm={runBatch}
        />
      )}

      {error && (
        <div className="mt-4 bg-badge-fail text-error text-sm px-4 py-2.5 font-medium">{error}</div>
      )}
      {notice && (
        <div className="mt-4 flex items-start gap-2.5 border border-warning/40 bg-badge-warn px-4 py-3 text-[13px] text-warning">
          <AlertTriangle size={16} className="mt-0.5 flex-shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* Re-judging a lot someone signed off is allowed, but not by accident:
          the dialog names whose verdict goes and asks why, and the reason is
          what the judgement history and the audit log will carry. */}
      {rejudge && (
        <RejudgeDialog
          verdict={rejudge.verdict}
          ruleVersion={selectedLot?.ruleVersion ?? null}
          busy={reviewing}
          onCancel={() => setRejudge(null)}
          onConfirm={(reason) => handleRunReview({ force: true, reason })}
        />
      )}

      {/* Filter down to a lot, then pick it — all on one line */}
      {/* The lot picker is what the page below actually reads, so a filter
          change that excludes the chosen lot has to clear it — otherwise the
          bar says 1ACX02 while the results say 1B4G01 and the page contradicts
          itself. "Clear filters" clears the choice with them. */}
      <LotFilterBar
        value={filter}
        onChange={setFilter}
        selected={selectedLot}
        onClearSelection={clearSelection}
        className="mt-7"
      >
        <FilterField label={t('lotLabel')}>
          <LotSearchSelect
            lots={lots}
            selectedLotId={selectedLotId}
            selectedLot={selectedLot}
            placeholder={t('selectLot')}
            onSelect={(lot) => { setSelectedLot(lot); loadResults(lot.id) }}
            onSearch={handleLotSearch}
            notReviewedLabel={t('notReviewedBadge')}
            showSite={isAdmin}
            className="w-[400px]"
          />
        </FilterField>
      </LotFilterBar>

      {/* Not-reviewed warning — explains why Q yields are N/A */}
      {notReviewed && (
        <div className="mt-4 flex items-start gap-2.5 border border-warning/40 bg-badge-warn px-4 py-3 text-[13px] text-warning">
          <AlertTriangle size={16} className="mt-0.5 flex-shrink-0" />
          <span>{t('notReviewedHint')}</span>
        </div>
      )}

      {/* No rules on this product. Said once, here, rather than left to be
          inferred from three N/A cards — running the review and getting N/A
          back reads as a failure when it is simply that nobody has written
          limits for this product yet, which is the normal state for a vendor
          still being brought in. */}
      {summary && summary.ruleCount === 0 && (
        <div className="mt-4 flex items-start gap-2.5 border border-border-light
                        bg-bg-card px-4 py-3 text-[13px] text-text-secondary">
          <Info size={16} className="mt-0.5 flex-shrink-0 text-text-muted" />
          <span className="flex-1">
            {t('noRulesHint', { product: summary.product || '—' })}
          </span>
          <button onClick={() => navigate('/settings?tab=rules')}
                  className="flex-shrink-0 border border-border-light px-2.5 py-1
                             text-[12px] text-text-tertiary
                             hover:border-accent hover:text-accent">
            {t('noRulesAction')}
          </button>
        </div>
      )}

      {/* A verdict is stored, not recomputed. 徐州 added rules, looked at a
          lot already reviewed, saw the same result and concluded the rules
          did not reach CP 審核. This says what happened and leaves the
          re-review to them — the button goes through the same confirmation
          as the one in the header, so a signed-off lot is still asked about. */}
      {summary && summary.reviewed && summary.rulesChanged && (
        <div className="mt-4 flex items-start gap-2.5 border border-warning/40
                        bg-badge-warn px-4 py-3 text-[13px] text-text-secondary">
          <AlertTriangle size={16} className="mt-0.5 flex-shrink-0 text-warning" />
          <span className="flex-1">
            {t('rulesChangedHint', {
              version: summary.ruleVersion ?? '—', product: summary.product || '—',
            })}
          </span>
          <button onClick={askThenRun}
                  disabled={reviewing}
                  className="flex-shrink-0 border border-warning/50 px-2.5 py-1 text-[12px]
                             text-warning hover:bg-warning/10 disabled:opacity-50">
            {t('rulesChangedAction')}
          </button>
        </div>
      )}

      {loading ? (
        <div className="mt-10 flex flex-col items-center gap-3">
          <Loader2 size={32} className="animate-spin text-accent" />
          {reviewing && (
            <span className="text-[13px] text-text-secondary">{t('autoRunning')}</span>
          )}
        </div>
      ) : summary ? (
        <>
          {/* The verdict and the sign-off, above the numbers that produced it. */}
          {selectedLotId !== null && (
            <JudgementBar
              lotId={selectedLotId}
              summary={summary}
              onChange={() => loadResults(selectedLotId)}
            />
          )}

          {/* Summary Cards */}
          {/* Five tiles no longer fit one row on a laptop, so they wrap rather
              than squeezing each other thin. */}
          <div className="mt-5 grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
            <div className="bg-bg-card p-4">
              <span className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">{t('summary.avgYield')}</span>
              <div className="mt-1 font-heading text-2xl font-bold text-text-primary">{summary.avgYield.toFixed(2)}%</div>
              <span className="text-[12px] font-semibold text-success">{t('summary.wafersPassed', { count: summary.waferCount })}</span>
            </div>
            <div className="bg-bg-card p-4">
              <span className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">{t('summary.waferCount')}</span>
              <div className="mt-1 font-heading text-2xl font-bold text-text-primary">{summary.waferCount}</div>
              <span className="text-[12px] text-text-secondary">{t('summary.totalDies', { total: summary.totalDies.toLocaleString() })}</span>
            </div>
            {/* Each card says what it was measured against. "FAIL" on its own
                sends people hunting for the rule in another screen. */}
            <QComplianceCard label={t('summary.q1')} status={summary.q1Compliance}
                             tip={complianceTip(t, L.cp, summary)} />
            <QComplianceCard label={t('summary.q2')} status={summary.q2Compliance}
                             hint={t('q2NotConfigured')}
                             tip={complianceTip(t, L.tmtt, summary)} />
            <QComplianceCard label={t('summary.q3')} status={summary.q3Compliance}
                             hint={t('q3NotConfigured')}
                             tip={complianceTip(t, L.special, summary)} />
          </div>

          {/* 強茂: one chip, several finished products, each judged on its own. */}
          {selectedLotId !== null && <PatPanel lotId={selectedLotId} refreshKey={summary} />}
          {selectedLotId !== null && <GroupResults lotId={selectedLotId} refreshKey={summary} />}

          {/* Overview Table — per-wafer BIN1 + status only. Per-item Q yields
              live in the matrix below (no misleading combined yield here). */}
          <div className="mt-5 bg-bg-card p-6">
            <h3 className="mb-4 font-heading font-bold">{t('table.title')}</h3>
            <table className="w-full">
              <thead>
                <tr>
                  <th className="pb-3 text-left text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">{t('table.waferId')}</th>
                  <th className="pb-3 text-left text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">{t('table.dieCount')}</th>
                  <th className="pb-3 text-left text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">{t('table.bin1Yield')}</th>
                  <th className="pb-3 text-left text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">{t('table.status')}</th>
                  <th className="pb-3 w-8"></th>
                </tr>
              </thead>
              <tbody>
                {wafers.map((wafer) => (
                  <tr
                    key={wafer.waferId}
                    onClick={() => handleRowClick(wafer.waferId)}
                    className="cursor-pointer border-t border-border-light hover:bg-bg-page"
                  >
                    <td className="py-2.5 text-[13px] font-semibold text-text-primary">{wafer.waferId}</td>
                    <td className="py-2.5 text-[13px] text-text-primary">{wafer.dieCount}</td>
                    <td className={`py-2.5 text-[13px] font-semibold ${yieldColor(wafer.bin1Yield, summary.passMin, summary.warnMin)}`}>{wafer.bin1Yield.toFixed(2)}%</td>
                    <td className="py-2.5"><StatusBadge status={wafer.status as WaferStatus} /></td>
                    <td className="py-2.5 text-text-muted"><ChevronRight size={16} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Per-Electrical-Item Yield Matrix — one row per wafer, CP/TMTT/特規 per
              parameter. Mirrors the original CP-review spreadsheet: a drifting
              item shows in its own cell instead of collapsing to a combined %. */}
          {hasMatrix && (
            <div className="mt-5 bg-bg-card p-6">
              <h3 className="mb-1 font-heading font-bold">{t('matrix.title')}</h3>
              <p className="mb-4 text-[12px] text-text-muted">{t('matrix.hint')}</p>
              <div className="overflow-x-auto">
                <table className="border-collapse text-[12px]">
                  <thead>
                    <tr>
                      <th rowSpan={2} className="sticky left-0 z-10 bg-bg-card border-b border-border-light px-3 py-2 text-left font-bold text-text-tertiary whitespace-nowrap">{t('table.waferId')}</th>
                      <th rowSpan={2} className="border-b border-border-light px-3 py-2 text-right font-bold text-text-tertiary whitespace-nowrap">{t('table.bin1Yield')}</th>
                      {matrix!.params.map((p) => (
                        <th key={p} colSpan={3} className="border-b border-l border-border-light px-3 py-1.5 text-center font-bold text-text-secondary whitespace-nowrap">{p}</th>
                      ))}
                    </tr>
                    <tr>
                      {matrix!.params.map((p) => (
                        <Fragment key={p}>
                          {/* nowrap on all three: the group header above spans
                              them, so the browser squeezes whichever sub-column
                              is narrowest — 特規 is two characters and was being
                              broken onto two lines, which read as a layout bug
                              rather than as a column that happened to be tight. */}
                          <th className="whitespace-nowrap border-b border-l border-border-light px-2 py-1 text-right font-medium text-text-muted">{L.cp}</th>
                          <th className="whitespace-nowrap border-b border-border-light px-2 py-1 text-right font-medium text-text-muted">{L.tmtt}</th>
                          <th className="whitespace-nowrap border-b border-border-light px-2 py-1 text-right font-medium text-text-muted">{L.special}</th>
                        </Fragment>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {matrix!.wafers.map((w) => (
                      <tr key={w.waferId} className="border-t border-border-light hover:bg-bg-page">
                        <td className="sticky left-0 z-10 whitespace-nowrap bg-bg-card px-3 py-1.5 font-semibold text-text-primary">{w.waferId}</td>
                        <td className={`px-3 py-1.5 text-right font-semibold ${yieldColor(w.bin1Yield, summary.passMin, summary.warnMin)}`}>{w.bin1Yield.toFixed(2)}%</td>
                        {w.cells.map((c, i) => (
                          <Fragment key={matrix!.params[i]}>
                            <Tip as="td" lines={limitTip(matrix!.limits?.[i], 'q1', t, L.cp, c)}
                                 className={`whitespace-nowrap border-l border-border-light px-2 py-1.5 text-right tabular-nums ${matrixCellClass(c.q1, summary.passMin, summary.warnMin)}`}>{formatYield(c.q1)}</Tip>
                            <Tip as="td" lines={limitTip(matrix!.limits?.[i], 'q2', t, L.tmtt, c)}
                                 className={`whitespace-nowrap px-2 py-1.5 text-right tabular-nums ${matrixCellClass(c.q2, summary.passMin, summary.warnMin)}`}>{formatYield(c.q2)}</Tip>
                            <Tip as="td" lines={limitTip(matrix!.limits?.[i], 'q3', t, L.special, c)}
                                 className={`whitespace-nowrap px-2 py-1.5 text-right tabular-nums ${matrixCellClass(c.q3, summary.passMin, summary.warnMin)}`}>{formatYield(c.q3)}</Tip>
                          </Fragment>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      ) : (
        <div className="mt-10 text-center text-text-muted">
          {t('selectLotPrompt')}
        </div>
      )}
    </div>
  )
}

/**
 * The confirmation shown before re-judging a lot someone has already signed off.
 *
 * Not the shared ConfirmDialog: this one needs a reason field. A re-judge that
 * flips HOLD to PASS is legitimate often enough that refusing it would be
 * wrong, and suspicious often enough that "why" has to be asked at the moment
 * it happens — afterwards nobody remembers.
 */
function RejudgeDialog({
  verdict,
  ruleVersion,
  busy,
  onCancel,
  onConfirm,
}: {
  /** The confirmation this run would withdraw, or null if nobody signed off. */
  verdict: string | null
  /** The ruleset the lot currently stands judged against. */
  ruleVersion: number | null
  busy: boolean
  onCancel: () => void
  onConfirm: (reason: string) => void
}) {
  const { t } = useTranslation('review')
  const [reason, setReason] = useState('')

  return createPortal(
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40"
      onClick={() => !busy && onCancel()}
    >
      <div className="w-[460px] bg-bg-card shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3 px-5 pt-4">
          <div className="flex min-w-0 items-start gap-2.5">
            <AlertTriangle size={17} className="mt-0.5 shrink-0 text-warning" />
            <div className="font-heading text-[15px] font-bold text-text-primary">
              {verdict ? t('rejudge.titleConfirmed') : t('rejudge.title')}
            </div>
          </div>
          <button onClick={() => !busy && onCancel()} className="shrink-0 text-text-muted hover:text-text-primary">
            <X size={17} />
          </button>
        </div>

        <div className="px-5 py-3 text-[12.5px] leading-relaxed text-text-secondary">
          {verdict
            ? t('rejudge.bodyConfirmed', { verdict: t(`judge.${verdict}`) })
            : t('rejudge.body')}
          {ruleVersion !== null && (
            <div className="mt-2 border-l-2 border-border-light pl-3 text-[12px] text-text-muted">
              {t('rejudge.versionNote', { from: `v${ruleVersion}` })}
            </div>
          )}
        </div>

        <div className="px-5 pb-3">
          <label className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
            {t('rejudge.reasonLabel')}
          </label>
          <textarea
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={2}
            placeholder={t('rejudge.reasonPlaceholder')}
            className="mt-1.5 w-full resize-none border border-border-light bg-bg-page px-3 py-2 text-[13px]
                       text-text-primary outline-none placeholder:text-text-muted focus:border-accent/60"
          />
        </div>

        <div className="flex items-center justify-end gap-1 border-t border-border-light px-5 py-2.5">
          <button
            onClick={onCancel}
            disabled={busy}
            className="px-3 py-1.5 text-[13px] text-text-secondary hover:text-text-primary disabled:opacity-50"
          >
            {t('judge.cancel')}
          </button>
          <button
            onClick={() => onConfirm(reason)}
            disabled={busy}
            className="flex items-center gap-1.5 bg-accent px-4 py-1.5 font-heading text-[12px] font-bold
                       uppercase tracking-[1px] text-white hover:bg-accent/90 disabled:opacity-50"
          >
            {busy && <Loader2 size={13} className="animate-spin" />}
            {t('rejudge.confirm')}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}

/**
 * What a bulk re-review is about to do, stated before it does it.
 *
 * The list is grouped by ruleset version rather than shown lot by lot: with
 * forty lots selected the useful sentence is "32 of these will be re-judged
 * against v3, having been judged on v2", not forty rows nobody reads.
 */
function BatchRejudgeDialog({
  rejudge,
  confirmed,
  onCancel,
  onConfirm,
}: {
  /** Already judged, nobody signed off — these will be re-judged. */
  rejudge: HistoryRow[]
  /** Signed off — the server skips these, and the dialog says so. */
  confirmed: HistoryRow[]
  onCancel: () => void
  onConfirm: () => void
}) {
  const { t } = useTranslation('review')

  const byVersion = new Map<string, number>()
  for (const l of rejudge) {
    const k = l.ruleVersion != null ? `v${l.ruleVersion}` : t('batch.unknownVersion')
    byVersion.set(k, (byVersion.get(k) ?? 0) + 1)
  }

  return createPortal(
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-black/40"
      onClick={onCancel}
    >
      <div className="w-[460px] bg-bg-card shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3 px-5 pt-4">
          <div className="flex min-w-0 items-start gap-2.5">
            <AlertTriangle size={17} className="mt-0.5 shrink-0 text-warning" />
            <div className="font-heading text-[15px] font-bold text-text-primary">
              {t('batch.rejudgeTitle')}
            </div>
          </div>
          <button onClick={onCancel} className="shrink-0 text-text-muted hover:text-text-primary">
            <X size={17} />
          </button>
        </div>

        <div className="px-5 py-3 text-[12.5px] leading-relaxed text-text-secondary">
          {rejudge.length > 0 && (
            <>
              <p>{t('batch.rejudgeBody', { count: rejudge.length })}</p>
              <ul className="mt-2 border-l-2 border-border-light pl-3 text-[12px] text-text-muted">
                {[...byVersion.entries()].map(([v, n]) => (
                  <li key={v} className="tabular-nums">{t('batch.fromVersion', { v, count: n })}</li>
                ))}
              </ul>
            </>
          )}
          {confirmed.length > 0 && (
            <p className={rejudge.length > 0 ? 'mt-3' : ''}>
              {t('batch.confirmedSkipped', { count: confirmed.length })}
            </p>
          )}
        </div>

        <div className="flex items-center justify-end gap-1 border-t border-border-light px-5 py-2.5">
          <button
            onClick={onCancel}
            className="px-3 py-1.5 text-[13px] text-text-secondary hover:text-text-primary"
          >
            {t('judge.cancel')}
          </button>
          <button
            onClick={onConfirm}
            className="flex items-center gap-1.5 bg-accent px-4 py-1.5 font-heading text-[12px] font-bold
                       uppercase tracking-[1px] text-white hover:bg-accent/90"
          >
            <Layers size={13} />
            {t('batch.rejudgeConfirm')}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}
