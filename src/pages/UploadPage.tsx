import { useState, useEffect, useRef, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, CloudUpload, FileSpreadsheet, Loader2, CheckCircle, XCircle } from 'lucide-react'
import PageHeader from '@/components/layout/PageHeader'
import SearchSelect from '@/components/ui/SearchSelect'
import Select from '@/components/ui/Select'
import { siteOptions } from '@/config/sites'
import { useAuthStore } from '@/store/authStore'
import WaferPartField from '@/components/upload/WaferPartField'
import { getErpSummary } from '@/services/specSources'
import { uploadCpData, confirmUpload, batchUploadOne, type UploadPreview, type BatchUploadResult, type OnDuplicate } from '@/services/upload'
import { getVendors, cannotUpload, getProducts, type Product } from '@/services/vendors'

type Mode = 'single' | 'batch'

interface TabProps {
  selectedVendor: string
  /** Adopt a vendor the file was detected as — replaceable by the next file. */
  setSelectedVendor: (v: string) => void
  /** Record a vendor the person chose — kept until they change it. */
  chooseVendor: (v: string) => void
  /** Shared with the page so switching tabs knows which kind is in the field. */
  pickedByUser: React.MutableRefObject<boolean>
  vendorCodes: string[]
  unusableVendors: Record<string, string>
  site: string
  /** 型號 chosen at upload; '' = take it from the file. */
  product: string
  setProduct: (v: string) => void
  /** This site's products, every vendor; each tab narrows to the vendor chosen. */
  products: Product[]
}

/** The 型號 a file is filed under, when the file does not say.
 *
 *  广闳 (無錫) names lot and wafer in the file name and the product nowhere;
 *  the uploader reads it off the shipping list. A file that does name its
 *  product still uses it — the server refuses the two disagreeing. Disabled
 *  until a vendor is chosen: the list is that vendor's products. */
function ProductField({ vendor, product, setProduct, products, className = '',
                       fromFile, required = false }: {
  vendor: string; product: string; setProduct: (v: string) => void
  products: Product[]; className?: string
  /** What the file says, shown in the empty field: nothing to choose. Shown,
   *  not filled in, so the next file is not held to this one's product. */
  fromFile?: string | null
  /** The template takes the product at upload (广闳). */
  required?: boolean
}) {
  const { t } = useTranslation('upload')
  const mine = products.filter((p) => p.vendor_code === vendor)
  const labels: Record<string, string> = {}
  for (const p of mine) if (p.display_name) labels[p.product_code] = p.display_name
  return (
    <div className={`flex flex-col gap-1.5 ${className}`}>
      <label className={`text-[11px] font-bold uppercase tracking-[0.5px] ${
        required && !product ? 'text-error' : 'text-text-tertiary'}`}>
        {required ? t('product.labelRequired') : t('product.label')}
      </label>
      <SearchSelect
        items={mine.map((p) => p.product_code)}
        labels={labels}
        value={product}
        onChange={setProduct}
        disabled={!vendor}
        allowCustom
        customLabel={(q) => t('product.useNew', { code: q })}
        placeholder={!vendor ? t('product.pickVendorFirst')
          : fromFile ? t('product.readFromFile', { code: fromFile })
            : required ? t('product.pickRequired') : t('product.fromFile')}
      />
      {product && (
        <button type="button" onClick={() => setProduct('')}
                className="self-start text-[11px] text-text-muted hover:text-accent">
          {t('product.clear')}
        </button>
      )}
    </div>
  )
}

