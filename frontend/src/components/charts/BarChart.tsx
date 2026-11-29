import { useId, useState } from 'react'

/**
 * Single-series column chart (magnitude). One hue (palette blue), rounded data end anchored to
 * the baseline, 2px gaps, recessive grid, a hover/focus tooltip on every column and a table
 * view, so values never depend on reading the chart alone.
 */
export interface Bar {
  label: string
  value: number
  /** Tooltip text; defaults to "label: value". */
  detail?: string
}

const BLUE = '#257de0'
const GRID = '#e2e8f0'
const INK = '#475569'

function niceMax(v: number): number {
  if (v <= 0) return 1
  const p = 10 ** Math.floor(Math.log10(v))
  const n = v / p
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p
}

export function BarChart({
  title,
  data,
  valueLabel,
  height = 180,
  format = (v: number) => String(v),
}: {
  title: string
  data: Bar[]
  valueLabel: string
  height?: number
  format?: (v: number) => string
}) {
  const id = useId()
  const [hover, setHover] = useState<number | null>(null)
  const [table, setTable] = useState(false)
  const width = 600
  const pad = { top: 12, right: 8, bottom: 28, left: 36 }
  const max = niceMax(Math.max(0, ...data.map((d) => d.value)))
  const plotW = width - pad.left - pad.right
  const plotH = height - pad.top - pad.bottom
  const slot = data.length ? plotW / data.length : plotW
  const barW = Math.max(4, Math.min(48, slot - 2))
  const ticks = [0, max / 2, max]
  const y = (v: number) => pad.top + plotH - (v / max) * plotH

  return (
    <figure className="w-full" aria-labelledby={`${id}-t`}>
      <div className="mb-1 flex items-center justify-between">
        <figcaption id={`${id}-t`} className="text-sm font-medium text-slate-800">
          {title}
        </figcaption>
        <button type="button" className="text-xs text-indigo-700 hover:underline" onClick={() => setTable(!table)}>
          {table ? 'Show chart' : 'Show table'}
        </button>
      </div>
      {table ? (
        <table className="w-full text-left text-sm">
          <thead className="text-xs text-slate-500">
            <tr>
              <th className="py-1 font-medium">Group</th>
              <th className="py-1 text-right font-medium">{valueLabel}</th>
            </tr>
          </thead>
          <tbody>
            {data.map((d) => (
              <tr key={d.label} className="border-t border-slate-100">
                <td className="py-1">{d.label}</td>
                <td className="py-1 text-right tabular-nums">{format(d.value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="relative">
          <svg viewBox={`0 0 ${width} ${height}`} className="h-auto w-full" role="img" aria-label={`${title} (${valueLabel})`}>
            {ticks.map((t) => (
              <g key={t}>
                <line x1={pad.left} x2={width - pad.right} y1={y(t)} y2={y(t)} stroke={GRID} strokeWidth={1} />
                <text x={pad.left - 6} y={y(t) + 4} textAnchor="end" fontSize={11} fill={INK}>
                  {format(t)}
                </text>
              </g>
            ))}
            {data.map((d, i) => {
              const x = pad.left + i * slot + (slot - barW) / 2
              const h = Math.max(0, (d.value / max) * plotH)
              const r = Math.min(4, barW / 2, h)
              const top = pad.top + plotH - h
              const path =
                h <= 0
                  ? ''
                  : `M ${x} ${pad.top + plotH} V ${top + r} Q ${x} ${top} ${x + r} ${top} H ${x + barW - r} Q ${x + barW} ${top} ${x + barW} ${top + r} V ${pad.top + plotH} Z`
              return (
                <g
                  key={d.label}
                  tabIndex={0}
                  role="graphics-symbol"
                  aria-label={d.detail ?? `${d.label}: ${format(d.value)}`}
                  onMouseEnter={() => setHover(i)}
                  onMouseLeave={() => setHover(null)}
                  onFocus={() => setHover(i)}
                  onBlur={() => setHover(null)}
                  className="outline-none"
                >
                  {/* Hit target taller and wider than the mark. */}
                  <rect x={pad.left + i * slot} y={pad.top} width={slot} height={plotH} fill="transparent" />
                  {path && <path d={path} fill={BLUE} opacity={hover === null || hover === i ? 1 : 0.55} />}
                  {data.length <= 20 && (
                    <text x={x + barW / 2} y={height - 10} textAnchor="middle" fontSize={11} fill={INK}>
                      {d.label}
                    </text>
                  )}
                </g>
              )
            })}
            <line x1={pad.left} x2={width - pad.right} y1={pad.top + plotH} y2={pad.top + plotH} stroke="#94a3b8" strokeWidth={1} />
          </svg>
          {hover !== null && data[hover] && (
            <div
              role="tooltip"
              className="pointer-events-none absolute top-0 rounded bg-slate-900 px-2 py-1 text-xs text-white shadow"
              style={{ left: `${((pad.left + hover * slot + slot / 2) / width) * 100}%`, transform: 'translateX(-50%)' }}
            >
              {data[hover].detail ?? `${data[hover].label}: ${format(data[hover].value)}`}
            </div>
          )}
        </div>
      )}
    </figure>
  )
}
