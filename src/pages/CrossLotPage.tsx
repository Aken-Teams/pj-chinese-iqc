import { useState, useEffect, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, Download, Loader2 } from 'lucide-react'
import PageHeader from '@/components/layout/PageHeader'
import InfoHint from '@/components/ui/InfoHint'
import SearchSelect from '@/components/ui/SearchSelect'
import MultiSelect, { type MultiSelectItem } from '@/components/ui/MultiSelect'
import TrendChart from '@/components/analysis/TrendChart'
import BoxPlotChart from '@/components/analysis/BoxPlotChart'
import YieldLinesChart, { type YieldPoint } from '@/components/analysis/YieldLinesChart'
import SpcChart from '@/components/analysis/SpcChart'
import ChartPanel from '@/components/analysis/ChartPanel'
import AiReading from '@/components/analysis/AiReading'
import { downloadRawData, getCandidateLots, getCrossLot,
         type CandidateLot, type CrossLotResponse } from '@/services/crossLot'
import { getThresholds } from '@/services/review'

const VERDICT_STYLE: Record<string, string> = {
  PASS: 'bg-badge-pass text-success',
  WARN: 'bg-badge-warn text-warning',
  HOLD: 'bg-badge-fail text-error',
}

/**
 * Cross-lot analysis: choose the lots to compare, then read them two ways.
 *
 * Kept apart from 分析 & AI, which answers "what happened in this lot" and is
 * scoped to a single lot throughout. Mixing the two scopes on one screen is what
 * made the old analytics page misread — its SPC chart quietly spanned the whole
 * product while the charts beside it showed one lot.
 *
 * The lots are picked one by one rather than implied by a product, because that
 * is the ask: compare the files I choose. It also allows the comparison a
 * product-keyed page could not — the same parameter across two sibling products
 * from one fab.
 */