function SingleUpload({ selectedVendor, setSelectedVendor, chooseVendor,
                       pickedByUser, vendorCodes, unusableVendors, site,
                       product, setProduct, products }: TabProps) {
  const { t, i18n } = useTranslation('upload')
  const isAdmin = useAuthStore((st) => st.user?.role === 'admin')
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [isDragOver, setIsDragOver] = useState(false)
  const [preview, setPreview] = useState<UploadPreview | null>(null)
  const [uploading, setUploading] = useState(false)
  const [confirming, setConfirming] = useState(false)
  // Same lot uploaded again: replace its wafers, or keep the old as a version.
  const [onDuplicate, setOnDuplicate] = useState<OnDuplicate>('overwrite')
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [cachedFile, setCachedFile] = useState<File | null>(null)
  // 強茂: the chip picker shows once the site has an ERP 用料表.
  const [hasErp, setHasErp] = useState(false)
  useEffect(() => {
    let live = true
    if (!site) return
    getErpSummary(site).then((s) => { if (live) setHasErp(s.chips > 0) }).catch(() => {})
    return () => { live = false }
  }, [site])
  // The (file, vendor) pair the current preview was produced from, so changing
  // the vendor to the one just detected does not re-upload the same file.
  const lastRun = useRef<{ file: File | null; vendor: string; product: string }>(
    { file: null, vendor: '', product: '' })

  const runPreview = async (file: File, vendor: string, chosen = product) => {
    lastRun.current = { file, vendor, product: chosen }
    setCachedFile(file)
    setError(''); setSuccess(''); setUploading(true)
    try {
      const result = await uploadCpData(file, vendor, i18n.language, chosen)
      setPreview(result)
      // A WAF number in the file name names the 型號 the file itself does not.
      if (!chosen && result.suggestedProduct) setProduct(result.suggestedProduct)
      // No vendor chosen → adopt the auto-detected one so the field reflects it.
      if (!vendor && result.detectedVendor) {
        lastRun.current = { file, vendor: result.detectedVendor, product: chosen }
        setSelectedVendor(result.detectedVendor)
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t('error.uploadFailed'))
      setPreview(null)
    } finally { setUploading(false) }
  }

  /** A new file is a new question, so nothing the last one settled carries
   *  over. Keeping the previous file's detected vendor meant that uploading
   *  JSX and then XSW left the field on JSX, and the second file was read
   *  against the wrong format until the page was refreshed — which nobody is
   *  going to do between every upload. A vendor the person chose themselves is
   *  kept, because that is the one case where the field is an instruction. */
  const takeFile = (file: File) => {
    setPreview(null); setSuccess(''); setError('')
    const keep = pickedByUser.current ? selectedVendor : ''
    if (!pickedByUser.current && selectedVendor) setSelectedVendor('')
    void runPreview(file, keep)
  }

  // Re-run the preview when the vendor changes while a file is loaded, so a
  // wrong choice can be corrected without reloading the page. Skipped when the
  // vendor is the one this preview already used.
  // Same for the 型號: the preview says what the lot will be filed under.
  useEffect(() => {
    if (!cachedFile || !selectedVendor) return
    if (lastRun.current.file === cachedFile
        && lastRun.current.vendor === selectedVendor
        && lastRun.current.product === product) return
    void runPreview(cachedFile, selectedVendor, product)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedVendor, product])

  const handleDragOver = useCallback((e: React.DragEvent) => { e.preventDefault(); setIsDragOver(true) }, [])
  const handleDragLeave = useCallback((e: React.DragEvent) => { e.preventDefault(); setIsDragOver(false) }, [])
  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault(); setIsDragOver(false)
    const file = e.dataTransfer.files[0]
    if (file) takeFile(file)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedVendor])

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file) takeFile(file)
    // Cleared so choosing the same file again still fires a change event.
    e.target.value = ''
  }

  // 批號 as the person uploading wants it filed. 璟茂: a lot shipped in parts
  // (SK268218-01-A) may come with a file that only says SK268218-01.
  const [lotEdit, setLotEdit] = useState('')
  useEffect(() => { setLotEdit(preview?.lotId ?? '') }, [preview])

  const handleConfirm = async () => {
    if (!preview) return
    setConfirming(true); setError('')
    try {
      const keep = !!existing && existing.overlap.length > 0 ? onDuplicate : 'overwrite'
      const typedLot = lotEdit.trim() && lotEdit.trim() !== (preview.lotId ?? '') ? lotEdit.trim() : ''
      const result = await confirmUpload(preview.fileName, preview.format, site, product, keep, typedLot)
      setSuccess(result.lots && result.lots.length > 1
        ? t('preview.successLots', {
            n: result.lots.length,
            lots: result.lots.map((l) => `${l.productCode} ${l.lotCode}（${l.waferCount}）`).join('、') })
        : t('preview.success', {
            lot: result.version ? `${result.lotCode} v${result.version}` : result.lotCode,
            wafers: result.waferCount, rows: result.totalRows }))
      setOnDuplicate('overwrite')
      setPreview(null)
      setCachedFile(null)
      lastRun.current = { file: null, vendor: '', product: '' }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t('error.confirmFailed'))
    } finally { setConfirming(false) }
  }

  const detected = preview?.detectedVendor
  const existing = preview?.existingLot ?? null
  // File content points at a different vendor than the one selected.
  const vendorMismatch = !!(preview && detected && selectedVendor && detected !== selectedVendor)
  // Selected vendor parsed nothing and no other vendor matched either.
  const noDataNoMatch = !!(preview && preview.dataRows === 0 && !vendorMismatch)
  // Neither the file nor the uploader names a 型號: the lot would be filed
  // under "<vendor>_default" with every other unnamed lot of this vendor.
  const noProduct = !!(preview && preview.dataRows > 0 && !preview.productId)
  // The template says the product is chosen here, and none is.
  const needsProduct = !!(preview?.productRequired && !product)

  return (
    <>
      {/* Step 1: vendor + format ID bar */}
      <div className={`${isAdmin ? 'mt-0 pt-5' : 'mt-6'} bg-bg-card p-6`}>
        <div className="flex items-end gap-6">
          <div className="flex-1 flex flex-col gap-1.5">
            <label className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">{t('formatConfig.step1')}</label>
            <SearchSelect
              items={vendorCodes}
              value={selectedVendor}
              onChange={chooseVendor}
              placeholder={t('formatConfig.autoDetectVendor')}
              unavailable={unusableVendors}
            />
          </div>
          {hasErp && (
            <WaferPartField known={preview?.waferPartNo} site={site} className="w-[200px]"
                            onPick={(c) => { if (c.product_code) setProduct(c.product_code) }} />
          )}
          <ProductField vendor={selectedVendor} product={product} setProduct={setProduct}
                        products={products} className="w-[240px]"
                        fromFile={preview?.productFromFile ? preview.productId : null}
                        required={!!preview?.productRequired} />
          <div className="w-[280px] flex flex-col gap-1.5">
            <label className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">{t('formatConfig.formatId')}</label>
            <div className="border border-border-light bg-bg-page px-3 py-2 text-[13px] text-text-muted">
              {preview ? preview.format : t('formatConfig.autoDetected')}
            </div>
          </div>
        </div>
        <p className="mt-3 text-[13px] text-text-secondary">{t('formatConfig.description')}</p>
      </div>

      {error && <div className="mt-4 bg-badge-fail text-error text-sm px-4 py-2.5 font-medium">{error}</div>}
      {success && <div className="mt-4 bg-badge-pass text-success text-sm px-4 py-2.5 font-medium">{success}</div>}

      {vendorMismatch && (
        <div className="mt-4 flex flex-wrap items-center gap-3 border border-warning/40 bg-badge-warn px-4 py-3 text-[13px] text-warning">
          <span className="flex-1 min-w-[200px]">
            {t('warning.vendorMismatch', { detected, selected: selectedVendor })}
          </span>
          <button
            type="button"
            onClick={() => detected && chooseVendor(detected)}
            className="bg-warning/90 px-3 py-1.5 font-heading text-[11px] font-bold uppercase tracking-[0.5px] text-white hover:bg-warning"
          >
            {t('warning.switchTo', { vendor: detected })}
          </button>
        </div>
      )}
      {noDataNoMatch && (
        <div className="mt-4 border border-error/30 bg-badge-fail px-4 py-3 text-[13px] text-error">
          {t('warning.noData')}
        </div>
      )}
      {(preview?.templateGaps?.length ?? 0) > 0 && (
        <div className="mt-4 border border-error/30 bg-badge-fail px-4 py-3 text-[13px] text-error" data-testid="template-gaps">
          <div className="font-semibold">
            {t('warning.templateIncomplete', { name: preview?.templateName ?? preview?.format ?? '' })}
          </div>
          <ul className="mt-1 list-disc pl-5">
            {(preview?.templateGaps ?? []).map((g) => <li key={g.key}>{g.label}：{g.hint}</li>)}
          </ul>
          <div className="mt-1 text-[12px]">{t('warning.templateIncompleteHint')}</div>
        </div>
      )}
      {needsProduct ? (
        <div className="mt-4 border border-error/30 bg-badge-fail px-4 py-3 text-[13px] text-error">
          {t('warning.productRequired')}
        </div>
      ) : noProduct && (
        <div className="mt-4 border border-warning/40 bg-badge-warn px-4 py-3 text-[13px] text-warning">
          {t('warning.noProduct', { bucket: `${preview?.format ?? selectedVendor}_default` })}
        </div>
      )}

      {/* Step 2: drop zone + preview side-by-side when preview available */}
      <label className="mt-6 block text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">{t('formatConfig.step2')}</label>
      <div className="mt-2 flex items-stretch gap-6">
        <div
          className={`flex min-h-[220px] flex-[2] flex-col items-center justify-center border-2 border-dashed transition-colors ${isDragOver ? 'border-accent bg-accent/5' : 'border-border-light'}`}
          onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop}
        >
          {uploading ? <Loader2 size={48} className="text-accent animate-spin" /> : <CloudUpload size={48} className="text-text-muted" />}
          <span className="mt-3 font-heading text-[18px] font-semibold text-text-primary">
            {uploading
              ? (cachedFile ? t('formatConfig.retrying') : t('dropzone.uploading'))
              : t('dropzone.title')}
          </span>
          <span className="mt-1 text-[14px] text-text-secondary">{t('dropzone.subtitle')}</span>
          <button
            type="button" onClick={() => fileInputRef.current?.click()} disabled={uploading}
            className="mt-4 bg-accent px-5 py-2.5 font-heading text-[11px] font-bold uppercase tracking-[1px] text-white hover:bg-accent/90 disabled:opacity-50"
          >
            {t('dropzone.browse')}
          </button>
          <input ref={fileInputRef} type="file" accept=".xlsx,.xlsm,.xls,.csv,.txt,.dbf" onChange={handleFileChange} className="hidden" />
        </div>

        {preview && (
          <div className="flex flex-1 flex-col bg-bg-card p-6">
            <h3 className="mb-4 font-heading font-bold">{t('preview.title')}</h3>
            <div className="flex items-center gap-3 border-b border-border-light pb-4">
              <FileSpreadsheet size={20} className="text-success" />
              <span className="text-[13px] font-semibold text-text-primary truncate">{preview.fileName}</span>
            </div>
            <div className="mt-4 grid grid-cols-1 gap-y-2.5">
              {[
                { label: t('preview.wafersDetected'), value: preview.wafersDetected },
                { label: t('preview.diePerWafer'), value: preview.diePerWafer ?? t('preview.variable') },
                { label: t('preview.rows'), value: preview.dataRows.toLocaleString() },
                { label: t('preview.formatMapped'), value: preview.format },
                ...(preview.productId ? [{
                  label: t('preview.product'),
                  value: preview.productFromFile === false
                    ? `${preview.productId} ${t('preview.productChosen')}` : preview.productId,
                }] : []),
                ...(preview.waferPartNo ? [{ label: t('waferPart.label'), value: preview.waferPartNo }] : []),
                ...((preview.lotCount ?? 1) > 1
                  ? [{ label: t('preview.lotCount'), value: preview.lotCount }] : []),
              ].map(({ label, value }) => (
                <div key={label} className="flex items-center justify-between">
                  <span className="text-[13px] text-text-secondary">{label}</span>
                  <span className="text-[13px] font-semibold text-text-primary">{value}</span>
                </div>
              ))}
            </div>
            {(preview.lotCount ?? 1) <= 1 && (
              <div className="mt-2.5 flex items-center justify-between gap-3">
                <label htmlFor="upload-lot" className="text-[13px] text-text-secondary">{t('preview.lot')}</label>
                <div className="flex flex-col items-end">
                  <input id="upload-lot" data-testid="upload-lot" value={lotEdit}
                         onChange={(e) => setLotEdit(e.target.value)}
                         placeholder={t('preview.lotPlaceholder')}
                         className="w-[200px] border border-border-light bg-bg-page px-2 py-1 text-right text-[13px] font-semibold text-text-primary focus:border-primary focus:outline-none" />
                  <span className="mt-0.5 text-[11px] text-text-muted">
                    {lotEdit.trim() && lotEdit.trim() !== (preview.lotId ?? '')
                      ? t('preview.lotTyped', { file: preview.lotId || '—' }) : t('preview.lotHint')}
                  </span>
                </div>
              </div>
            )}
            {(preview.lotCount ?? 1) > 1 && (
              <div className="mt-3 max-h-[160px] overflow-auto border border-border-light bg-bg-page px-3 py-2 text-[12px]">
                <div className="mb-1 font-semibold text-text-secondary">{t('preview.lotsHint')}</div>
                {(preview.lots ?? []).map((l) => (
                  <div key={`${l.product}-${l.lot}`} className="flex justify-between gap-3">
                    <span>{l.product} <span className="font-mono">{l.lot}</span></span>
                    <span className="text-text-muted">{t('preview.lotDies', { n: l.rows })}</span>
                  </div>
                ))}
              </div>
            )}
            {existing && existing.overlap.length > 0 && (
              <div className="mt-4 border border-warning/40 bg-badge-warn px-3 py-2.5 text-[12px] text-text-primary">
                <div className="font-semibold text-warning">
                  {t('duplicate.title', {
                    lot: preview.lotId,
                    n: existing.overlap.length,
                    total: existing.wafers,
                    date: (existing.uploadedAt ?? '').slice(0, 10),
                  })}
                </div>
                {existing.confirmed && (
                  <div className="mt-1 text-text-secondary">{t('duplicate.confirmed')}</div>
                )}
                {(['overwrite', 'keep'] as const).map((v) => (
                  <label key={v} className="mt-1.5 flex cursor-pointer items-start gap-2">
                    <input type="radio" name="on-duplicate" className="mt-0.5"
                           checked={onDuplicate === v} onChange={() => setOnDuplicate(v)} />
                    <span>
                      <b>{t(`duplicate.${v}`)}</b>
                      <span className="text-text-secondary"> — {t(`duplicate.${v}Hint`, { v: existing.version + 1 })}</span>
                    </span>
                  </label>
                ))}
              </div>
            )}
            <button
              type="button" onClick={handleConfirm} disabled={confirming || needsProduct}
              className="mt-5 w-full bg-accent px-5 py-2.5 font-heading text-[11px] font-bold uppercase tracking-[1px] text-white hover:bg-accent/90 disabled:opacity-50"
            >
              {confirming ? t('preview.processing') : t('preview.confirm')}
            </button>
          </div>
        )}
      </div>
    </>
  )
}

