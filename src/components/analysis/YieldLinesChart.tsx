import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLevelNames } from '@/i18n/levels'
import ChartTooltip from './ChartTooltip'

export interface YieldPoint {
  key: string
  label: string
  sub?: string
  cp: number | null
  inner: number | null
  qc: number | null
  pat: number | null
}

const SERIES = [
  { id: 'cp', color: 'var(--color-accent)' },
  { id: 'inner', color: '#d08a1e' },
  { id: 'qc', color: '#2f6fb3' },
  { id: 'pat', color: '#7b4fb0' },
] as const

/**
 * CP / 內規 / QC / PAT yields side by side, one point per lot or per wafer
 * (強茂: 良率趨勢顯示三種規格的良率與 SYL 良率，可選擇以批或以片顯示).
 * Evenly spaced in the order the lots were tested: wafers have no date of
 * their own, and a per-wafer line spaced by time would stack a lot's wafers
 * onto one x.
 */
export default function YieldLinesChart({ points }: { points: YieldPoint[] }) {
  const { t } = useTranslation('analysis')
  const L = useLevelNames()
  const [hover, setHover] = useState<number | null>(null)
  const names: Record<string, string> = { cp: L.cp, inner: L.tmtt, qc: L.special, pat: t('yields.pat') }

  const present = SERIES.filter((s) => points.some((p) => p[s.id] !== null))
  if (points.length < 1 || !present.length) {
    return <p className="py-10 text-center text-sm text-text-muted">{t('yields.empty')}</p>
  }

  const W = 900
  const H = 240
  const PAD = { top: 18, right: 20, bottom: 46, left: 52 }
  const plotW = W - PAD.left - PAD.right
  const plotH = H - PAD.top - PAD.bottom
  const vals = present.flatMap((s) => points.map((p) => p[s.id]).filter((v): v is number => v !== null))
  const lo = Math.max(0, Math.floor((Math.min(...vals) - 2) / 5) * 5)
  const hi = 100
  const toX = (i: number) => PAD.left + (points.length === 1 ? plotW / 2 : (plotW * i) / (points.length - 1))
  const toY = (v: number) => PAD.top + plotH - ((v - lo) / (hi - lo || 1)) * plotH
  const ticks = Array.from({ length: 5 }, (_, i) => lo + ((hi - lo) * i) / 4)
  const every = Math.max(1, Math.ceil(points.length / 14))
  const hovered = hover !== null ? points[hover] : null

  return (
    <div className="relative">
      <div className="mb-2 flex flex-wrap gap-4 text-[12px] text-text-secondary">
        {present.map((s) => (
          <span key={s.id} className="flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-4" style={{ background: s.color }} />{names[s.id]}
          </span>
        ))}
      </div>
      <svg width="100%" viewBox={`0 0 ${W} ${H}`} style={{ minWidth: 620 }} onMouseLeave={() => setHover(null)}>
        {ticks.map((v) => (
          <g key={v}>
            <line x1={PAD.left} y1={toY(v)} x2={W - PAD.right} y2={toY(v)}
                  stroke="var(--color-border-light)" strokeDasharray="4 3" />
            <text x={PAD.left - 8} y={toY(v) + 4} textAnchor="end" fontSize="10"
                  fill="var(--color-text-muted)">{v.toFixed(0)}%</text>
          </g>
        ))}
        {present.map((s) => {
          const segs: string[] = []
          let open = false
          points.forEach((p, i) => {
            const v = p[s.id]
            if (v === null) { open = false; return }
            segs.push(`${open ? 'L' : 'M'}${toX(i)},${toY(v)}`)
            open = true
          })
          return (
            <g key={s.id}>
              <path d={segs.join(' ')} fill="none" stroke={s.color} strokeWidth={1.6} />
              {points.map((p, i) => p[s.id] !== null && (
                <circle key={i} cx={toX(i)} cy={toY(p[s.id] as number)} r={hover === i ? 3.5 : 2.2} fill={s.color} />
              ))}
            </g>
          )
        })}
        {points.map((p, i) => (
          <g key={p.key}>
            <rect x={toX(i) - plotW / Math.max(points.length, 1) / 2} y={PAD.top}
                  width={plotW / Math.max(points.length, 1)} height={plotH}
                  fill="transparent" onMouseEnter={() => setHover(i)} />
            {i % every === 0 && (
              <text x={toX(i)} y={H - PAD.bottom + 16} textAnchor="middle" fontSize="9"
                    fill="var(--color-text-secondary)">
                {p.label.length > 14 ? `${p.label.slice(0, 13)}…` : p.label}
              </text>
            )}
          </g>
        ))}
      </svg>
      {hovered && hover !== null && (
        <ChartTooltip
          xPct={(toX(hover) / W) * 100}
          yPct={30}
          title={hovered.label}
          subtitle={hovered.sub}
          rows={present.map((s) => ({
            label: names[s.id],
            value: hovered[s.id] === null ? '—' : `${(hovered[s.id] as number).toFixed(2)}%`,
          }))}
        />
      )}
    </div>
  )
}
