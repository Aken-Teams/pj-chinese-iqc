import { useState, useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { ChevronDown, Check } from 'lucide-react'

export interface SelectOption {
  value: string
  label: string
}

interface SelectProps {
  options: SelectOption[]
  value: string
  onChange: (value: string) => void
  placeholder?: string
  disabled?: boolean
  className?: string
  align?: 'left' | 'right'
  /** 'sm' sits inline in a dense row (a template's 廠區, say) without turning
   *  the row into a form; 'md' is the standalone field; 'field' matches the
   *  height and type size of a text input beside it, for a form row where a
   *  dropdown and an input sit in the same line and should look like siblings
   *  rather than one of them having been shrunk. */
  size?: 'sm' | 'md' | 'field'
  /** What this dropdown chooses, for a row that carries no visible label
   *  because the options name themselves. */
  ariaLabel?: string
}

/**
 * App-styled dropdown to replace native <select> (whose option popup is
 * browser/OS-rendered and can't be themed). Matches SearchSelect's look, minus
 * the search box — for short value/label option lists.
 */
export default function Select({
  options,
  value,
  onChange,
  placeholder = '--',
  disabled = false,
  className = '',
  align = 'left',
  size = 'md',
  ariaLabel,
}: SelectProps) {
  const [open, setOpen] = useState(false)
  // Placement is computed on open so the menu never spills past the viewport:
  // it flips upward when there isn't room below, and caps its height to fit.
  // Where the menu goes on screen. In viewport coordinates, because the menu
  // is rendered into document.body rather than next to the button: inside a
  // panel that scrolls — 判定門檻 is one — an absolutely positioned menu is
  // clipped by that panel, and no z-index helps, because overflow clipping is
  // not a stacking question.
  const [placement, setPlacement] = useState(
    { up: false, maxH: 260, top: 0, left: 0, width: 0 })
  const ref = useRef<HTMLDivElement>(null)
  const btnRef = useRef<HTMLButtonElement>(null)
  // The menu is no longer inside `ref`, so closing on an outside click has to
  // ask it too — otherwise choosing an option counted as clicking outside.
  const menuRef = useRef<HTMLUListElement>(null)

  const selected = options.find((o) => o.value === value)
  const dense = size === 'sm'
  // Padding and type size per variant. 'field' is px-2 py-1 text-[13px], the
  // same as the number inputs it sits next to in 判定門檻.
  const trigger = {
    sm: 'px-1.5 py-0.5 text-[11px] font-semibold',
    field: 'px-2 py-1 text-[13px]',
    md: 'px-3 py-2 text-[13px]',
  }[size]
  const item = {
    sm: 'px-2.5 py-1.5 text-[12px]',
    field: 'px-2.5 py-1.5 text-[13px]',
    md: 'px-3 py-2 text-[13px]',
  }[size]
  const caret = { sm: 11, field: 13, md: 14 }[size]

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      const t = e.target as Node
      if (ref.current?.contains(t) || menuRef.current?.contains(t)) return
      setOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  const toggle = () => {
    if (disabled) return
    if (!open) {
      const rect = btnRef.current?.getBoundingClientRect()
      if (rect) {
        const margin = 8
        const desired = Math.min(260, options.length * 38 + 8)
        const below = window.innerHeight - rect.bottom - margin
        const above = rect.top - margin
        const up = below < desired && above > below
        const maxH = Math.max(120, Math.min(260, up ? above : below))
        setPlacement({
          up, maxH,
          top: up ? rect.top - 4 : rect.bottom + 4,
          left: align === 'right' ? rect.right : rect.left,
          width: rect.width,
        })
      }
    }
    setOpen((v) => !v)
  }

  const handleSelect = (v: string) => {
    onChange(v)
    setOpen(false)
  }

  return (
    <div className={`relative ${className}`} ref={ref}>
      <button
        ref={btnRef}
        type="button"
        onClick={toggle}
        onKeyDown={(e) => e.key === 'Escape' && setOpen(false)}
        disabled={disabled}
        aria-label={ariaLabel}
        className={`w-full flex items-center justify-between border bg-white text-text-primary transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${
          trigger
        } ${open ? 'border-accent' : 'border-border-light hover:border-accent/60'}`}
      >
        <span className={`truncate ${selected ? 'text-text-primary' : 'text-text-muted'}`}>
          {selected ? selected.label : placeholder}
        </span>
        <ChevronDown
          size={caret}
          className={`text-text-muted flex-shrink-0 ${dense ? 'ml-1' : 'ml-2'} transition-transform duration-200 ${open ? 'rotate-180' : ''}`}
        />
      </button>

      {open && createPortal(
        <ul
          ref={menuRef}
          style={{
            position: 'fixed',
            top: placement.up ? undefined : placement.top,
            bottom: placement.up ? window.innerHeight - placement.top : undefined,
            left: align === 'right' ? undefined : placement.left,
            right: align === 'right' ? window.innerWidth - placement.left : undefined,
            minWidth: Math.max(160, placement.width),
            maxHeight: placement.maxH,
          }}
          className="z-[60] overflow-y-auto border border-border-light bg-white py-1 shadow-md"
        >
          {options.map((o) => {
            const active = o.value === value
            return (
              <li
                key={o.value}
                onClick={() => handleSelect(o.value)}
                className={`flex items-center justify-between gap-2 cursor-pointer ${
                  item
                } ${
                  active ? 'bg-bg-page font-semibold text-text-primary' : 'text-text-secondary hover:bg-bg-page'
                }`}
              >
                <span className="truncate">{o.label}</span>
                {active && <Check size={14} className="text-accent flex-shrink-0" />}
              </li>
            )
          })}
        </ul>,
        document.body,
      )}
    </div>
  )
}
