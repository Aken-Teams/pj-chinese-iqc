import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { searchErpChips, type ErpChip } from '@/services/specSources'

/**
 * 強茂 upload: pick the chip (WAF…) from the ERP 用料表 instead of typing a
 * 型號. Picking one sets the 型號 the lot is filed under. `known` is the chip
 * the preview already read off the file or the 型號, shown until someone picks.
 */
export default function WaferPartField({ known, site, onPick, className = '' }: {
  known: string | null | undefined
  site: string
  onPick: (chip: ErpChip) => void
  className?: string
}) {
  const { t } = useTranslation('upload')
  const [q, setQ] = useState('')
  const [picked, setPicked] = useState<string | null>(null)
  const [hits, setHits] = useState<ErpChip[]>([])
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open || q.trim().length < 2) return
    let live = true
    const timer = setTimeout(() => {
      searchErpChips(q.trim(), site).then((r) => { if (live) setHits(r) }).catch(() => {})
    }, 250)
    return () => { live = false; clearTimeout(timer) }
  }, [q, site, open])

  useEffect(() => {
    const close = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [])

  return (
    <div ref={box} className={`relative flex flex-col gap-1.5 ${className}`}>
      <label className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
        {t('waferPart.label')}
      </label>
      <input
        value={open ? q : (picked ?? known ?? '')}
        onFocus={() => { setOpen(true); setQ('') }}
        onChange={(e) => setQ(e.target.value)}
        placeholder={t('waferPart.placeholder')}
        className="border border-border-light bg-white px-3 py-2 text-[13px] outline-none focus:border-accent/60"
      />
      {open && q.trim().length >= 2 && (
        <div className="absolute top-full z-20 mt-1 max-h-[280px] w-[380px] overflow-auto border border-border-light bg-white shadow-lg">
          {hits.length === 0 ? (
            <div className="px-3 py-2 text-[12px] text-text-muted">{t('waferPart.none')}</div>
          ) : hits.map((h) => (
            <button key={`${h.wafer_part_no}-${h.wafer_type}`} type="button"
                    onClick={() => { setPicked(h.wafer_part_no); setOpen(false); onPick(h) }}
                    className="flex w-full items-center justify-between gap-3 px-3 py-1.5 text-left text-[12px] hover:bg-bg-page">
              <span className="font-semibold">{h.wafer_part_no}</span>
              <span className="truncate text-text-secondary">{h.product_code ?? h.wafer_type}</span>
              <span className="shrink-0 text-text-muted">{h.wafer_vendor}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
