import { createPortal } from 'react-dom'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Copy, Loader2, X, ArrowRight } from 'lucide-react'
import Select from '@/components/ui/Select'
import { siteLabel, siteOptions, siteTone } from '@/config/sites'
import { useAuthStore } from '@/store/authStore'

/**
 * Copy a template or a product's rules into another 廠區. Administrators only —
 * the trigger does not render for anyone else.
 *
 * A site can move its own row between "mine" and "unassigned" from the row
 * itself. Handing one to a *different* site is what lives here, because it has
 * no undo: the wrong target leaves a site parsing files with someone else's
 * layout, or judging material against limits that were never theirs.
 *
 * So the target is never one click away, and the dialog names both ends of the
 * move rather than asking "are you sure?". It is a real dialog rather than
 * window.confirm because the browser's own box cannot show the 徐州 → 無錫 line
 * that is the entire point of the confirmation.
 */
export default function CopyToSiteButton({
  currentDomain,
  label,
  onCopy,
}: {
  /** The 廠區 the row belongs to now; excluded from the targets. */
  currentDomain?: string | null
  /** What is being copied, named in the dialog. */
  label: string
  onCopy: (domain: string | null) => Promise<void>
}) {
  const { t } = useTranslation('settings')
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin')
  const [open, setOpen] = useState(false)
  const [target, setTarget] = useState<string | null | undefined>(undefined)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  if (!isAdmin) return null

  const targets: { value: string; label: string }[] = [
    ...siteOptions('').slice(1).filter((o) => o.value !== currentDomain),
    ...(currentDomain ? [{ value: '', label: t('copySite.unassigned') }] : []),
  ]

  function close() {
    if (busy) return
    setOpen(false)
    setTarget(undefined)
    setError('')
  }

  async function run() {
    if (target === undefined) return
    setBusy(true)
    setError('')
    try {
      await onCopy(target)
      close()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const from = currentDomain ? siteLabel(currentDomain) : t('copySite.unassigned')
  const to = target === undefined
    ? null
    : target ? siteLabel(target) : t('copySite.unassigned')

  return (
    <>
      <button
        type="button"
        onClick={(e) => { e.stopPropagation(); setOpen(true) }}
        title={t('copySite.hint')}
        className="p-1 text-text-muted hover:text-accent cursor-pointer"
      >
        <Copy size={15} />
      </button>

      {open && createPortal(
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40"
          onClick={close}
        >
          <div className="w-[400px] bg-bg-card shadow-xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between gap-3 px-5 pt-4">
              <div className="min-w-0">
                <div className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
                  {t('copySite.title')}
                </div>
                {/* The subject is the heading. A separate "what is copied"
                    label above it only repeated the dialog's own title. */}
                <div className="mt-0.5 truncate font-mono text-[15px] font-semibold text-text-primary">
                  {label}
                </div>
              </div>
              <button onClick={close} className="shrink-0 text-text-muted hover:text-text-primary">
                <X size={17} />
              </button>
            </div>

            <div className="flex flex-col gap-2 px-5 py-4">
              <div className="flex items-center gap-2.5">
                <span className={`px-2.5 py-1 text-[13px] font-semibold ${siteTone(currentDomain)}`}>
                  {from}
                </span>
                <ArrowRight size={15} className="shrink-0 text-text-muted" />
                <Select
                  className="flex-1"
                  placeholder={t('copySite.pick')}
                  value={target === undefined ? '' : (target ?? '__none')}
                  onChange={(v) => setTarget(v === '__none' ? null : v)}
                  options={targets.map((o) => ({
                    value: o.value || '__none', label: o.label,
                  }))}
                />
              </div>

              <p className="text-[12px] leading-relaxed text-text-muted">
                {t('copySite.note')}
              </p>

              {error && (
                <div className="bg-badge-fail px-3 py-2 text-[12.5px] font-medium text-error">
                  {error}
                </div>
              )}
            </div>

            <div className="flex items-center justify-end gap-1 border-t border-border-light px-5 py-2.5">
              <button
                onClick={close}
                disabled={busy}
                className="px-3 py-1.5 text-[13px] text-text-secondary hover:text-text-primary
                           disabled:opacity-50"
              >
                {t('copySite.cancel')}
              </button>
              <button
                onClick={run}
                disabled={busy || target === undefined}
                className={`flex items-center gap-1.5 px-4 py-1.5 font-heading text-[12px]
                            font-bold uppercase tracking-[1px] ${
                              target === undefined
                                // Legible but plainly inert, rather than a faded
                                // accent button that reads as a rendering fault.
                                ? 'cursor-not-allowed bg-bg-page text-text-muted'
                                : 'bg-accent text-white hover:bg-accent/90'
                            } disabled:cursor-not-allowed`}
              >
                {busy && <Loader2 size={13} className="animate-spin" />}
                {to ? t('copySite.confirmTo', { to }) : t('copySite.confirmPlain')}
              </button>
            </div>
          </div>
        </div>,
        document.body,
      )}
    </>
  )
}
