import { useState, useEffect, useRef } from 'react'
import { ChevronDown, Plus, Search } from 'lucide-react'

interface SearchSelectProps {
  items: string[]
  value: string
  onChange: (value: string) => void
  placeholder?: string
  disabled?: boolean
  className?: string
  align?: 'left' | 'right'
  /**
   * Items that are shown but cannot be picked, mapped to the reason why.
   * Hiding them instead would leave someone who knows the item exists hunting
   * for it; showing why it is unavailable tells them what to fix.
   */
  unavailable?: Record<string, string>
  /**
   * Let the typed text be chosen even when it matches nothing.
   *
   * For the cases where the list cannot be complete yet: a spec sheet usually
   * arrives before the first CP file, so the product or the test it names may
   * not exist here at all. Refusing the name would mean the limits cannot be
   * recorded until the data shows up, which is backwards.
   */
  allowCustom?: boolean
  /** Rendered on the create row; receives the typed text. */
  customLabel?: (query: string) => string
  /** Placeholder for the type-ahead box inside the dropdown. */
  searchPlaceholder?: string
  /**
   * A name to show for an item, keyed by the item itself. The item stays the
   * value — a 型號's code, which is what lots and uploads match on — and the
   * name is what a person recognises. Both are searchable.
   */
  labels?: Record<string, string>
}

// Traditional -> simplified for the characters in supplier and site names, so
// 綠星 finds 绿星 (the same pairs the server uses for vendor search).
const T2S: Record<string, string> = Object.fromEntries(
  Array.from('廣閎綠順東強創圓陽漢蘭華電體導達實億鴻聯興門進發業國際龍長豐輝與韓觀傑銳邁場勝佳鈞納潔錫蘇寧開環灣廠臺訊樣規數據號').map((c, i) => [c, '广闳绿顺东强创圆阳汉兰华电体导达实亿鸿联兴门进发业国际龙长丰辉与韩观杰锐迈场胜佳钧纳洁锡苏宁开环湾厂台讯样规数据号'[i]]))
const fold = (s: string) => Array.from(s.toLowerCase()).map((c) => T2S[c] ?? c).join('')

export default function SearchSelect({
  items,
  value,
  onChange,
  placeholder = '-- 請選擇 --',
  disabled = false,
  className = '',
  align = 'left',
  unavailable = {},
  allowCustom = false,
  customLabel = (q) => `使用「${q}」`,
  searchPlaceholder = '搜尋參數...',
  labels = {},
}: SearchSelectProps) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const ref = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const q = fold(query.trim())
  const filtered = q
    ? items.filter(item => fold(item).includes(q) || fold(labels[item] ?? '').includes(q))
    : items
  // Typing an existing item's name is choosing that item, not inventing a new
  // one — offering "create" there is how a name would become a second code.
  const isKnown = !!q && items.some(item => fold(item) === q || fold(labels[item] ?? '') === q)

  const show = (item: string) => {
    const name = labels[item]
    if (!name) return <>{item}</>
    return (
      <>
        {name}
        <span className="ml-1.5 text-[11px] font-normal text-text-muted">{item}</span>
      </>
    )
  }

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  // A toggle, not an open. It was open-only, so the one gesture everybody
  // tries to dismiss a menu — clicking the thing that opened it — did nothing.
  const handleToggle = () => {
    if (disabled) return
    if (open) { setOpen(false); return }
    setOpen(true)
    setQuery('')
    setTimeout(() => inputRef.current?.focus(), 0)
  }

  const handleSelect = (item: string) => {
    onChange(item)
    setOpen(false)
    setQuery('')
  }

  return (
    <div className={`relative ${className}`} ref={ref}>
      <button
        type="button"
        onClick={handleToggle}
        disabled={disabled}
        className="w-full flex items-center justify-between border border-border-light bg-white px-3 py-2 text-[13px] text-text-primary hover:border-accent/60 disabled:opacity-40 disabled:cursor-not-allowed"
      >
        <span className={value ? 'text-text-primary truncate' : 'text-text-muted truncate'}>
          {value ? show(value) : placeholder}
        </span>
        <ChevronDown size={14} className="text-text-muted flex-shrink-0 ml-2" />
      </button>

      {open && (
        <div className={`absolute z-50 top-full ${align === 'right' ? 'right-0' : 'left-0'} w-full min-w-[220px] mt-1 bg-white border border-border-light shadow-md`}>
          <div className="flex items-center gap-2 px-3 py-2 border-b border-border-light">
            <Search size={13} className="text-text-muted flex-shrink-0" />
            <input
              ref={inputRef}
              type="text"
              value={query}
              onChange={e => setQuery(e.target.value)}
              onKeyDown={e => e.key === 'Escape' && setOpen(false)}
              placeholder={searchPlaceholder}
              className="flex-1 text-[13px] outline-none bg-transparent text-text-primary placeholder:text-text-muted"
            />
          </div>
          <ul className="max-h-[180px] overflow-y-auto">
            {allowCustom && query.trim() && !isKnown && (
              <li
                onClick={() => handleSelect(query.trim())}
                className="flex items-center gap-2 border-b border-border-light px-3 py-2
                           text-[13px] cursor-pointer text-accent hover:bg-bg-page"
              >
                <Plus size={13} className="shrink-0" />
                <span className="truncate">{customLabel(query.trim())}</span>
              </li>
            )}
            {filtered.length === 0 && !(allowCustom && query.trim()) ? (
              <li className="px-3 py-2 text-[13px] text-text-muted">無符合結果</li>
            ) : (
              filtered.map(item => {
                const reason = unavailable[item]
                if (reason) {
                  return (
                    <li
                      key={item}
                      title={reason}
                      className="px-3 py-2 text-[13px] cursor-not-allowed flex items-center gap-3"
                    >
                      <span className="text-text-muted/50 flex-1 truncate">{show(item)}</span>
                      <span className="text-[11px] text-text-muted bg-border-light px-2 py-0.5 shrink-0">
                        {reason}
                      </span>
                    </li>
                  )
                }
                return (
                  <li
                    key={item}
                    onClick={() => handleSelect(item)}
                    className={`px-3 py-2 text-[13px] cursor-pointer hover:bg-bg-page ${item === value ? 'bg-bg-page font-semibold text-text-primary' : 'text-text-secondary'}`}
                  >
                    {show(item)}
                  </li>
                )
              })
            )}
          </ul>
        </div>
      )}
    </div>
  )
}
