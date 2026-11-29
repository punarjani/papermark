import { describe, expect, it } from 'vitest'

import {
  displaySize,
  normalizeRotation,
  sizeToDisplay,
  sizeToNormalized,
  toDisplay,
  toNormalized,
  type Rotation,
  type Viewport,
} from './geometry'
import { stampFromDisplay, stampPath, strokeFromDisplay, strokePath } from './shapes'

const A4 = { w: 595.28, h: 841.89 }
const ROTATIONS: Rotation[] = [0, 90, 180, 270]
const ZOOMS = [0.5, 1, 1.333, 2.25, 4]

function viewport(rotation: Rotation, zoom: number): Viewport {
  return { ...displaySize(A4.w, A4.h, rotation, zoom), rotation }
}

describe('coordinate model', () => {
  it.each(ROTATIONS.flatMap((r) => ZOOMS.map((z) => [r, z] as const)))(
    'round-trips points at rotation %i and zoom %f',
    (rotation, zoom) => {
      const v = viewport(rotation, zoom)
      for (const [x, y] of [[0, 0], [1, 1], [0.25, 0.75], [0.1021, 0.331], [0.999, 0.001]] as const) {
        const [px, py] = toDisplay(x, y, v)
        const [nx, ny] = toNormalized(px, py, v)
        expect(nx).toBeCloseTo(x, 10)
        expect(ny).toBeCloseTo(y, 10)
      }
    },
  )

  it('places the same stored point consistently at every zoom', () => {
    const point = [0.3, 0.6] as const
    const at1 = toDisplay(...point, viewport(0, 1))
    const at2 = toDisplay(...point, viewport(0, 2))
    expect(at2[0]).toBeCloseTo(at1[0] * 2)
    expect(at2[1]).toBeCloseTo(at1[1] * 2)
  })

  it('maps the unrotated top-left corner to the rotated corner', () => {
    expect(toDisplay(0, 0, viewport(90, 1))).toEqual([viewport(90, 1).width, 0])
    expect(toDisplay(0, 0, viewport(180, 1))).toEqual([viewport(180, 1).width, viewport(180, 1).height])
    expect(toDisplay(0, 0, viewport(270, 1))).toEqual([0, viewport(270, 1).height])
  })

  it('measures sizes against the unrotated page width', () => {
    for (const r of ROTATIONS) {
      const v = viewport(r, 1.5)
      expect(sizeToDisplay(0.01, v)).toBeCloseTo(A4.w * 1.5 * 0.01)
      expect(sizeToNormalized(sizeToDisplay(0.0025, v), v)).toBeCloseTo(0.0025, 12)
    }
  })

  it('clamps points dragged outside the page', () => {
    expect(toNormalized(-50, 99999, viewport(0, 1))).toEqual([0, 1])
  })

  it('normalizes rotation values', () => {
    expect([0, 90, 180, 270, 360, -90, 450].map(normalizeRotation)).toEqual([0, 90, 180, 270, 0, 270, 90])
  })
})

describe('shapes', () => {
  it('round-trips a stroke through display space at any zoom and rotation', () => {
    for (const r of ROTATIONS) {
      const draw = viewport(r, 1.333)
      const show = viewport(r, 3)
      const stroke = strokeFromDisplay([[10, 20], [40, 60], [80, 90]], draw, 'pen', '#d32f2f', 2)!
      expect(stroke.points.length).toBe(3)
      // Rendered at another zoom, the path scales exactly.
      const path = strokePath(stroke, show)
      const first = path.split(' ').slice(1, 3).map(Number)
      expect(first[0]! / 3).toBeCloseTo(toDisplay(...stroke.points[0]!, viewport(r, 1))[0], 1)
      expect(stroke.width).toBeCloseTo(2 / (r === 90 || r === 270 ? draw.height : draw.width), 4)
    }
  })

  it('drops sub-pixel jitter and caps point counts', () => {
    const v = viewport(0, 1)
    const jitter = Array.from({ length: 100 }, (_, i) => [10 + (i % 2) * 0.1, 10] as [number, number])
    expect(strokeFromDisplay(jitter, v, 'pen', '#000000', 1)!.points).toHaveLength(1)
    const long = Array.from({ length: 12000 }, (_, i) => [i % 500, Math.floor(i / 500) * 5] as [number, number])
    expect(strokeFromDisplay(long, v, 'pen', '#000000', 1)!.points.length).toBeLessThanOrEqual(5000)
  })

  it('stamps at the click point', () => {
    const v = viewport(90, 2)
    const stamp = stampFromDisplay(100, 300, v, '#2e7d32')
    const [x, y] = toDisplay(stamp.x, stamp.y, v)
    expect(x).toBeCloseTo(100, 0)
    expect(y).toBeCloseTo(300, 0)
    expect(stampPath('tick', stamp, v)).toMatch(/^M [\d.]+ [\d.]+ L/)
    expect(stampPath('cross', stamp, v).match(/M/g)).toHaveLength(2)
  })
})
