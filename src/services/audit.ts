import { apiFetch } from './api'

export interface AuditRow {
  id: number
  at: string
  user: string | null
  domain: string | null
  action: string
  entity: string
  entityId: string | null
  summary: string | null
  detail: Record<string, unknown> | unknown[] | null
}

export interface AuditPage {
  items: AuditRow[]
  total: number
  page: number
  pageSize: number
  totalPages: number
  /** Only the values present in the caller's scope, so a filter can't empty the table. */
  entities: string[]
  actions: string[]
}

export interface AuditQuery {
  entity?: string
  action?: string
  /** Everything that touched one row — e.g. every action on lot 42. */
  entityId?: string
  site?: string
  search?: string
  fromDate?: string
  toDate?: string
  page?: number
  pageSize?: number
}

export async function getAuditLog(q: AuditQuery = {}): Promise<AuditPage> {
  const p = new URLSearchParams()
  if (q.entity) p.set('entity', q.entity)
  if (q.action) p.set('action', q.action)
  if (q.entityId) p.set('entity_id', q.entityId)
  if (q.site) p.set('site', q.site)
  if (q.search) p.set('search', q.search)
  if (q.fromDate) p.set('from_date', q.fromDate)
  if (q.toDate) p.set('to_date', q.toDate)
  if (q.page) p.set('page', String(q.page))
  if (q.pageSize) p.set('page_size', String(q.pageSize))
  const qs = p.toString()
  return apiFetch(`/audit${qs ? `?${qs}` : ''}`)
}
