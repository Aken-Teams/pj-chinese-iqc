import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronRight, Loader2, X } from 'lucide-react'
import PageHeader from '@/components/layout/PageHeader'
import Select from '@/components/ui/Select'
import { useAuthStore } from '@/store/authStore'
import { siteLabel, siteOptions, siteTone } from '@/config/sites'
import { getAuditLog, type AuditPage as AuditPageData, type AuditRow, type AuditQuery } from '@/services/audit'

const PAGE_SIZE = 50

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
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {data && data.totalPages > 1 && (
        <div className="mt-4 flex items-center justify-between text-[12.5px] text-text-secondary">
          <span className="tabular-nums">{data.total}</span>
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

function Row({ row, isAdmin, open, onToggle, t }: {
  row: AuditRow
  isAdmin: boolean
  open: boolean
  onToggle: () => void
  t: T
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
            <div className="mb-1 text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
              {t('detail')}
            </div>
            <pre className="overflow-x-auto whitespace-pre-wrap break-all font-mono text-[11.5px] leading-relaxed text-text-secondary">
              {JSON.stringify(row.detail, null, 2)}
            </pre>
          </td>
        </tr>
      )}
    </>
  )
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
