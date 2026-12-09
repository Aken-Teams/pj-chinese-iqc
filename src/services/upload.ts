import { apiFetch } from './api'

export interface UploadPreview {
  fileName: string
  wafersDetected: number
  diePerWafer: number | null
  dataRows: number
  format: string
  /** What the lot will be filed under: the file's product, else the one chosen. */
  productId: string | null
  /** False when productId is the one chosen at upload (the file names none). */
  productFromFile?: boolean
  /** The template takes the product at upload: confirming needs one chosen. */
  productRequired?: boolean
  /** What the template used leaves unanswered (lot, 型號, wafer ...). */
  templateGaps?: { key: string; label: string; hint: string }[]
  templateName?: string | null
  lotId: string | null
  paramNames: string[]
  /** Vendor auto-detected from file content (independent of selection). */
  detectedVendor?: string | null
  detectedRows?: number
  /** The site already holds this lot: which of its wafers this file would replace. */
  existingLot?: {
    lotId: number
    version: number
    wafers: number
    overlap: string[]
    overlapKnown: boolean
    confirmed: string | null
    uploadedAt: string | null
  } | null
  /** The lot's chip number (WAF…), when known. */
  waferPartNo?: string | null
  /** The 型號 a WAF number in the file name points to. */
  suggestedProduct?: string | null
  /** Phenitec: one file, several lots (model + lot on every row). */
  lotCount?: number
  lots?: { product: string; lot: string; rows: number }[]
}

/** Re-uploading wafers a lot already holds: replace them, or keep the old lot
 *  and file this upload as its next version. */
export type OnDuplicate = 'overwrite' | 'keep'

export interface UploadConfirmResult {
  success: boolean
  lotId: number
  lotCode: string
  waferCount: number
  totalRows: number
  /** Set when the upload was filed as a new version of the lot. */
  version?: number | null
  /** Every lot filed, when the file held several. */
  lots?: { lotCode: string; productCode: string; waferCount: number }[]
}

/** `product` is the 型號 chosen at upload, for files that name none (广闳).
 *  The file's own product wins; the two disagreeing is refused. */
export async function uploadCpData(
  file: File, vendor: string, lang: string = 'zh-TW', product = '',
): Promise<UploadPreview> {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('vendor', vendor)
  formData.append('lang', lang)
  formData.append('product', product)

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
  filePath: string, vendorCode: string, site = '', product = '',
  onDuplicate: OnDuplicate = 'overwrite', lotCode = '',
): Promise<UploadConfirmResult> {
  return apiFetch<UploadConfirmResult>('/upload/confirm', {
    method: 'POST',
    body: JSON.stringify({ file_path: filePath, vendor_code: vendorCode, site,
                           product_code: product || null, on_duplicate: onDuplicate,
                           lot_code: lotCode.trim() || null }),
  })
}

export interface BatchUploadResult {
  fileName: string
  success: boolean
  error: string | null
  lotId?: number
  lotCode?: string
  /** The 型號 the lot was filed under. */
  productCode?: string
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
  file: File, vendor: string, lang: string = 'zh-TW', site = '', product = '',
): Promise<BatchUploadResult> {
  const [result] = await batchUpload([file], vendor, lang, site, product)
  return result ?? { fileName: file.name, success: false, error: 'No response' }
}

export async function batchUpload(
  files: File[], vendor: string, lang: string = 'zh-TW', site = '', product = '',
): Promise<BatchUploadResult[]> {
  const formData = new FormData()
  for (const file of files) {
    formData.append('files', file)
  }
  formData.append('vendor', vendor)
  formData.append('lang', lang)
  formData.append('site', site)
  formData.append('product', product)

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