export default function CrossLotPage() {
  const { t } = useTranslation('analysis')

  const [vendor, setVendor] = useState('')
  const [product, setProduct] = useState('')
  const [fromDate, setFromDate] = useState('')
  const [toDate, setToDate] = useState('')

  const [candidates, setCandidates] = useState<CandidateLot[] | null>(null)
  const [chosen, setChosen] = useState<number[]>([])
  const [param, setParam] = useState('')
  const [data, setData] = useState<CrossLotResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [thresholds, setThresholds] = useState<{ passMin: number; warnMin: number } | null>(null)
  // 強茂: yields and boxes either per lot or per wafer.
  const [yieldBy, setYieldBy] = useState<'lot' | 'wafer'>('lot')
  const [boxBy, setBoxBy] = useState<'lot' | 'wafer'>('lot')
  const [exporting, setExporting] = useState(false)

  useEffect(() => {
    getThresholds()
      .then((rows) => {
        const own = rows.find((r) => r.domain !== null) ?? rows[0]
        if (own) setThresholds({ passMin: own.passMin, warnMin: own.warnMin })
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    let stale = false
    getCandidateLots()
      .then((list) => {
        if (stale) return
        setCandidates(list)
      })
      .catch(() => { if (!stale) setCandidates([]) })
    return () => { stale = true }
  }, [])


  const all = useMemo(() => candidates ?? [], [candidates])

  // Every option the data offers, never narrowed by the current selection —
  // a list that shrinks to the one thing already picked cannot be undone.
  const vendors = useMemo(
    () => [...new Set(all.map((l) => l.vendor).filter(Boolean))] as string[],
    [all],
  )
  const products = useMemo(
    () => [...new Set(all.filter((l) => !vendor || l.vendor === vendor)
      .map((l) => l.product))].sort(),
    [all, vendor],
  )
  // The lots the filters leave. Both the comparison list and the 批號 shortcut
  // read from this one set, so the shortcut can only ever offer a lot that is
  // actually pickable — offering one the date range excludes would make the
  // field look broken when choosing it did nothing.
  const pool = useMemo(
    () => all
      .filter((l) => !vendor || l.vendor === vendor)
      .filter((l) => !product || l.product === product)
      .filter((l) => !fromDate || (l.date ?? '') >= fromDate)
      .filter((l) => !toDate || (l.date ?? '') <= `${toDate}T23:59:59`),
    [all, vendor, product, fromDate, toDate],
  )

  const lotNumbers = useMemo(
    () => [...new Set(pool.map((l) => l.lot))].sort(),
    [pool],
  )

  const options: MultiSelectItem[] = useMemo(
    () => pool
      // Same shape as the lot picker on the review and compare screens —
      // vendor / product / lot and a verdict. The date and wafer count are on
      // the charts already, and repeating them here made the list hard to scan.
      .map((l) => ({
        value: String(l.lotId),
        label: `${l.vendor} / ${l.product} / ${l.lot}`,
        badge: l.judgement ?? undefined,
        badgeClass: VERDICT_STYLE[l.judgement ?? ''] ?? '',
        keywords: (l.date ?? '').slice(0, 10),
      })),
    [pool],
  )

  // The filters define the pool and the selection lives inside it, so a lot
  // chosen before a filter was applied drops out of the comparison rather than
  // staying in the charts while the filters say otherwise — that is how
  // "已選 6 個批次" survived narrowing all the way down to one lot.
  //
  // Derived rather than pruned in state, so relaxing a filter brings the earlier
  // choices back instead of silently discarding them.
  const active = useMemo(() => {
    const visible = new Set(options.map((o) => Number(o.value)))
    return chosen.filter((id) => visible.has(id))
  }, [options, chosen])

  /** Tick every candidate carrying this lot number, then leave the field
   *  empty so it reads as an action rather than a filter still in force. */
  function addLot(lot: string) {
    if (!lot) return
    const ids = pool.filter((l) => l.lot === lot).map((l) => l.lotId)
    if (ids.length) setChosen((prev) => [...new Set([...prev, ...ids])])
  }

  function clearFilters() {
    setVendor('')
    setProduct('')
    setFromDate('')
    setToDate('')
  }

  useEffect(() => {
    // Clearing the last tick leaves the previous response in state; `shown`
    // below discards it during render instead, because setting state
    // synchronously inside an effect starts a second render pass.
    if (!active.length) return
    let stale = false
    // Deferred past the render that scheduled this effect: setting state in the
    // effect body starts a second pass before the browser paints the first.
    const spinner = window.setTimeout(() => { setLoading(true); setError('') }, 0)
    getCrossLot(active, param, boxBy)
      .then((res) => {
        if (stale) return
        setData(res)
        if (res.params.length && !res.params.includes(param)) setParam(res.params[0])
      })
      .catch((e) => { if (!stale) setError(e instanceof Error ? e.message : String(e)) })
      .finally(() => { if (!stale) setLoading(false) })
    return () => { stale = true; window.clearTimeout(spinner) }
  }, [active, param, boxBy])

  // Nothing ticked means nothing to show, whatever the last response held.
  const shown = active.length ? data : null

  // A pool of one cannot be compared with anything, and the page said nothing
  // about it: 徐州 reported "cannot pick other lots" from exactly that screen.
  // Only worth saying once lots exist at all — an empty database is a
  // different problem, and the charts below already read as empty.
  const hasFilters = !!vendor || !!product || !!fromDate || !!toDate
  const poolWarning = all.length > 0 && options.length < 2
  const uploadTimeOnly = (shown?.trend ?? []).filter((p) => !p.dateIsTestDate).length
  const mixedProducts = (shown?.products ?? []).length > 1

  const yieldPoints: YieldPoint[] = useMemo(() => yieldBy === 'lot'
    ? (shown?.trend ?? []).map((p) => ({
        key: String(p.lotId), label: p.lot, sub: `${p.product ?? ''} · ${(p.date ?? '').slice(0, 10)}`,
        cp: p.q1Yield ?? p.bin1Yield, inner: p.q2Yield ?? null, qc: p.q3Yield ?? null, pat: p.patYield ?? null,
      }))
    : (shown?.waferTrend ?? []).map((w) => ({
        key: `${w.lotId}-${w.wafer}`, label: `${w.lot}#${w.wafer}`, sub: (w.date ?? '').slice(0, 10),
        cp: w.cpYield, inner: w.q2Yield, qc: w.q3Yield, pat: w.patYield,
      })), [shown, yieldBy])

  async function exportRaw() {
    setExporting(true)
    try { await downloadRawData(active) } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally { setExporting(false) }
  }

  return (
    <div className="flex flex-col gap-6 p-9 pl-11">
      <PageHeader
        titleAfter={
          <InfoHint
            title={t('hint.title')}
            lines={t('hint.lines', { returnObjects: true }) as string[]}
          />
        }
        title={t('title')}
        subtitle={t('subtitle')}
      />

      {/* Pinned to the top of the scroll area. The charts below need the full
          width to be readable, which puts the lower ones off-screen — and the
          parameter selector is exactly what someone wants while looking at
          them. Sticky keeps both: wide charts and a selector always in reach.
          The negative margins let the bar span the page padding so nothing
          shows through beside it as content scrolls under. */}
      <div className="sticky top-0 z-30 -ml-11 -mr-9 flex flex-wrap items-end gap-3 border-b border-border-light bg-bg-card py-3 pl-11 pr-9 shadow-sm">
        <Field label={t('filter.vendor')}>
          <SearchSelect items={vendors} value={vendor}
                        onChange={(v) => { setVendor(v); setProduct('') }}
                        placeholder={t('filter.allVendors')} className="w-[118px]" />
        </Field>
        <Field label={t('filter.product')}>
          <SearchSelect items={products} value={product}
                        onChange={setProduct}
                        placeholder={t('filter.allProducts')} className="w-[150px]" />
        </Field>
        {/* Picks a lot INTO the comparison; it does not narrow the pool.
            As a filter it was a trap: 批號 means "the lot I am looking at" on
            every other screen, so people set it here too — and an exact match
            left the comparison list holding the one lot they had just named,
            which is the one thing this page cannot do anything with. The
            manual walked them into it as well, listing 批號 in the filter step.
            Ticking instead serves what they were reaching for: start from the
            lot in question, then add its neighbours. */}
        <Field label={t('filter.lot')}>
          <SearchSelect items={lotNumbers} value="" onChange={addLot}
                        placeholder={t('filter.addLot')} className="w-[150px]" />
        </Field>
        <Field label={t('pick.title')}>
          <MultiSelect
            items={options}
            value={active.map(String)}
            onChange={(next) => setChosen(next.map(Number))}
            placeholder={t('pick.none')}
            summary={(n) => t('pick.chosen', { count: n })}
            selectAllLabel={t('pick.all')}
            clearLabel={t('pick.clear')}
            emptyLabel={t('pick.empty')}
            searchPlaceholder={t('pick.search')}
            className="w-[210px]"
          />
        </Field>
        <Field label={t('filter.param')}>
          <SearchSelect items={data?.params ?? []} value={param} onChange={setParam}
                        placeholder={t('filter.pickParam')}
                        disabled={!data?.params.length} className="w-[160px]" />
        </Field>
        <Field label={t('filter.from')}>
          <input type="date" value={fromDate} onChange={(e) => setFromDate(e.target.value)}
                 className="w-[132px] border border-border-light bg-bg-page px-2 py-2 text-[13px] outline-none focus:border-accent/60" />
        </Field>
        <Field label={t('filter.to')}>
          <input type="date" value={toDate} onChange={(e) => setToDate(e.target.value)}
                 className="w-[145px] border border-border-light bg-bg-page px-2 py-2 text-[13px] outline-none focus:border-accent/60" />
        </Field>
        {loading && <Loader2 size={16} className="mb-2 animate-spin text-accent" />}
        <button type="button" onClick={exportRaw} disabled={!active.length || exporting}
                title={t('raw.hint')}
                className="mb-0.5 ml-auto flex items-center gap-1.5 border border-border-light bg-bg-card px-3 py-2 text-[12px] text-text-secondary hover:border-accent hover:text-accent disabled:opacity-40">
          {exporting ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}
          {t('raw.button')}
        </button>
      </div>

      {error && (
        <div className="bg-badge-fail px-4 py-2.5 text-sm font-medium text-error">{error}</div>
      )}

      {poolWarning && (
        <div className="flex items-center gap-3 bg-badge-warn px-4 py-2.5 text-sm text-warning">
          <AlertTriangle size={15} className="flex-shrink-0" />
          <span>
            {options.length === 1 ? t('pool.one') : t('pool.none')}
          </span>
          {hasFilters && (
            <button onClick={clearFilters}
                    className="ml-auto flex-shrink-0 font-medium underline underline-offset-2 hover:no-underline">
              {t('pool.clear')}
            </button>
          )}
        </div>
      )}

      {/* The two charts the requirements name, each across the full width. Side
          by side they fell below the width their own contents need and grew
          horizontal scrollbars, which costs more than the scrolling it saved:
          75 control points and a row of boxes both need room to be read. */}
      <ChartPanel title={t('spc.title')} desc={t('spc.desc')}>
        {shown?.spc
          ? <SpcChart spc={shown.spc} paramName={param} unit={shown.boxes[0]?.unit} />
          : <p className="py-10 text-center text-sm text-text-muted">{t('spc.tooFew')}</p>}
      </ChartPanel>

      <ChartPanel title={t('box.title')} desc={t('box.desc')}
                  notes={<ByToggle value={boxBy} onChange={setBoxBy} t={t} />}>
        <BoxPlotChart boxes={shown?.boxes ?? []} paramName={param} />
      </ChartPanel>

      {/* 強茂: CP / 內規 / QC / PAT yields, per lot or per wafer. */}
      <ChartPanel title={t('yields.title')} desc={t('yields.desc')}
                  notes={<ByToggle value={yieldBy} onChange={setYieldBy} t={t} />}>
        <YieldLinesChart points={yieldPoints} />
      </ChartPanel>

      {/* Below the two the requirements name: this one does not read the
          parameter selector, and it answers acceptance rather than process
          behaviour. Kept compact — it is context for the charts above. */}
      <ChartPanel
        title={t('trend.title')}
        desc={t('trend.desc')}
        notes={
          <>
            {mixedProducts && (
              <span className="text-[12px] text-warning">
                {t('trend.mixedProducts', { count: (shown?.products ?? []).length })}
              </span>
            )}
            {uploadTimeOnly > 0 && (
              <span className="text-[12px] text-warning">
                {t('trend.noTestDate', { count: uploadTimeOnly })}
              </span>
            )}
          </>
        }
      >
        <TrendChart points={shown?.trend ?? []}
                    passMin={thresholds?.passMin} warnMin={thresholds?.warnMin} />
      </ChartPanel>

      {/* Below the charts, not above: the reading is an interpretation of what
          is already on screen, and putting it first would invite reading the
          conclusion without the evidence. */}
      <AiReading lotIds={active} paramName={param} />

    </div>
  )
}

function ByToggle({ value, onChange, t }: {
  value: 'lot' | 'wafer'; onChange: (v: 'lot' | 'wafer') => void; t: (k: string) => string
}) {
  return (
    <span className="flex border border-border-light text-[11px]">
      {(['lot', 'wafer'] as const).map((v) => (
        <button key={v} type="button" onClick={() => onChange(v)}
                className={`px-2 py-0.5 ${value === v ? 'bg-accent text-white' : 'text-text-secondary hover:text-accent'}`}>
          {t(`by.${v}`)}
        </button>
      ))}
    </span>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
        {label}
      </label>
      {children}
    </div>
  )
}
