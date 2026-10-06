import { useState, type ReactNode } from 'react'
import { MoreHorizontal } from 'lucide-react'

export interface OverflowItem {
  icon?: ReactNode
  label: string
  onClick: () => void
  /** Red, and placed after a divider. For deletions. */
  danger?: boolean
  disabled?: boolean
}

/**
 * The actions that did not earn a button of their own.
 *
 * Both the 廠商管理 template row and the 審核規則 header had grown past the
 * point where a toolbar reads as a list of choices — a template row carried
 * seven controls, the rules header five. Only one or two of those are used
 * routinely; the rest are occasional, and occasional actions cost less here
 * than they do taking permanent width.
 *
 * `size="trigger"` renders as a bordered button to sit among other header
 * buttons; the default is the bare icon used inside a dense row.
 */
export default function OverflowMenu({
  items,
  size = 'icon',
  label,
}: {
  items: OverflowItem[]
  size?: 'icon' | 'trigger'
  /** Text beside the icon, for the bordered variant. */
  label?: string
}) {
  const [open, setOpen] = useState(false)
  const usable = items.filter(Boolean)
  if (usable.length === 0) return null

  return (
    <div className="relative">
      <button
        type="button"
        onClick={(e) => { e.stopPropagation(); setOpen((v) => !v) }}
        // Closing on blur rather than a document listener keeps this a leaf
        // component; the delay lets the item's own click land first.
        onBlur={() => window.setTimeout(() => setOpen(false), 150)}
        className={size === 'trigger'
          ? `flex items-center gap-2 whitespace-nowrap border border-border-light px-3 py-2
             text-sm font-medium text-text-secondary hover:bg-bg-page cursor-pointer`
          : 'p-1 text-text-muted hover:text-text-primary cursor-pointer'}
      >
        <MoreHorizontal size={size === 'trigger' ? 16 : 16} />
        {size === 'trigger' && label}
      </button>

      {open && (
        <div className="absolute right-0 top-full z-30 mt-1 min-w-[170px] border
                        border-border-light bg-bg-card py-1 shadow-lg">
          {usable.map((it, i) => (
            <button
              key={it.label}
              type="button"
              disabled={it.disabled}
              // preventDefault on mousedown stops the trigger's blur from
              // firing before this button's click.
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => { setOpen(false); it.onClick() }}
              className={`flex w-full items-center gap-2 px-3 py-1.5 text-left text-[13px]
                          hover:bg-bg-page disabled:cursor-not-allowed disabled:opacity-40
                          ${it.danger ? 'text-error' : 'text-text-secondary'}
                          ${it.danger && i > 0 ? 'mt-1 border-t border-border-light pt-2' : ''}`}
            >
              {it.icon}{it.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
