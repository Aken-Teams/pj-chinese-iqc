import { createPortal } from 'react-dom'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowRight, Loader2, X } from 'lucide-react'
import Select from '@/components/ui/Select'
import { getVendors, type Vendor } from '@/services/vendors'

/**
 * Move a template to the vendor it belongs to.
 *
 * Several suppliers can ship the same tester format (無錫's 世界先进, 绿星 and
 * 大中), so a template is easily built from the wrong vendor's row - and then
 * reads that supplier's files as someone else's. The dialog names both ends of
 * the move, like the copy-to-site dialog, rather than asking "are you sure?".
 */
export default function MoveFormatVendorDialog({
  formatName,
  currentVendor,
  onClose,
  onMove,
}: {
  formatName: string
  currentVendor: { id: number; code: string; name: string }
  onClose: () => void
  onMove: (vendorId: number) => Promise<void>
}) {
  const { t } = useTranslation('settings')
  const [vendors, setVendors] = useState<Vendor[]>([])
  const [target, setTarget] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    getVendors().then(setVendors).catch(() => setVendors([]))
  }, [])

  async function run() {
    if (!target) return
    setBusy(true)
    setError('')
    try {
      await onMove(Number(target))
      onClose()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const options = vendors
    .filter((v) => v.id !== currentVendor.id)
    .map((v) => ({ value: String(v.id), label: `${v.code} — ${v.name}` }))

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={() => !busy && onClose()}>
      <div className="w-[420px] bg-bg-card shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3 px-5 pt-4">
          <div className="min-w-0">
            <div className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
              {t('moveVendor.title')}
            </div>
            <div className="mt-0.5 truncate font-mono text-[15px] font-semibold text-text-primary">{formatName}</div>
          </div>
          <button onClick={onClose} className="shrink-0 text-text-muted hover:text-text-primary"><X size={17} /></button>
        </div>
        <div className="flex flex-col gap-2 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <span className="px-2.5 py-1 text-[13px] font-semibold bg-accent/10 text-accent">{currentVendor.code}</span>
            <ArrowRight size={15} className="shrink-0 text-text-muted" />
            <Select className="flex-1" placeholder={t('moveVendor.pick')} value={target}
                    onChange={setTarget} options={options} />
          </div>
          <p className="text-[12px] leading-relaxed text-text-muted">{t('moveVendor.note')}</p>
          {error && <div className="bg-badge-fail px-3 py-2 text-[12.5px] font-medium text-error">{error}</div>}
        </div>
        <div className="flex items-center justify-end gap-1 border-t border-border-light px-5 py-2.5">
          <button onClick={onClose} disabled={busy}
                  className="px-3 py-1.5 text-[13px] text-text-secondary hover:text-text-primary disabled:opacity-50">
            {t('moveVendor.cancel')}
          </button>
          <button onClick={run} disabled={busy || !target}
                  className={`flex items-center gap-1.5 px-4 py-1.5 font-heading text-[12px] font-bold uppercase tracking-[1px] ${
                    target ? 'bg-accent text-white hover:bg-accent/90' : 'cursor-not-allowed bg-bg-page text-text-muted'}`}>
            {busy && <Loader2 size={13} className="animate-spin" />}
            {t('moveVendor.confirm')}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}
