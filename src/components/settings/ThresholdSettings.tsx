import { useState, useEffect, useRef, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { createPortal } from 'react-dom'
import { Loader2, Check, Plus, X } from 'lucide-react'
import {
  getThresholds, updateThreshold, deleteThreshold, type ReviewThreshold,
} from '@/services/review'
import { getVendors, type Vendor } from '@/services/vendors'
import { siteLabel } from '@/config/sites'
import { useLevelNames } from '@/i18n/levels'
import InfoHint from '@/components/ui/InfoHint'
import Select from '@/components/ui/Select'
import Tip from '@/components/ui/Tip'

/**
 * The PASS / WARN cut-offs, one line per site.
 *
 * These were the literals 95 and 98 written into two routers, and matched
 * neither site: 無錫's own rule is 90 / 80. Each site keeps its own row so one
 * can move without disturbing the other.
 *
 * Kept to a single strip on purpose — it is a two-number setting sitting above
 * the rules it governs, not a section of its own. The reasoning lives in the
 * hint rather than in paragraphs around the inputs, and Save appears only once
 * a value has actually changed.
 *
 * Percentages on screen, fractions on the wire: the API works in 0..1 because
 * that is what a yield is.
 *
 * Beneath each site sit its vendor bars. 徐州 accept 捷捷微 at 特規 ≥ 97% and
 * 祥瑞微 at ≥ 95% — the same grade, a different number per vendor, over and
 * above the site's own bands. They are shown under the site they belong to
 * rather than in a section of their own, because that is the thing they
 * modify.
 */
export default function ThresholdSettings({ open, onClose }: {
  open: boolean
  onClose: () => void
}) {
  const { t } = useTranslation('settings')
  const L = useLevelNames()
  const [rows, setRows] = useState<ReviewThreshold[] | null>(null)
  const [vendors, setVendors] = useState<Vendor[]>([])
  const [saving, setSaving] = useState<string | null>(null)
  const [saved, setSaved] = useState<string | null>(null)
  const [error, setError] = useState('')

  const original = useRef<Record<string, ReviewThreshold>>({})

  // A row is identified by all three parts of its key, so a site and its
  // vendor bars never collide in the dirty/saving maps.
  const key = (r: ReviewThreshold) =>
    `${r.domain ?? '__default__'}|${r.vendorCode ?? ''}|${r.level ?? ''}`

  const load = useCallback(() => {
    getThresholds()
      .then((list) => {
        original.current = Object.fromEntries(list.map((r) => [key(r), { ...r }]))
        setRows(list)
      })
      .catch(() => setRows([]))
  }, [])

  useEffect(() => { load() }, [load])
  useEffect(() => { getVendors().then(setVendors).catch(() => setVendors([])) }, [])

  const LEVELS: { value: string; label: string }[] = [
    { value: 'q1', label: L.cp },
    { value: 'q2', label: L.tmtt },
    { value: 'q3', label: L.special },
  ]
  const siteRows = rows?.filter((r) => !r.level) ?? []
  const gatesFor = (domain: string | null) =>
    (rows ?? []).filter((r) => r.level && r.domain === domain)

  const addGate = (domain: string | null) => {
    const used = new Set(gatesFor(domain).map((g) => `${g.vendorCode}|${g.level}`))
    const vendor = vendors.find((v) => !used.has(`${v.code}|q3`))
    if (!vendor) { setError(t('thresholds.gateDuplicate')); return }
    // 特規 is the grade 徐州 asked for, so a new bar starts there.
    setRows((prev) => [...(prev ?? []), {
      domain, passMin: 0.97, warnMin: 0.95, basis: 'q1',
      vendorCode: vendor.code, level: 'q3',
    }])
  }

  const removeGate = async (r: ReviewThreshold) => {
    setSaving(key(r)); setError('')
    try {
      // Never saved yet — drop it locally rather than asking the server to
      // delete something it has never seen.
      if (original.current[key(r)]) {
        await deleteThreshold({ domain: r.domain, vendorCode: r.vendorCode, level: r.level })
        delete original.current[key(r)]
      }
      setRows((prev) => (prev ?? []).filter((x) => key(x) !== key(r)))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally { setSaving(null) }
  }

  const editGate = (r: ReviewThreshold, patch: Partial<ReviewThreshold>) =>
    setRows((prev) => (prev ?? []).map((x) => (key(x) === key(r) ? { ...x, ...patch } : x)))

  const dirty = (r: ReviewThreshold) => {
    const was = original.current[key(r)]
    if (!was) return true   // a bar just added and not yet saved
    return was.passMin !== r.passMin || was.warnMin !== r.warnMin
      || was.basis !== r.basis
  }

  const edit = (r: ReviewThreshold, field: 'passMin' | 'warnMin', pct: string) => {
    const v = Number(pct)
    if (Number.isNaN(v)) return
    setRows((prev) => (prev ?? []).map((x) =>
      key(x) === key(r) ? { ...x, [field]: v / 100 } : x))
  }

  /** The grade this site judges on — stored as-is, not divided by 100. */
  const setBasis = (r: ReviewThreshold, basis: string) => {
    setRows((prev) => (prev ?? []).map((x) =>
      key(x) === key(r) ? { ...x, basis } : x))
  }

  const save = async (r: ReviewThreshold) => {
    if (!(0 < r.warnMin && r.warnMin <= r.passMin && r.passMin <= 1)) {
      setError(t('thresholds.invalid'))
      return
    }
    setSaving(key(r)); setError('')
    try {
      await updateThreshold(r)
      original.current[key(r)] = { ...r }
      setSaved(key(r))
      window.setTimeout(() => setSaved(null), 1800)
      if (r.level) load()   // vendor or grade may have moved the row's key
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally { setSaving(null) }
  }

  if (rows === null) {
    return (
      <div className="mt-5 flex h-[46px] items-center px-4">
        <Loader2 size={16} className="animate-spin text-accent" />
      </div>
    )
  }
  if (rows.length === 0) return null

  // A dialog rather than a panel on the page. Per-vendor bars turned a
  // two-number strip into six blocks sitting above the rules they govern, and
  // thresholds are set once and then left alone — they do not earn permanent
  // space. Kept on this page rather than a tab of its own: "why was this lot
  // held" should not need two pages to answer.
  if (!open) return null

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/40 py-10"
      onClick={onClose}
    >
      <div
        className="flex max-h-[calc(100vh-5rem)] w-[min(860px,92vw)] flex-col
                   bg-bg-card shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* The title stays put and the rows scroll under it. Every site has a
            row and every site may have several vendor gates, so the dialog
            grows past the screen on a 廠區-wide account and the bottom of it
            — including 新增廠商門檻 — was simply unreachable. */}
        <div className="flex shrink-0 items-center justify-between border-b border-border-light px-5 py-3.5">
          <div>
            <h3 className="font-heading font-bold">{t('thresholds.title')}</h3>
            <p className="mt-0.5 text-[12px] text-text-muted">{t('thresholds.desc')}</p>
          </div>
          <button
            onClick={onClose}
            className="text-text-muted hover:text-text-primary"
          >
            <X size={18} />
          </button>
        </div>
      <div className="flex min-h-0 flex-1 flex-col gap-px overflow-y-auto p-4">
      {siteRows.map((r) => (
        <div key={key(r)} className="flex flex-col">
        <div
          className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-border-light bg-bg-card px-4 py-2.5"
        >
          <span className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
            {t('thresholds.title')}
            <InfoHint
              title={t('thresholds.title')}
              lines={[t('thresholds.desc'), `— ${t('thresholds.basisNote')}`]}
            />
          </span>

          <span className="text-[13px] font-semibold text-text-primary">
            {r.domain ? siteLabel(r.domain) : t('thresholds.allSites')}
          </span>



          <div className="ml-auto flex items-center gap-2">
            {saved === key(r) && (
              <span className="flex items-center gap-1 text-[12px] text-success">
                <Check size={13} /> {t('thresholds.savedOk')}
              </span>
            )}
            {dirty(r) && (
              <button
                type="button"
                onClick={() => save(r)}
                disabled={saving === key(r)}
                className="flex items-center gap-1.5 bg-accent px-3 py-1 font-heading text-[11px] font-bold uppercase tracking-[1px] text-white hover:bg-accent/90 disabled:opacity-50"
              >
                {saving === key(r) && <Loader2 size={12} className="animate-spin" />}
                {t('thresholds.save')}
              </button>
            )}
          </div>
        </div>

        {/* This site's vendor bars, indented under the judgement they modify. */}
        <div className="flex flex-col gap-px border-b border-border-light bg-bg-page/60 px-4 py-2 pl-10">
          <span className="mb-2 flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
            {t('thresholds.gatesTitle')}
            <InfoHint
              title={t('thresholds.gatesTitle')}
              lines={[t('thresholds.gatesDesc'),
                      t('thresholds.gateWins'),
                      `— ${t('thresholds.gateNoLimits')}`]}
            />
          </span>

          {/* The site's own bar, as the first row of the same list. It is the
              same kind of thing as the ones under it — a grade and a pair of
              cut-offs — and keeping it in a separate row above made the two
              look unrelated, so "判定基準 特規, PASS ≥ 90" over "捷捷微 特規
              PASS ≥ 97" read as a contradiction rather than as a default and
              an exception to it. */}
          {/* The default row reads as the baseline the others are exceptions
              to: a shade behind it and a firmer rule under it, while the
              columns stay aligned with the rows below so the three bands can
              still be compared down the page. */}
          <div className="-mx-2 mb-1 flex items-center gap-x-3 border-l-2 border-accent/50
                          border-b border-b-border-light bg-bg-page px-2 py-2">
            {/* Fixed, unlike the rows below: this is the row every vendor
                without a bar of its own falls back to, so the site cannot be
                left without it. A bar for one vendor is added below. */}
            <Tip lines={[t('thresholds.tipDefaultRow')]}
                 className="w-[150px] shrink-0 text-[13px] font-semibold text-text-primary">
              {t('thresholds.allVendors')}
            </Tip>
            {/* The grade this row's band is measured on, in the same column
                and the same control as every row below it. */}
            <Select
              size="field"
              className="w-[84px] shrink-0"
              ariaLabel={t('thresholds.basis')}
              options={LEVELS.map((lv) => ({ value: lv.value, label: lv.label }))}
              value={r.basis ?? 'q1'}
              onChange={(v) => setBasis(r, v)}
            />
            <Field
              label={t('thresholds.passMin')}
              value={r.passMin}
              onChange={(v) => edit(r, 'passMin', v)}
              tip={[t('thresholds.tipPass', { level: LEVELS.find((lv) => lv.value === (r.basis ?? 'q1'))?.label ?? '' }),
                    t('thresholds.tipScope')]}
            />
            <Field
              label={t('thresholds.warnMin')}
              value={r.warnMin}
              onChange={(v) => edit(r, 'warnMin', v)}
              tip={[t('thresholds.tipWarn', { level: LEVELS.find((lv) => lv.value === (r.basis ?? 'q1'))?.label ?? '' }),
                    t('thresholds.tipScope')]}
            />
            <span className="truncate text-[12px] text-text-muted">
              {t('thresholds.holdBelow', { warn: (r.warnMin * 100).toFixed(1) })}
            </span>
          </div>

          {/* One line that reads as a sentence, like the site row above it:
              捷捷微 的 特規 PASS ≥ 97 % WARN ≥ 95 % 低於 95.0% 判 HOLD.
              A header row was tried first and read worse — "PASS ≥ %" is
              wider than the box it labelled so it sat over the column to its
              left, and the widest column was given to a sentence that only
              repeated the WARN figure two columns along. The two dropdowns
              say what they are by what they contain, so they need no label;
              the two numbers do not, so they keep theirs. */}
          {gatesFor(r.domain).map((g) => (
            <div key={key(g)}
                 className="flex items-center gap-x-3 border-b border-border-light/40
                            py-1.5 last:border-0">
              {/* Select, not a native <select>: the option popup of a native
                  one is drawn by the browser and cannot be themed, so these
                  two were the only OS-styled controls on the page. Fixed
                  widths so a second gate lines up under the first. */}
              <Select
                size="field"
                ariaLabel={t('thresholds.gateVendor')}
                className="w-[150px] shrink-0"
                options={[
                  // A bar can apply to the whole site at a chosen grade, not
                  // only to one vendor: 徐州 may want 特規 held to one number
                  // across every supplier and then tighten it for two of them.
                  // The server has always stored it that way — a row naming no
                  // vendor applies to all of them — but there was no way to
                  // say so here.
                  { value: '', label: t('thresholds.allVendors') },
                  ...vendors.map((v) => ({
                    value: v.code,
                    label: v.name && v.name !== v.code ? `${v.code} ${v.name}` : v.code,
                  })),
                ]}
                value={g.vendorCode ?? ''}
                onChange={(v) => editGate(g, { vendorCode: v })}
              />
              <Select
                size="field"
                ariaLabel={t('thresholds.gateLevel')}
                className="w-[84px] shrink-0"
                options={LEVELS.map((lv) => ({ value: lv.value, label: lv.label }))}
                value={g.level ?? 'q3'}
                onChange={(v) => editGate(g, { level: v })}
              />

              <Field
                label={t('thresholds.passMin')}
                value={g.passMin}
                onChange={(v) => editGate(g, { passMin: Number(v) / 100 })}
                tip={[t('thresholds.tipPass', { level: LEVELS.find((lv) => lv.value === (g.level ?? 'q3'))?.label ?? '' }),
                      t('thresholds.tipGateScope')]}
              />
              <Field
                label={t('thresholds.warnMin')}
                value={g.warnMin}
                onChange={(v) => editGate(g, { warnMin: Number(v) / 100 })}
                tip={[t('thresholds.tipWarn', { level: LEVELS.find((lv) => lv.value === (g.level ?? 'q3'))?.label ?? '' }),
                      t('thresholds.tipGateScope')]}
              />

              <span className="truncate text-[12px] text-text-muted">
                {t('thresholds.holdBelow', { warn: (g.warnMin * 100).toFixed(1) })}
              </span>

              <div className="ml-auto flex shrink-0 items-center gap-1.5">
                {saved === key(g) && (
                  <span className="flex items-center gap-1 text-[12px] text-success">
                    <Check size={13} /> {t('thresholds.savedOk')}
                  </span>
                )}
                {dirty(g) && (
                  <button
                    type="button"
                    onClick={() => save(g)}
                    disabled={saving === key(g)}
                    className="flex items-center gap-1.5 bg-accent px-2.5 py-1 font-heading text-[11px] font-bold uppercase tracking-[1px] text-white hover:bg-accent/90 disabled:opacity-50"
                  >
                    {saving === key(g) && <Loader2 size={12} className="animate-spin" />}
                    {t('thresholds.save')}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => removeGate(g)}
                  title={t('thresholds.removeGate')}
                  className="p-1 text-text-muted hover:text-error"
                >
                  <X size={14} />
                </button>
              </div>
            </div>
          ))}

          <button
            type="button"
            onClick={() => addGate(r.domain)}
            className="mt-1 flex w-fit items-center gap-1 text-[12px] text-accent hover:underline"
          >
            <Plus size={13} /> {t('thresholds.addGate')}
          </button>
        </div>
        </div>
      ))}

      {error && (
        <div className="bg-badge-fail px-4 py-1.5 text-[12px] font-medium text-error">
          {error}
        </div>
      )}
      </div>
      </div>
    </div>,
    document.body,
  )
}

function Field({ label, value, onChange, tip }: {
  label: string
  value: number
  onChange: (pct: string) => void
  /** What this cut-off means, for the label's hover. */
  tip?: string[]
}) {
  return (
    <label className="flex items-center gap-1.5">
      <Tip lines={tip} className="text-[12px] text-text-secondary">{label}</Tip>
      <input
        type="number" min={0} max={100} step={0.1}
        value={(value * 100).toFixed(1)}
        onChange={(e) => onChange(e.target.value)}
        className="w-[68px] border border-border-light bg-bg-page px-2 py-1 text-right text-[13px] tabular-nums outline-none focus:border-accent/60"
      />
      <span className="text-[12px] text-text-muted">%</span>
    </label>
  )
}
