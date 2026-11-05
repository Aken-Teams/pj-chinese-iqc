import { useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight, HelpCircle, X } from 'lucide-react'

export interface HelpStep {
  heading: string
  /** One bullet per line. A line may start with a marker:
   *  '!' makes it a warning callout, '—' a dim aside. `**text**` is picked out
   *  in the accent colour. */
  lines: string[]
}

/** `**text**` picked out in the accent colour. Terms like 型號 + 參數 are the
 *  part someone is scanning for; a wall of one weight hides them. */
function Rich({ text }: { text: string }) {
  return (
    <>
      {text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
        part.startsWith('**') && part.endsWith('**') ? (
          <strong key={i} className="font-semibold text-accent">
            {part.slice(2, -2)}
          </strong>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </>
  )
}

function Line({ text }: { text: string }) {
  if (text.startsWith('!')) {
    return (
      <li className="flex list-none gap-2 border-l-2 border-warning bg-badge-warn px-3 py-2 text-[13px] leading-relaxed text-text-secondary">
        <Rich text={text.slice(1).trim()} />
      </li>
    )
  }
  if (text.startsWith('—')) {
    return (
      <li className="list-none text-[12.5px] leading-relaxed text-text-muted">
        <Rich text={text} />
      </li>
    )
  }
  return (
    <li className="ml-4 list-disc pl-1 text-[13px] leading-relaxed text-text-secondary marker:text-text-muted">
      <Rich text={text} />
    </li>
  )
}

/**
 * The page's own rules, one step at a time.
 *
 * Written as steps rather than as one panel of prose because the first version
 * was six headings of paragraphs and read as a document — which is exactly
 * what nobody opens in the middle of a task. One idea per screen, bullets, and
 * the terms that matter picked out, so a specific question ("does an import
 * delete anything?") can be answered by stepping to the one card about it.
 */
export default function HelpButton({
  title,
  steps,
  label,
}: {
  title: string
  steps: HelpStep[]
  /** Accessible name for the trigger. */
  label: string
}) {
  const [open, setOpen] = useState(false)
  const [i, setI] = useState(0)

  const last = steps.length - 1
  const go = (n: number) => setI(Math.max(0, Math.min(last, n)))

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
      if (e.key === 'ArrowRight') setI((v) => Math.min(last, v + 1))
      if (e.key === 'ArrowLeft') setI((v) => Math.max(0, v - 1))
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, last])

  if (steps.length === 0) return null

  return (
    <>
      <button
        type="button"
        aria-label={label}
        title={label}
        onClick={() => { setI(0); setOpen(true) }}
        className="text-text-muted hover:text-accent focus:text-accent focus:outline-none cursor-pointer"
      >
        <HelpCircle size={18} />
      </button>

      {open && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40 p-6"
          onClick={() => setOpen(false)}
        >
          <div
            className="flex w-full max-w-[560px] flex-col bg-bg-card"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex shrink-0 items-center justify-between border-b border-border-light px-5 py-3.5">
              <h3 className="font-heading text-[15px] font-bold text-text-primary">
                {title}
              </h3>
              <div className="flex items-center gap-3">
                <span className="text-[11px] tabular-nums text-text-muted">
                  {i + 1} / {steps.length}
                </span>
                <button
                  onClick={() => setOpen(false)}
                  className="p-1 text-text-muted hover:text-text-primary cursor-pointer"
                >
                  <X size={17} />
                </button>
              </div>
            </div>

            {/* All steps side by side and slid into view, so moving between
                them reads as one thing with several parts rather than as the
                panel being replaced each time. */}
            <div className="overflow-hidden">
              <div
                className="flex transition-transform duration-300 ease-out"
                style={{ transform: `translateX(-${i * 100}%)` }}
              >
                {steps.map((s) => (
                  <div key={s.heading} className="w-full shrink-0 px-5 py-5">
                    <h4 className="mb-3 font-heading text-[13px] font-bold tracking-[0.3px] text-text-primary">
                      {s.heading}
                    </h4>
                    <ul className="flex flex-col gap-2">
                      {s.lines.map((line, n) => (
                        <Line key={n} text={line} />
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            </div>

            <div className="flex shrink-0 items-center justify-between border-t border-border-light px-5 py-3">
              <button
                onClick={() => go(i - 1)}
                disabled={i === 0}
                className="flex items-center gap-1 px-2 py-1 text-[12px] text-text-secondary hover:text-accent cursor-pointer disabled:opacity-30 disabled:cursor-not-allowed disabled:hover:text-text-secondary"
              >
                <ChevronLeft size={14} />
              </button>

              <div className="flex items-center gap-1.5">
                {steps.map((s, n) => (
                  <button
                    key={s.heading}
                    onClick={() => go(n)}
                    aria-label={s.heading}
                    className={`h-1.5 rounded-full transition-all cursor-pointer ${
                      n === i ? 'w-5 bg-accent' : 'w-1.5 bg-border-light hover:bg-text-muted'
                    }`}
                  />
                ))}
              </div>

              <button
                onClick={() => go(i + 1)}
                disabled={i === last}
                className="flex items-center gap-1 px-2 py-1 text-[12px] text-text-secondary hover:text-accent cursor-pointer disabled:opacity-30 disabled:cursor-not-allowed disabled:hover:text-text-secondary"
              >
                <ChevronRight size={14} />
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}
