import { createPortal } from 'react-dom'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Building2, Loader2, X } from 'lucide-react'
import { siteLabel, siteTone } from '@/config/sites'
import { getVendorSites, setVendorSites, type VendorSiteUse } from '@/services/vendors'

/**
 * Which 廠區 a vendor is shared with.
 *
 * A vendor is a company and is shared; its templates stay each site's own
 * (with their own share button). Sharing the vendor with another site lets
 * that site see the company and build - or copy - its own template.
 *
 * Any site using the vendor may add another, or take one off again - a wrong
 * tick is undone by the site managers, not an administrator. A site keeping
 * templates or lots for the vendor cannot be taken off; its row says why.
 * Saving asks first, naming each site added and removed.
 */
export default function VendorSitesButton({ vendorId, onChanged }: {
  vendorId: number
  /** The linked sites after a save, so the list can drop a vendor the caller left. */
  onChanged?: (linked: string[]) => void
}) {
  const { t } = useTranslation('settings')
  const [open, setOpen] = useState(false)
  const [sites, setSites] = useState<VendorSiteUse[] | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  // Shown after 儲存: the sites about to be added and removed, to confirm.
  const [confirming, setConfirming] = useState(false)
  const linkedNow = sites?.filter((s) => s.linked).map((s) => s.site) ?? []
  const added = picked.filter((s) => !linkedNow.includes(s))
  const removed = linkedNow.filter((s) => !picked.includes(s))
  // The short names the template share dialog and the badges use (台灣, 無錫).
  const nameOf = (code: string) => siteLabel(code)

  async function show() {
    setOpen(true)
    setError('')
    setSites(null)
    setConfirming(false)
    try {
      const r = await getVendorSites(vendorId)
      setSites(r.sites)
      setPicked(r.sites.filter((s) => s.linked).map((s) => s.site))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  function close() {
    if (busy) return
    setOpen(false)
  }

  function askSave() {
    if (!added.length && !removed.length) { setOpen(false); return }
    setConfirming(true)
  }

  async function save() {
    setBusy(true)
    setError('')
    try {
      const r = await setVendorSites(vendorId, picked)
      setOpen(false)
      onChanged?.(r.sites.filter((s) => s.linked).map((s) => s.site))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  /** Why a linked site's box cannot be cleared, or null when it can. */
  function locked(s: VendorSiteUse): string | null {
    if (!s.linked || s.removable) return null
    return t('vendors.sitesInUse', { templates: s.templates, lots: s.lots })
  }

  return (
    <>
      <button
        type="button"
        onClick={(e) => { e.stopPropagation(); void show() }}
        title={t('vendors.sitesHint')}
        className="flex items-center gap-1 px-2 py-1 text-[11px] text-text-muted border border-border-light
                   hover:text-accent hover:border-accent/50 cursor-pointer"
      >
        <Building2 size={12} /> {t('vendors.sitesButton')}
      </button>

      {open && createPortal(
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={close}>
          <div className="w-[440px] bg-bg-card shadow-xl" onClick={(e) => e.stopPropagation()}
               data-testid="vendor-sites">
            <div className="flex items-start justify-between gap-3 px-5 pt-4">
              <div>
                <div className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
                  {t('vendors.sitesTitle')}
                </div>
                {!confirming && (
                  <p className="mt-1 text-[12.5px] leading-relaxed text-text-secondary">{t('vendors.sitesNote')}</p>
                )}
              </div>
              <button onClick={close} className="shrink-0 text-text-muted hover:text-text-primary">
                <X size={17} />
              </button>
            </div>

            {confirming ? (
              <div className="flex flex-col gap-2 px-5 py-4 text-[13px]" data-testid="vendor-sites-confirm">
                <p className="font-semibold text-text-primary">{t('vendors.sitesConfirmTitle')}</p>
                {added.length > 0 && (
                  <p className="text-text-secondary">
                    {t('vendors.sitesConfirmAdd', { sites: added.map(nameOf).join('、') })}
                  </p>
                )}
                {removed.length > 0 && (
                  <p className="text-text-secondary">
                    {t('vendors.sitesConfirmRemove', { sites: removed.map(nameOf).join('、') })}
                  </p>
                )}
                <p className="text-[12px] leading-relaxed text-text-muted">{t('vendors.sitesConfirmNote')}</p>
                {error && (
                  <div className="bg-badge-fail px-3 py-2 text-[12.5px] font-medium text-error">{error}</div>
                )}
              </div>
            ) : (
            <div className="flex flex-col gap-1 px-5 py-4">
              {!sites && !error && <Loader2 size={16} className="animate-spin text-text-muted" />}
              {sites?.map((s) => {
                const why = locked(s)
                return (
                  <label key={s.site}
                         className={`flex items-center gap-2.5 px-2 py-1.5 ${why ? 'cursor-default' : 'cursor-pointer hover:bg-bg-page'}`}>
                    <input type="checkbox" disabled={!!why} checked={picked.includes(s.site)}
                           onChange={() => setPicked((p) => (p.includes(s.site)
                             ? p.filter((x) => x !== s.site) : [...p, s.site]))} />
                    <span className={`px-1.5 py-0.5 text-[12px] font-semibold ${siteTone(s.site)}`}>{siteLabel(s.site)}</span>
                    {s.mine && <span className="text-[11px] text-text-muted">{t('vendors.sitesMine')}</span>}
                    {why && <span className="ml-auto text-[11px] text-text-muted">{why}</span>}
                  </label>
                )
              })}
              {error && (
                <div className="mt-2 bg-badge-fail px-3 py-2 text-[12.5px] font-medium text-error">{error}</div>
              )}
            </div>
            )}

            <div className="flex items-center justify-end gap-1 border-t border-border-light px-5 py-2.5">
              <button onClick={confirming ? () => setConfirming(false) : close} disabled={busy}
                      className="px-3 py-1.5 text-[13px] text-text-secondary hover:text-text-primary disabled:opacity-50">
                {confirming ? t('vendors.sitesBack') : t('vendors.cancel')}
              </button>
              <button onClick={confirming ? () => void save() : askSave} disabled={busy || !sites}
                      className="flex items-center gap-1.5 bg-accent px-4 py-1.5 font-heading text-[12px]
                                 font-bold uppercase tracking-[1px] text-white hover:bg-accent/90
                                 disabled:cursor-not-allowed disabled:opacity-60">
                {busy && <Loader2 size={13} className="animate-spin" />}
                {confirming ? t('vendors.sitesConfirmOk') : t('vendors.save')}
              </button>
            </div>
          </div>
        </div>,
        document.body,
      )}
    </>
  )
}
