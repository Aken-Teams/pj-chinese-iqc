import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronRight, Loader2, X } from 'lucide-react'
import PageHeader from '@/components/layout/PageHeader'
import Select from '@/components/ui/Select'
import { useLevelNames } from '@/i18n/levels'
import { useAuthStore } from '@/store/authStore'
import { siteLabel, siteOptions, siteTone } from '@/config/sites'
import { getAuditLog, type AuditPage as AuditPageData, type AuditRow, type AuditQuery } from '@/services/audit'

const PAGE_SIZE = 10

/**
 * What the system has written down about itself.
 *
 * The gap this closes: a template built for one plant's files sat in another
 * plant's account for weeks, and the only way to work out who had set it up —
 * or which plant had uploaded a given lot, or why a verdict had moved — was to
 * read the data backwards and guess. Each of those is now a row here.
 *
 * Site-scoped like everything else: a plant sees what happened to its own
 * data, an admin sees every site and can narrow to one. Read-only, with no
 * endpoint to edit or remove a row — a trail someone can tidy afterwards is
 * not a trail.
 */
export default function AuditPage() {
  const { t } = useTranslation('audit')
  const levels = useLevelNames()
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin')
  const [data, setData] = useState<AuditPageData | null>(null)
  const [query, setQuery] = useState<AuditQuery>({})
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [open, setOpen] = useState<number | null>(null)

  // `loading` is turned on by whatever caused the refetch, not here: setting
  // state in an effect body costs a second render pass for no gain, and the
  // first load already starts with it on.
  useEffect(() => {
    let stale = false
    getAuditLog({ ...query, page, pageSize: PAGE_SIZE })
      .then((res) => { if (!stale) { setData(res); setError('') } })
      .catch((e) => { if (!stale) setError(e instanceof Error ? e.message : 'Failed to load') })
      .finally(() => { if (!stale) setLoading(false) })
    return () => { stale = true }
  }, [query, page])

  // Any filter change returns to the first page: staying on page 7 of a
  // narrower result set shows an empty table that reads as "no records".
  function narrow(next: Partial<AuditQuery>) {
    setLoading(true)
    setQuery((q) => ({ ...q, ...next }))
    setPage(1)
  }

  function goto(p: number) {
    setLoading(true)
    setPage(p)
  }

  const filtered = !!(query.entity || query.action || query.site || query.search
    || query.fromDate || query.toDate || query.entityId)

  return (
    <div className="px-8 py-6">
      <PageHeader title={t('title')} />
      <p className="mt-1 text-[13px] text-text-secondary">{t('subtitle')}</p>

      <div className="mt-6 flex flex-wrap items-end gap-3">
        <Field label={t('filter.entity')}>
          <Select
            options={[{ value: '', label: t('filter.allEntities') },
                      ...(data?.entities ?? []).map((e) => ({ value: e, label: entityLabel(t, e) }))]}
            value={query.entity ?? ''}
            onChange={(v) => narrow({ entity: v })}
            className="w-[150px]"
          />
        </Field>
        <Field label={t('filter.action')}>
          <Select
            options={[{ value: '', label: t('filter.allActions') },
                      ...(data?.actions ?? []).map((a) => ({ value: a, label: actionLabel(t, a) }))]}
            value={query.action ?? ''}
            onChange={(v) => narrow({ action: v })}
            className="w-[180px]"
          />
        </Field>
        {isAdmin && (
          <Field label={t('filter.site')}>
            <Select
              options={siteOptions(t('filter.allSites'))}
              value={query.site ?? ''}
              onChange={(v) => narrow({ site: v })}
              className="w-[140px]"
            />
          </Field>
        )}
        <Field label={t('filter.from')}>
          <input
            type="date"
            value={query.fromDate ?? ''}
            onChange={(e) => narrow({ fromDate: e.target.value })}
            className="h-[38px] border border-border-light bg-bg-card px-3 text-[13px] text-text-primary outline-none focus:border-accent/60"
          />
        </Field>
        <Field label={t('filter.to')}>
          <input
            type="date"
            value={query.toDate ?? ''}
            onChange={(e) => narrow({ toDate: e.target.value })}
            className="h-[38px] border border-border-light bg-bg-card px-3 text-[13px] text-text-primary outline-none focus:border-accent/60"
          />
        </Field>
        <Field label={t('filter.search')} className="flex-1 min-w-[200px]">
          <input
            type="text"
            value={query.search ?? ''}
            onChange={(e) => narrow({ search: e.target.value })}
            placeholder={t('filter.search')}
            className="h-[38px] w-full border border-border-light bg-bg-card px-3 text-[13px] text-text-primary outline-none placeholder:text-text-muted focus:border-accent/60"
          />
        </Field>
        {filtered && (
          <button
            type="button"
            onClick={() => { setLoading(true); setQuery({}); setPage(1) }}
            className="mb-[1px] flex items-center gap-1 px-2 py-2 text-[12px] text-text-muted hover:text-accent"
          >
            <X size={13} />
            {t('filter.clear')}
          </button>
        )}
      </div>

      {error && (
        <div className="mt-4 bg-badge-fail px-4 py-2.5 text-sm font-medium text-error">{error}</div>
      )}

      <div className="mt-5 bg-bg-card">
        {loading ? (
          <div className="flex justify-center py-16">
            <Loader2 size={28} className="animate-spin text-accent" />
          </div>
        ) : !data || data.items.length === 0 ? (
          <div className="py-16 text-center text-[13px] text-text-muted">{t('empty')}</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-[12.5px]">
              <thead>
                <tr className="border-b border-border-light text-left text-[11px] uppercase tracking-[0.5px] text-text-tertiary">
                  <th className="w-8" />
                  <th className="px-3 py-2.5 font-bold">{t('col.at')}</th>
                  <th className="px-3 py-2.5 font-bold">{t('col.user')}</th>
                  {isAdmin && <th className="px-3 py-2.5 font-bold">{t('col.site')}</th>}
                  <th className="px-3 py-2.5 font-bold">{t('col.action')}</th>
                  <th className="px-3 py-2.5 font-bold">{t('col.target')}</th>
                  <th className="px-5 py-2.5 font-bold">{t('col.summary')}</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((r) => (
                  <Row
                    key={r.id}
                    row={r}
                    isAdmin={isAdmin}
                    open={open === r.id}
                    onToggle={() => setOpen(open === r.id ? null : r.id)}
                    t={t}
                    levels={levels}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {data && data.totalPages > 1 && (
        <div className="mt-4 flex items-center justify-between text-[12.5px] text-text-secondary">
          <span className="tabular-nums">{t('totalRows', { count: data.total })}</span>
          <div className="flex items-center gap-1">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => goto(page - 1)}
              className="border border-border-light px-3 py-1.5 disabled:opacity-40"
            >
              ‹
            </button>
            <span className="px-3 tabular-nums">{page} / {data.totalPages}</span>
            <button
              type="button"
              disabled={page >= data.totalPages}
              onClick={() => goto(page + 1)}
              className="border border-border-light px-3 py-1.5 disabled:opacity-40"
            >
              ›
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

type T = ReturnType<typeof useTranslation>['t']

/** Falls back to the raw key: an action added later should still be readable
 *  rather than rendering as a missing-translation blank. */
function entityLabel(t: T, e: string): string {
  const key = `entity.${e}`
  const label = t(key)
  return label === key ? e : label
}

function actionLabel(t: T, a: string): string {
  const key = `action.${a}`
  const label = t(key)
  return label === key ? a : label
}

type Levels = ReturnType<typeof useLevelNames>

function Row({ row, isAdmin, open, onToggle, t, levels }: {
  row: AuditRow
  isAdmin: boolean
  open: boolean
  onToggle: () => void
  t: T
  levels: Levels
}) {
  const hasDetail = row.detail !== null && row.detail !== undefined
  return (
    <>
      <tr
        className={`border-b border-border-light/60 ${hasDetail ? 'cursor-pointer hover:bg-bg-page' : ''}`}
        onClick={hasDetail ? onToggle : undefined}
      >
        <td className="pl-3 text-text-muted">
          {hasDetail && (open ? <ChevronDown size={13} /> : <ChevronRight size={13} />)}
        </td>
        <td className="whitespace-nowrap px-3 py-2.5 tabular-nums text-text-secondary">
          {row.at ? row.at.replace('T', ' ').slice(0, 19) : '—'}
        </td>
        <td className="px-3 py-2.5">{row.user ?? '—'}</td>
        {isAdmin && (
          <td className="px-3 py-2.5">
            <span className={`px-1.5 py-0.5 text-[11px] font-semibold ${siteTone(row.domain)}`}>
              {siteLabel(row.domain)}
            </span>
          </td>
        )}
        <td className="whitespace-nowrap px-3 py-2.5 font-medium text-text-primary">
          {actionLabel(t, row.action)}
        </td>
        <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[11.5px] text-text-muted">
          {entityLabel(t, row.entity)}{row.entityId ? ` #${row.entityId}` : ''}
        </td>
        <td className="px-5 py-2.5 text-text-secondary">{row.summary}</td>
      </tr>
      {open && hasDetail && (
        <tr className="border-b border-border-light/60 bg-bg-page">
          <td />
          <td colSpan={isAdmin ? 6 : 5} className="px-3 py-3">
            <div className="mb-2 text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
              {t('detail')}
            </div>
            <DetailView detail={row.detail} t={t} levels={levels} />
          </td>
        </tr>
      )}
    </>
  )
}

/* ------------------------------------------------------------------ */
/* Detail payloads, read as sentences                                  */
/* ------------------------------------------------------------------ */

/** Verdicts, wherever they appear. */
const VERDICT_KEYS = new Set([
  'judgement', 'previous', 'systemJudgement', 'confirmedJudgement',
  'withdrewConfirmation',
])
/** 廠區 codes — WXPJ means nothing to the person reading; 無錫 does. */
const DOMAIN_KEYS = new Set(['domain', 'fromDomain', 'toDomain'])
/** Stored as q1/q2/q3, shown by the names 徐州 asked for. */
const LEVEL_KEYS = new Set(['level', 'basis'])
/** Fractions of one, shown as the percentage everything else shows. */
const RATIO_KEYS = new Set(['judgedYield', 'passMin', 'warnMin'])

/** The order a person would say these in: what was touched, then what moved,
 *  then the asides. Anything unlisted keeps its own order at the end, so a
 *  field added later still appears rather than being silently dropped. */
const ORDER = [
  'fileName', 'ruleVersion', 'created', 'deletedRules', 'deletedProduct',
  'rulesCopied', 'product', 'productCode', 'productId', 'sourceProductId',
  'vendor', 'vendorCode', 'code', 'formatName', 'from', 'to',
  'domain', 'fromDomain', 'toDomain',
  'lotCode', 'lotId', 'wafersAdded', 'wafersTotal', 'merged',
  'parsedProductId', 'parsedLotId',
  'previous', 'judgement', 'judgedYield', 'systemJudgement',
  'confirmedJudgement', 'confirmedBy', 'confirmedAt', 'withdrewConfirmation',
  'resultCount', 'batch', 'passMin', 'warnMin', 'basis', 'level',
  'reason', 'note', 'success', 'epoch',
  'changes', 'limits', 'rules',
]

/** How many rows of a list are worth reading inline before it is just a wall. */
const LIST_PREVIEW = 12

/** Marks where the value goes inside a translated sentence, so the value can
 *  be emphasised without the translation having to carry any markup. */
const SLOT = '\u0000'

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v)
}

/** Worth a line? Nulls and empty containers are the payload's bookkeeping, not
 *  information — `"note": null` told nobody anything. Zero and false stay:
 *  "新增 0 筆規則" is exactly the kind of thing someone opens this to find. */
function meaningful(v: unknown): boolean {
  if (v === null || v === undefined || v === '') return false
  if (Array.isArray(v)) return v.length > 0
  if (isPlainObject(v)) return Object.keys(v).length > 0
  return true
}

/** Short name for a field inside a snapshot or a change. */
function fieldLabel(t: T, key: string): string {
  const k = `field.${key}`
  const label = t(k)
  return label === k ? key : label
}

function verdictLabel(t: T, v: string): string {
  const k = `verdict.${v}`
  const label = t(k)
  return label === k ? v : label
}

function levelLabel(levels: Levels, v: string): string {
  if (v === 'q1') return levels.cp
  if (v === 'q2') return levels.tmtt
  if (v === 'q3') return levels.special
  return v
}

/** One value, in the units and vocabulary of the thing it describes. */
function fmt(t: T, levels: Levels, key: string, v: unknown): string {
  if (v === null || v === undefined || v === '') return '—'
  if (typeof v === 'boolean') return v ? t('yes') : t('no')
  if (typeof v === 'string') {
    if (VERDICT_KEYS.has(key)) return verdictLabel(t, v)
    if (DOMAIN_KEYS.has(key)) return siteLabel(v)
    if (LEVEL_KEYS.has(key)) return levelLabel(levels, v)
    return v
  }
  if (typeof v === 'number') {
    if (RATIO_KEYS.has(key)) return `${(v * 100).toFixed(2)}%`
    return String(v)
  }
  if (Array.isArray(v)) return t('itemCount', { count: v.length })
  if (isPlainObject(v)) return t('itemCount', { count: Object.keys(v).length })
  return String(v)
}

/** A translated sentence with its value emphasised, e.g. 新增 **0** 筆規則.
 *
 *  Returns null when there is no sentence for the field, which is the signal
 *  to fall back to "label value" — a field nobody has written a sentence for
 *  yet must still show up, just less gracefully. */
function sentence(t: T, key: string, value: string): React.ReactNode | null {
  const text = t(`line.${key}`, { v: SLOT, defaultValue: '' })
  if (!text) return null
  const at = text.indexOf(SLOT)
  if (at < 0) return text
  return (
    <>
      {text.slice(0, at)}
      <span className="font-semibold text-text-primary">{value}</span>
      {text.slice(at + SLOT.length)}
    </>
  )
}

/** A boolean reads as a statement, not as "是" — 「併入既有批次」 against
 *  「建立新批次」 says which happened without the reader decoding a flag.
 *
 *  Kept in its own `bool.` namespace rather than sharing `line.`, because the
 *  same field name is not always the same thing: `created` is a count of rules
 *  on an import and a yes/no on a threshold, and one sentence cannot be both. */
function boolSentence(t: T, key: string, value: boolean): React.ReactNode | null {
  const text = t(`bool.${key}${value ? '' : '_no'}`, { defaultValue: '' })
  return text || null
}

/** `a、b、c` — the way a list reads in the languages this screen is in. */
function joinPairs(t: T, levels: Levels, obj: Record<string, unknown>): string {
  return Object.entries(obj)
    .filter(([, v]) => meaningful(v))
    .map(([f, v]) => `${fieldLabel(t, f)} ${fmt(t, levels, f, v)}`)
    .join(t('listSep'))
}

/**
 * What one audit row recorded, in sentences rather than JSON.
 *
 * The payload used to be printed raw. It was the quickest thing to write and
 * the slowest thing to read: `"withdrewConfirmation": "PASS"` is the single
 * most consequential thing on an 執行審核 row — somebody's confirmed verdict was
 * thrown away — and it looked exactly like the `"created": 0` above it.
 *
 * Only the reading is shown. A field nobody has written a sentence for still
 * appears, as "label value" — the fallback is what keeps this honest, and it
 * is why there is no raw-JSON escape hatch underneath.
 */
function DetailView({ detail, t, levels }: {
  detail: unknown
  t: T
  levels: Levels
}) {
  const entries = isPlainObject(detail)
    ? Object.entries(detail)
        .filter(([, v]) => meaningful(v))
        .sort(([a], [b]) => {
          const ia = ORDER.indexOf(a), ib = ORDER.indexOf(b)
          return (ia < 0 ? ORDER.length : ia) - (ib < 0 ? ORDER.length : ib)
        })
    : []

  return (
    <div className="flex flex-col gap-2.5">
      {!isPlainObject(detail) ? (
        <p className="text-[12.5px] text-text-primary">{String(detail)}</p>
      ) : entries.length === 0 ? (
        <p className="text-[12.5px] text-text-muted">{t('detailEmpty')}</p>
      ) : (
        <ul className="flex flex-col gap-1.5 text-[12.5px] leading-relaxed text-text-secondary">
          {entries.map(([k, v]) => (
            <Clause key={k} name={k} value={v} t={t} levels={levels} />
          ))}
        </ul>
      )}
    </div>
  )
}

/** One bulleted line of the reading. */
function Line({ children }: { children: React.ReactNode }) {
  return (
    <li className="flex gap-2">
      <span className="select-none pt-px text-text-tertiary">·</span>
      <div className="flex-1">{children}</div>
    </li>
  )
}

function Clause({ name, value, t, levels }: {
  name: string
  value: unknown
  t: T
  levels: Levels
}) {
  // {field: [old, new]} — the shape `audit.diff` produces, and the one worth
  // reading as a movement rather than as two unrelated values.
  if (name === 'changes' && isPlainObject(value)) {
    return (
      <>
        {Object.entries(value).map(([f, pair]) => {
          const [before, after] = Array.isArray(pair) ? pair : [null, pair]
          return (
            <Line key={f}>
              {t('changeLine', {
                field: fieldLabel(t, f),
                from: fmt(t, levels, f, before),
                to: fmt(t, levels, f, after),
              })}
            </Line>
          )
        })}
      </>
    )
  }

  // A snapshot of something — a rule's limits, a spec's fields — said on one
  // line instead of one line per column.
  if (isPlainObject(value)) {
    return (
      <Line>
        <span className="text-text-muted">{fieldLabel(t, name)} </span>
        <span className="text-text-primary">{joinPairs(t, levels, value)}</span>
      </Line>
    )
  }

  // A list of snapshots — the rules a 清除型號規則 took with it. Recording them
  // was only ever useful if someone can read back what was lost.
  if (Array.isArray(value)) {
    const shown = value.slice(0, LIST_PREVIEW)
    return (
      <Line>
        <div className="flex flex-col gap-0.5">
          <span>
            {sentence(t, name, t('itemCount', { count: value.length }))
              ?? `${fieldLabel(t, name)} ${t('itemCount', { count: value.length })}`}
          </span>
          {shown.map((item, i) => (
            <span key={i} className="text-text-muted">
              {isPlainObject(item) ? joinPairs(t, levels, item) : fmt(t, levels, name, item)}
            </span>
          ))}
          {value.length > shown.length && (
            <span className="text-[11px] text-text-tertiary">
              {t('listMore', { count: value.length - shown.length })}
            </span>
          )}
        </div>
      </Line>
    )
  }

  if (typeof value === 'boolean') {
    const said = boolSentence(t, name, value)
    return (
      <Line>
        {said ?? `${fieldLabel(t, name)} ${value ? t('yes') : t('no')}`}
      </Line>
    )
  }

  const shown = fmt(t, levels, name, value)
  return <Line>{sentence(t, name, shown) ?? `${fieldLabel(t, name)} ${shown}`}</Line>
}

function Field({ label, className = '', children }: {
  label: string
  className?: string
  children: React.ReactNode
}) {
  return (
    <div className={`flex flex-col gap-1.5 ${className}`}>
      <label className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
        {label}
      </label>
      {children}
    </div>
  )
}
