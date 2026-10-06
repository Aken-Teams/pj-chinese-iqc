import { createPortal } from 'react-dom'
import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, Loader2, X } from 'lucide-react'

/**
 * The app's own confirmation, replacing window.confirm.
 *
 * The browser's box is unthemed, says "localhost:12041 顯示" above whatever you
 * wrote, and cannot hold anything but a line of text — so the thing being
 * deleted could only be named inside a sentence, never shown. Here the subject
 * gets its own line, a destructive action gets a red button rather than a
 * generic OK, and an action that takes a moment can show it.
 */
export interface ConfirmOptions {
  title: string
  /** The thing being acted on — shown on its own line, monospaced. */
  subject?: string
  body?: ReactNode
  /** Label for the confirm button; defaults to a plain "confirm". */
  confirmLabel?: string
  /** Red button and warning icon. On for deletions. */
  danger?: boolean
}

export default function ConfirmDialog({
  open,
  options,
  onCancel,
  onConfirm,
}: {
  open: boolean
  options: ConfirmOptions | null
  onCancel: () => void
  onConfirm: () => void | Promise<void>
}) {
  const { t } = useTranslation('common')
  const [busy, setBusy] = useState(false)

  if (!open || !options) return null
  const { title, subject, body, confirmLabel, danger } = options

  async function run() {
    setBusy(true)
    try {
      await onConfirm()
    } finally {
      setBusy(false)
    }
  }

  // Through a portal: a caller may be a table row, and a fixed-position
  // overlay nested inside <tr> is invalid markup that browsers reflow in
  // surprising ways.
  return createPortal(
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40"
      onClick={() => !busy && onCancel()}
    >
      <div className="w-[400px] bg-bg-card shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3 px-5 pt-4">
          <div className="flex min-w-0 items-start gap-2.5">
            {danger && <AlertTriangle size={17} className="mt-0.5 shrink-0 text-error" />}
            <div className="min-w-0">
              <div className="font-heading text-[15px] font-bold text-text-primary">{title}</div>
              {subject && (
                <div className="mt-1 truncate font-mono text-[13px] font-semibold text-text-secondary">
                  {subject}
                </div>
              )}
            </div>
          </div>
          <button
            onClick={() => !busy && onCancel()}
            className="shrink-0 text-text-muted hover:text-text-primary"
          >
            <X size={17} />
          </button>
        </div>

        {body && (
          <div className="px-5 py-3 text-[12.5px] leading-relaxed text-text-secondary">{body}</div>
        )}

        <div className="mt-2 flex items-center justify-end gap-1 border-t border-border-light px-5 py-2.5">
          <button
            onClick={onCancel}
            disabled={busy}
            className="px-3 py-1.5 text-[13px] text-text-secondary hover:text-text-primary disabled:opacity-50"
          >
            {t('actions.cancel')}
          </button>
          <button
            onClick={run}
            disabled={busy}
            className={`flex items-center gap-1.5 px-4 py-1.5 font-heading text-[12px] font-bold
                        uppercase tracking-[1px] text-white disabled:opacity-50 ${
                          danger ? 'bg-error hover:bg-error/90' : 'bg-accent hover:bg-accent/90'
                        }`}
          >
            {busy && <Loader2 size={13} className="animate-spin" />}
            {confirmLabel ?? t('actions.confirm')}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}
