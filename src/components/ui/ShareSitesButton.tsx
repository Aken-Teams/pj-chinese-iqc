import { createPortal } from 'react-dom'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Loader2, Share2, X } from 'lucide-react'
import { siteLabel, siteOptions, siteTone } from '@/config/sites'
import { useAuthStore } from '@/store/authStore'

/**
 * Which other 廠區 may use a template (migration 034).
 *
 * 岡山, 徐州 and 無錫 get the same CP file from many of the same suppliers.
 * Copying a template to each site left three copies that drifted apart; a
 * shared template is kept once and every site it is shared with uses it.
 *
 * Shows who it is shared with on the row. Only the owning site and
 * administrators may change that — a site it was shared with sees where it
 * came from, and no control.
 */
export default function ShareSitesButton({
  ownerDomain,
  shared,
  onSave,
}: {
  ownerDomain?: string | null
  shared: string[]
  onSave: (domains: string[]) => Promise<void>
}) {
  const { t } = useTranslation('settings')
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin')
  const userDomain = useAuthStore((s) => s.user?.domain)
  const [open, setOpen] = useState(false)
  const [picked, setPicked] = useState<string[]>(shared)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const mayEdit = isAdmin || (!!ownerDomain && ownerDomain === userDomain)
  const sharedToMe = !isAdmin && !!userDomain && ownerDomain !== userDomain

  // A template with no 廠區 is already every site's; nothing to share.
  if (!ownerDomain) return null

  const targets = siteOptions('').slice(1).filter((o) => o.value !== ownerDomain)

  function toggle(code: string) {
    setPicked((p) => (p.includes(code) ? p.filter((c) => c !== code) : [...p, code]))
  }

  function close() {
    if (busy) return
    setOpen(false)
    setError('')
  }

  async function save() {
    setBusy(true)
    setError('')
    try {
      await onSave([...picked].sort())
      setOpen(false)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const summary = sharedToMe
    ? t('share.fromSite', { site: siteLabel(ownerDomain) })
    : shared.length
      ? t('share.withSites', { sites: shared.map(siteLabel).join('、') })
      : t('share.none')

  return (
    <>
      <button
        type="button"
        disabled={!mayEdit}
        onClick={(e) => { e.stopPropagation(); setPicked(shared); setOpen(true) }}
        title={mayEdit ? t('share.hint') : t('share.ownerOnly')}
        className={`flex items-center gap-1 px-1.5 py-0.5 text-[11px] ${
          shared.length || sharedToMe
            ? 'border border-accent/50 text-accent'
            : 'border border-border-light text-text-muted'
        } ${mayEdit ? 'cursor-pointer hover:bg-accent/5' : 'cursor-default'}`}
      >
        <Share2 size={12} /> {summary}
      </button>

      {open && createPortal(
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={close}>
          <div className="w-[400px] bg-bg-card shadow-xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between gap-3 px-5 pt-4">
              <div>
                <div className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
                  {t('share.title')}
                </div>
                <div className="mt-1 text-[13px] text-text-secondary">
                  {t('share.owner')}
                  <span className={`ml-1.5 px-1.5 py-0.5 text-[11px] font-semibold ${siteTone(ownerDomain)}`}>
                    {siteLabel(ownerDomain)}
                  </span>
                </div>
              </div>
              <button onClick={close} className="shrink-0 text-text-muted hover:text-text-primary">
                <X size={17} />
              </button>
            </div>

            <div className="flex flex-col gap-1 px-5 py-4">
              {targets.map((o) => (
                <label key={o.value}
                       className="flex cursor-pointer items-center gap-2.5 px-2 py-1.5 hover:bg-bg-page">
                  <input id={`share-${o.value}`} type="checkbox" checked={picked.includes(o.value)}
                         onChange={() => toggle(o.value)} />
                  <span className={`px-1.5 py-0.5 text-[12px] font-semibold ${siteTone(o.value)}`}>
                    {o.label}
                  </span>
                </label>
              ))}
              <p className="mt-2 text-[12px] leading-relaxed text-text-muted">{t('share.note')}</p>
              {error && (
                <div className="bg-badge-fail px-3 py-2 text-[12.5px] font-medium text-error">{error}</div>
              )}
            </div>

            <div className="flex items-center justify-end gap-1 border-t border-border-light px-5 py-2.5">
              <button onClick={close} disabled={busy}
                      className="px-3 py-1.5 text-[13px] text-text-secondary hover:text-text-primary disabled:opacity-50">
                {t('share.cancel')}
              </button>
              <button onClick={save} disabled={busy}
                      className="flex items-center gap-1.5 bg-accent px-4 py-1.5 font-heading text-[12px]
                                 font-bold uppercase tracking-[1px] text-white hover:bg-accent/90
                                 disabled:cursor-not-allowed disabled:opacity-60">
                {busy && <Loader2 size={13} className="animate-spin" />}
                {t('share.save')}
              </button>
            </div>
          </div>
        </div>,
        document.body,
      )}
    </>
  )
}
