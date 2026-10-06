import { apiFetch } from './api'

export interface UploadPreview {
  fileName: string
  wafersDetected: number
  diePerWafer: number | null
  dataRows: number
  format: string
  productId: string | null
  lotId: string | null
  paramNames: string[]
  /** Vendor auto-detected from file content (independent of selection). */
  detectedVendor?: string | null
  detectedRows?: number
}

export interface UploadConfirmResult {
  success: boolean
  lotId: number
  lotCode: string
  waferCount: number
  totalRows: number
}

export async function uploadCpData(file: File, vendor: string, lang: string = 'zh-TW'): Promise<UploadPreview> {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('vendor', vendor)
  formData.append('lang', lang)

  const token = localStorage.getItem('iqc-auth-token')
  const headers: Record<string, string> = {}
  if (token) headers['Authorization'] = `Bearer ${token}`

  const res = await fetch('/api/upload/cp-data', {
    method: 'POST',
    headers,
    body: formData,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || `Upload failed: ${res.status}`)
  }
  return res.json()
}

/** `site` is required of an administrator, who has no 廠區 of their own — a lot
 *  written without one is invisible to every site user. Ignored otherwise. */
export async function confirmUpload(
  filePath: string, vendorCode: string, site = '',
): Promise<UploadConfirmResult> {
  return apiFetch<UploadConfirmResult>('/upload/confirm', {
    method: 'POST',
    body: JSON.stringify({ file_path: filePath, vendor_code: vendorCode, site }),
  })
}

export interface BatchUploadResult {
  fileName: string
  success: boolean
  error: string | null
  lotId?: number
  lotCode?: string
  waferCount?: number
  totalRows?: number
  /** Which supplier the file was read as. With auto-detect on this is not
   *  knowable from the file name, so it is the batch list's main label. */
  vendor?: string | null
  vendorName?: string | null
}

/**
 * Import one file. The endpoint takes a list, but sending files one at a time
 * is what makes the batch screen show live progress: a single 20-file request
 * returns nothing until the last file lands, which reads as a hung page.
 */
export async function batchUploadOne(
  file: File, vendor: string, lang: string = 'zh-TW', site = '',
): Promise<BatchUploadResult> {
  const [result] = await batchUpload([file], vendor, lang, site)
  return result ?? { fileName: file.name, success: false, error: 'No response' }
}

export async function batchUpload(
  files: File[], vendor: string, lang: string = 'zh-TW', site = '',
): Promise<BatchUploadResult[]> {
  const formData = new FormData()
  for (const file of files) {
    formData.append('files', file)
  }
  formData.append('vendor', vendor)
  formData.append('lang', lang)
  formData.append('site', site)

  const token = localStorage.getItem('iqc-auth-token')
  const headers: Record<string, string> = {}
  if (token) headers['Authorization'] = `Bearer ${token}`

  const res = await fetch('/api/upload/batch', {
    method: 'POST',
    headers,
    body: formData,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || `Batch upload failed: ${res.status}`)
  }
  return res.json()
}
