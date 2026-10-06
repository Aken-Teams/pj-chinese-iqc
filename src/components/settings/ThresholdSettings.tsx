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
  const levelLabel = (lv?: string | null) =>
    LEVELS.find((x) => x.value === lv)?.label ?? lv ?? ''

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
  }

  const edit = (r: ReviewThreshold, field: 'passMin' | 'warnMin', pct: string) => {
    const v = Number(pct)
    if (Number.isNaN(v)) return
    setRows((prev) => (prev ?? []).map((x) =>
      key(x) === key(r) ? { ...x, [field]: v / 100 } : x))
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
        className="w-[min(860px,92vw)] bg-bg-card shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-border-light px-5 py-3.5">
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
      <div className="flex flex-col gap-px p-4">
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

          <Field
            label={t('thresholds.passMin')}
            value={r.passMin}
            onChange={(v) => edit(r, 'passMin', v)}
          />
          <Field
            label={t('thresholds.warnMin')}
            value={r.warnMin}
            onChange={(v) => edit(r, 'warnMin', v)}
          />

          <span className="text-[12px] text-text-muted">
            {t('thresholds.holdBelow', { warn: (r.warnMin * 100).toFixed(1) })}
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
          <span className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
            {t('thresholds.gatesTitle')}
            <InfoHint
              title={t('thresholds.gatesTitle')}
              lines={[t('thresholds.gatesDesc'), `— ${t('thresholds.gateNoLimits')}`]}
            />
          </span>

          {gatesFor(r.domain).length === 0 && (
            <span className="py-1 text-[12px] text-text-muted">{t('thresholds.gateNone')}</span>
          )}

          {gatesFor(r.domain).map((g) => (
            <div key={key(g)} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-1.5">
              <label className="flex items-center gap-1.5">
                <span className="text-[12px] text-text-secondary">{t('thresholds.gateVendor')}</span>
                <select
                  value={g.vendorCode ?? ''}
                  onChange={(e) => editGate(g, { vendorCode: e.target.value })}
                  className="border border-border-light bg-bg-card px-2 py-1 text-[13px] outline-none focus:border-accent/60"
                >
                  {vendors.map((v) => (
                    <option key={v.code} value={v.code}>{v.code} {v.name}</option>
                  ))}
                </select>
              </label>

              <label className="flex items-center gap-1.5">
                <span className="text-[12px] text-text-secondary">{t('thresholds.gateLevel')}</span>
                <select
                  value={g.level ?? 'q3'}
                  onChange={(e) => editGate(g, { level: e.target.value })}
                  className="border border-border-light bg-bg-card px-2 py-1 text-[13px] outline-none focus:border-accent/60"
                >
                  {LEVELS.map((lv) => (
                    <option key={lv.value} value={lv.value}>{lv.label}</option>
                  ))}
                </select>
              </label>

              <Field
                label={t('thresholds.passMin')}
                value={g.passMin}
                onChange={(v) => editGate(g, { passMin: Number(v) / 100 })}
              />
              <Field
                label={t('thresholds.warnMin')}
                value={g.warnMin}
                onChange={(v) => editGate(g, { warnMin: Number(v) / 100 })}
              />

              <span className="text-[12px] text-text-muted">
                {levelLabel(g.level)} {t('thresholds.holdBelow', { warn: (g.warnMin * 100).toFixed(1) })}
              </span>

              <div className="ml-auto flex items-center gap-2">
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
                    className="flex items-center gap-1.5 bg-accent px-3 py-1 font-heading text-[11px] font-bold uppercase tracking-[1px] text-white hover:bg-accent/90 disabled:opacity-50"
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

function Field({ label, value, onChange }: {
  label: string
  value: number
  onChange: (pct: string) => void
}) {
  return (
    <label className="flex items-center gap-1.5">
      <span className="text-[12px] text-text-secondary">{label}</span>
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
