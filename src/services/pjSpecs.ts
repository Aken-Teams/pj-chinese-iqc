import { apiFetch } from './api'

/** PJ Type 測規庫 and review rules generated from it (三廠整合 phase 7). */

export interface PjSpecUploadRow {
  fileName: string
  error?: string
  docNo?: string
  revision?: string | null
  pjType?: string | null
  package?: string | null
  section?: string
  items?: number
  /** ERP PJ Types citing this document number. */
  erpTypes?: number
}

export async function uploadPjSpecs(files: File[], site = ''): Promise<PjSpecUploadRow[]> {
  const fd = new FormData()
  files.forEach((f) => fd.append('files', f))
  fd.append('site', site)
  const token = localStorage.getItem('iqc-auth-token')
  const res = await fetch('/api/pj-specs/upload', {
    method: 'POST', body: fd, headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || `HTTP ${res.status}`)
  }
  return res.json()
}

export interface ProposedRule {
  param: string
  /** The 測規 test it came from: "T11 RDON4 VGS=1.8V, ID=1.5A". */
  item: string
  unit: string | null
  q2: (number | null)[]
  q3: (number | null)[]
  scale: number | null
}

export interface ProposedGroup {
  name: string
  pjTypes: string[]
  parts: string[]
  rules: ProposedRule[]
}

export interface SpecProposal {
  groups: ProposedGroup[]
  missing: { pjType: string; docNos: string[]; package: string | null }[]
  unmatched: { pjType: string; item: string }[]
  impedance: Record<string, number>
  packages: Record<string, string | null>
  cpTests: string[]
}

export const getSpecProposal = (productId: number, impedance?: Record<string, number>): Promise<SpecProposal> =>
  apiFetch(`/pj-specs/proposal/${productId}${impedance ? `?impedance=${encodeURIComponent(JSON.stringify(impedance))}` : ''}`)

export const applySpecProposal = (
  productId: number, impedance: Record<string, number>,
  groups: { name: string; pjTypes: string[]; rules: { param: string; q2: (number | null)[]; q3: (number | null)[]; scale: number | null }[] }[],
): Promise<{ version: number; created: number; updated: number }> =>
  apiFetch(`/pj-specs/proposal/${productId}/apply`, { method: 'POST', body: JSON.stringify({ impedance, groups }) })
