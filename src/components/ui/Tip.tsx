import { useRef, useState } from 'react'
import { createPortal } from 'react-dom'

interface TipProps {
  /** Lines to show. Empty or all-blank means no tip at all. */
  lines?: (string | null | undefined)[]
  children: React.ReactNode
  /** Wrapper element. A table cell needs its own tag, not a span inside one. */
  as?: 'span' | 'td'
  className?: string
}

/**
 * A hover explanation in the app's own voice.
 *
 * The browser's `title` attribute was doing this job and did it badly: it
 * cannot be styled, it waits about a second before appearing, it vanishes
 * after a few more, and multi-line text renders differently in every browser.
 * For a number whose whole purpose is to be questioned — a yield of 39%, a
 * threshold of 90% — the explanation has to arrive when the eye is still on
 * the number.
 *
 * Rendered into document.body in viewport coordinates, so it is not clipped by
 * a scrolling panel or a table with overflow, which is where these numbers
 * live.
 */
export default function Tip({ lines, children, as = 'span', className = '' }: TipProps) {
  const [at, setAt] = useState<{ x: number; y: number } | null>(null)
  const ref = useRef<HTMLElement>(null)

  const text = (lines ?? []).filter((l): l is string => !!l && !!l.trim())
  const Tag = as as 'span'

  const show = () => {
    const el = ref.current
    if (!el || !text.length) return
    const r = el.getBoundingClientRect()
    setAt({ x: r.left + r.width / 2, y: r.top })
  }

  return (
    <Tag
      ref={ref as never}
      className={className}
      onMouseEnter={show}
      onMouseLeave={() => setAt(null)}
    >
      {children}
      {at && createPortal(
        <div
          role="tooltip"
          style={{
            position: 'fixed',
            // Above the element, centred on it, and nudged back inside the
            // window so a cell at either edge is still readable.
            left: Math.min(Math.max(at.x, 150), window.innerWidth - 150),
            top: at.y - 8,
            transform: 'translate(-50%, -100%)',
          }}
          className="pointer-events-none z-[70] max-w-[320px] border border-border-light
                     bg-bg-card px-3 py-2 text-left text-[12px] leading-relaxed
                     text-text-secondary shadow-lg"
        >
          {text.map((line, i) => (
            <div key={i} className={i === 0 ? 'font-semibold text-text-primary' : 'mt-0.5'}>
              {line}
            </div>
          ))}
        </div>,
        document.body,
      )}
    </Tag>
  )
}