/** A file's place in the batch run. `pending` rows are shown before the run
 *  starts, so the list stays the same list throughout, rather than a preview
 *  that gets replaced by a result table. */
interface BatchRow {
  name: string
  status: 'pending' | 'running' | 'ok' | 'fail'
  result?: BatchUploadResult
}

function BatchUpload({ selectedVendor, chooseVendor,
                      vendorCodes, unusableVendors, site, product, setProduct, products }: TabProps) {
  const { t, i18n } = useTranslation('upload')
  const isAdmin = useAuthStore((st) => st.user?.role === 'admin')
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [files, setFiles] = useState<File[]>([])
  const [processing, setProcessing] = useState(false)
  // One row per selected file, updated as each import lands. The previous
  // version posted all 20 files in a single request and rendered nothing until
  // the last one finished, so a working import looked identical to a hang.
  const [rows, setRows] = useState<BatchRow[]>([])
  const [error, setError] = useState('')

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(e.target.files ?? [])
    if (selected.length > 0) {
      setFiles(selected)
      setRows(selected.map((f) => ({ name: f.name, status: 'pending' })))
      // The last run's failures described the last run's files.
      setError('')
    }
    // Cleared so choosing the same files again still fires a change event.
    e.target.value = ''
  }

  const handleStart = async () => {
    if (files.length === 0) return
    setProcessing(true); setError('')
    setRows(files.map((f) => ({ name: f.name, status: 'pending' })))
    const patch = (i: number, next: Partial<BatchRow>) =>
      setRows((prev) => prev.map((r, j) => (j === i ? { ...r, ...next } : r)))

    for (let i = 0; i < files.length; i++) {
      patch(i, { status: 'running' })
      try {
        // One 型號 for the whole batch: a shipping list's wafers, uploaded together.
        const r = await batchUploadOne(files[i], selectedVendor, i18n.language, site, product)
        patch(i, { status: r.success ? 'ok' : 'fail', result: r })
      } catch (err: unknown) {
        // A transport failure kills this file, not the run: the remaining
        // files are independent imports and should still be attempted.
        patch(i, {
          status: 'fail',
          result: {
            fileName: files[i].name, success: false,
            error: err instanceof Error ? err.message : t('error.uploadFailed'),
          },
        })
      }
    }
    setProcessing(false)
  }

  const successCount = rows.filter((r) => r.status === 'ok').length
  const failCount = rows.filter((r) => r.status === 'fail').length
  const doneCount = successCount + failCount
  const started = processing || doneCount > 0

  return (
    <div className="mt-7 flex flex-col gap-6">
      {error && <div className="bg-badge-fail text-error text-sm px-4 py-2.5 font-medium">{error}</div>}

      <div className={`${isAdmin ? 'pt-5' : ''} bg-bg-card p-6 flex flex-wrap gap-6 items-end`}>
        <div className="flex flex-col gap-1.5">
          <label className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">{t('formatConfig.vendor')}</label>
          <SearchSelect
            items={vendorCodes}
            value={selectedVendor}
            onChange={chooseVendor}
            placeholder={t('formatConfig.autoDetectVendor')}
            className="min-w-[180px]"
            unavailable={unusableVendors}
          />
        </div>

        <ProductField vendor={selectedVendor} product={product} setProduct={setProduct}
                      products={products} className="min-w-[200px]" />

        <div className="flex flex-col gap-1.5 flex-1">
          <label className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">{t('batch.title')}</label>
          <div className="flex gap-3 items-center">
            <button
              type="button" onClick={() => fileInputRef.current?.click()}
              className="bg-bg-page border border-border-light px-4 py-2 text-sm text-text-secondary hover:bg-border-light transition-colors"
            >
              {t('batch.selectFiles')}
            </button>
            {files.length > 0 && (
              <span className="text-sm text-text-primary font-medium">
                {t('batch.selectedCount', { count: files.length })}
              </span>
            )}
            <input ref={fileInputRef} type="file" accept=".xlsx,.xlsm,.xls,.csv,.txt,.dbf" multiple onChange={handleFileChange} className="hidden" />
          </div>
        </div>

        <button
          type="button" onClick={handleStart} disabled={files.length === 0 || processing}
          className="bg-accent text-white px-5 py-2 font-heading text-[11px] font-bold uppercase tracking-[1px] hover:bg-accent/90 disabled:opacity-50 flex items-center gap-2"
        >
          {processing && <Loader2 size={14} className="animate-spin" />}
          {processing ? t('batch.processing') : t('batch.start')}
        </button>
      </div>

      {rows.length > 0 && (
        <div className="bg-bg-card p-6">
          <div className="flex items-center gap-4 mb-4">
            <h3 className="font-heading font-bold">
              {started ? t('batch.results') : t('batch.pending')}
            </h3>
            {started && (
              <span className="text-sm text-text-secondary tabular-nums">
                {doneCount} / {rows.length}
              </span>
            )}
            {successCount > 0 && (
              <span className="bg-badge-pass text-success text-[12px] font-semibold px-2.5 py-1">
                {successCount} {t('batch.success')}
              </span>
            )}
            {failCount > 0 && (
              <span className="bg-badge-fail text-error text-[12px] font-semibold px-2.5 py-1">
                {failCount} {t('batch.failed')}
              </span>
            )}
          </div>

          {started && (
            <div className="h-1 bg-border-light mb-4">
              <div
                className="h-full bg-accent transition-[width] duration-300"
                style={{ width: `${(doneCount / rows.length) * 100}%` }}
              />
            </div>
          )}

          <div className="flex flex-col gap-2">
            {rows.map((r, i) => (
              <div
                key={i}
                className={`flex items-start gap-3 p-3 border ${
                  r.status === 'fail' ? 'border-error/30 bg-badge-fail/30'
                  : r.status === 'running' ? 'border-accent/40'
                  : 'border-border-light'
                }`}
              >
                {r.status === 'ok' ? <CheckCircle size={16} className="text-success shrink-0 mt-0.5" />
                  : r.status === 'fail' ? <XCircle size={16} className="text-error shrink-0 mt-0.5" />
                  : r.status === 'running' ? <Loader2 size={16} className="text-accent shrink-0 mt-0.5 animate-spin" />
                  : <FileSpreadsheet size={16} className="text-text-muted shrink-0 mt-0.5" />}

                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium text-text-primary truncate">{r.name}</span>
                    {/* The supplier badge. With auto-detect on this is the only
                        place the uploader learns what the file was read as. */}
                    {r.result?.vendor && (
                      <span className="bg-accent/15 text-accent text-[11px] font-semibold px-2 py-0.5 shrink-0">
                        {r.result.vendor}
                        {r.result.vendorName ? ` ${r.result.vendorName}` : ''}
                      </span>
                    )}
                  </div>
                  {r.status === 'ok' && r.result ? (
                    <span className="text-xs text-text-secondary">
                      {r.result.productCode ? `${r.result.productCode} · ` : ''}{r.result.lotCode} · {t('batch.wafers', { count: r.result.waferCount })} · {t('batch.rows', { count: r.result.totalRows })}
                    </span>
                  ) : r.status === 'fail' ? (
                    <span className="text-xs text-error">{r.result?.error}</span>
                  ) : (
                    <span className="text-xs text-text-muted">
                      {r.status === 'running' ? t('batch.importing')
                        : started ? t('batch.queued')
                        : t('batch.notStarted')}
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

export default function UploadPage() {
  const { t } = useTranslation('upload')
  const [mode, setMode] = useState<Mode>('single')
  const [vendorCodes, setVendorCodes] = useState<string[]>([])
  const [selectedVendor, setSelectedVendor] = useState('')
  // Whether the vendor in the field was chosen by the person or merely adopted
  // from the last file's detection. Only the second kind may be replaced: a
  // vendor someone picked on purpose is an instruction, not a leftover.
  const pickedByUser = useRef(false)
  // A 型號 belongs to one vendor, so a different vendor clears it.
  const [product, setProduct] = useState('')
  // Kept with the site it was loaded for, so a site change shows nothing stale
  // while the next list loads.
  const [loaded, setLoaded] = useState<{ site: string; list: Product[] }>({ site: '', list: [] })
  const chooseVendor = useCallback((v: string) => {
    pickedByUser.current = true
    if (v !== selectedVendor) setProduct('')
    setSelectedVendor(v)
  }, [selectedVendor])
  const switchMode = (m: Mode) => {
    // The other tab is a different upload. A vendor the last file merely
    // detected says nothing about the files about to be chosen here.
    if (!pickedByUser.current) setSelectedVendor('')
    setMode(m)
  }
  // Vendors this site can see but has no template for. Shown, and shown as
  // unpickable: selecting one only fails later at upload time.
  const [unusableVendors, setUnusableVendors] = useState<Record<string, string>>({})
  const user = useAuthStore((s) => s.user)
  const isAdmin = user?.role === 'admin'
  // An administrator has no 廠區 of their own, and a lot written without one is
  // invisible to every site user — not shared. So they pick one, and the server
  // refuses the upload until they do. A site user's own site is implicit.
  const [site, setSite] = useState(isAdmin ? '' : (user?.domain ?? ''))

  useEffect(() => {
    getVendors().then((list) => {
      setVendorCodes(list.map((v) => v.code))
      const blocked: Record<string, string> = {}
      for (const v of list) {
        // The server already scoped templateSites to this caller, so the
        // site/admin reasoning no longer has to be repeated here.
        if (cannotUpload(v)) {
          blocked[v.code] = t('noTemplateForSite')
        }
        // Switched off at this site: kept with all its data, but no new CP.
        if (site && (v.disabledSites ?? []).includes(site)) {
          blocked[v.code] = t('vendorDisabledHere')
        }
      }
      setUnusableVendors(blocked)
      // Leave vendor blank so the server auto-detects it from the dropped file.
    }).catch(() => {})
  }, [user, t, site])

  // This site's products, for the 型號 field. An administrator sees the site
  // picked above; nothing until one is.
  useEffect(() => {
    if (!site) return
    getProducts(site).then((list) => setLoaded({ site, list }))
      .catch(() => setLoaded({ site, list: [] }))
  }, [site])
  const products = site && loaded.site === site ? loaded.list : []

  return (
    <div className="p-12">
      <PageHeader title={t('title')} subtitle={t('subtitle')} />

      {/* Mode toggle tabs */}
      <div className="flex gap-0 mt-6 border-b border-border-light">
        {(['single', 'batch'] as Mode[]).map((m) => (
          <button
            key={m}
            onClick={() => switchMode(m)}
            className={`px-5 py-2.5 font-heading text-[11px] font-bold uppercase tracking-[1px] transition-colors border-b-2 -mb-px ${
              mode === m ? 'border-accent text-accent' : 'border-transparent text-text-tertiary hover:text-text-primary'
            }`}
          >
            {m === 'single' ? t('modeSingle') : t('modeBatch')}
          </button>
        ))}
      </div>

      {/* Which site this lands in, stacked onto the step below rather than
          floating in a box of its own — it is part of "what is this upload",
          not a separate task. */}
      {isAdmin && (
        <div className="mt-6 flex flex-wrap items-center gap-3 bg-bg-card px-6 pt-5">
          <span className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
            {t('uploadSite')}
          </span>
          <Select
            className="w-40"
            placeholder={t('uploadSitePick')}
            value={site}
            onChange={setSite}
            options={siteOptions('').slice(1)}
          />
          {!site && (
            <span className="flex items-center gap-1.5 text-[12px] text-warning">
              <AlertTriangle size={13} /> {t('uploadSiteRequired')}
            </span>
          )}
        </div>
      )}

      {mode === 'single'
        ? <SingleUpload site={site} selectedVendor={selectedVendor}
                        setSelectedVendor={setSelectedVendor} chooseVendor={chooseVendor}
                        pickedByUser={pickedByUser}
                        vendorCodes={vendorCodes} unusableVendors={unusableVendors}
                        product={product} setProduct={setProduct} products={products} />
        : <BatchUpload site={site} selectedVendor={selectedVendor}
                       setSelectedVendor={setSelectedVendor} chooseVendor={chooseVendor}
                       pickedByUser={pickedByUser}
                       vendorCodes={vendorCodes} unusableVendors={unusableVendors}
                       product={product} setProduct={setProduct} products={products} />}
    </div>
  )
}
