import type { Annotation, StampData, StrokeData } from '../../api/workspace'
import {
  round5,
  sizeToDisplay,
  sizeToNormalized,
  toDisplay,
  toNormalized,
  type Viewport,
} from './geometry'

export type Tool = 'pen' | 'pencil' | 'highlighter' | 'tick' | 'cross' | 'text' | 'eraser' | 'none'

export interface ToolStyle {
  color: string
  /** Stroke width in display pixels at the current zoom. */
  widthPx: number
}

export const TOOL_DEFAULTS: Record<'pen' | 'pencil' | 'highlighter', { color: string; width: number; opacity: number }> = {
  pen: { color: '#d32f2f', width: 0.0025, opacity: 1 },
  pencil: { color: '#475569', width: 0.0012, opacity: 0.9 },
  highlighter: { color: '#facc15', width: 0.018, opacity: 0.35 },
}

export const STAMP_SIZE = 0.035
export const MAX_POINTS = 5000

export function newId(): string {
  return crypto.randomUUID()
}

/** Display-space points of a freehand stroke → normalized stroke data (thinned, capped). */
export function strokeFromDisplay(
  points: Array<[number, number]>,
  v: Viewport,
  tool: 'pen' | 'pencil' | 'highlighter',
  color: string,
  widthPx: number,
): StrokeData | null {
  const out: Array<[number, number]> = []
  let last: [number, number] | null = null
  for (const [px, py] of points) {
    if (last && Math.hypot(px - last[0], py - last[1]) < 0.75) continue // sub-pixel noise
    last = [px, py]
    const [x, y] = toNormalized(px, py, v)
    out.push([round5(x), round5(y)])
  }
  if (out.length === 0) return null
  const step = Math.ceil(out.length / MAX_POINTS)
  const thinned = step > 1 ? out.filter((_, i) => i % step === 0) : out
  return {
    points: thinned,
    width: round5(Math.min(0.2, Math.max(0.0001, sizeToNormalized(widthPx, v)))),
    color,
    opacity: TOOL_DEFAULTS[tool].opacity,
  }
}

/** Stored stroke → SVG path in display pixels. */
export function strokePath(data: StrokeData, v: Viewport): string {
  return data.points
    .map(([x, y], i) => {
      const [px, py] = toDisplay(x, y, v)
      return `${i === 0 ? 'M' : 'L'} ${px.toFixed(2)} ${py.toFixed(2)}`
    })
    .join(' ') + (data.points.length === 1 ? ' l 0.01 0' : '')
}

export function stampFromDisplay(px: number, py: number, v: Viewport, color: string): StampData {
  const [x, y] = toNormalized(px, py, v)
  return { x: round5(x), y: round5(y), size: STAMP_SIZE, color }
}

/** Tick (✓) or cross (✗) centred on the stamp point, in display pixels. */
export function stampPath(type: 'tick' | 'cross', data: StampData, v: Viewport): string {
  const [cx, cy] = toDisplay(data.x, data.y, v)
  const s = sizeToDisplay(data.size, v) / 2
  if (type === 'tick') {
    return `M ${cx - s} ${cy} L ${cx - s / 3} ${cy + s * 0.7} L ${cx + s} ${cy - s * 0.8}`
  }
  return `M ${cx - s} ${cy - s} L ${cx + s} ${cy + s} M ${cx + s} ${cy - s} L ${cx - s} ${cy + s}`
}

export function nextZ(annotations: Iterable<Annotation>): number {
  let max = 0
  for (const a of annotations) max = Math.max(max, a.z_index)
  return max + 1
}
