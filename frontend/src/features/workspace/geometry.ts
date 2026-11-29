/**
 * Normalized page coordinates (docs/01 §3.1).
 *
 * Stored geometry is relative to the UNROTATED page: x, y ∈ [0, 1] from the top-left corner,
 * sizes as fractions of the unrotated page width. The viewer shows the page rotated by
 * `/Rotate` (0, 90, 180, 270 clockwise) at any zoom. These functions convert between the two,
 * so zoom, device pixel ratio and rotation never move an annotation.
 */

export type Rotation = 0 | 90 | 180 | 270

export interface Viewport {
  /** Displayed (rotated) size in CSS pixels. */
  width: number
  height: number
  rotation: Rotation
}

export function normalizeRotation(value: number): Rotation {
  const r = (((Math.round(value / 90) * 90) % 360) + 360) % 360
  return r as Rotation
}

/** Displayed size of a page given its unrotated size in points. */
export function displaySize(widthPt: number, heightPt: number, rotation: Rotation, pxPerPt: number) {
  const swap = rotation === 90 || rotation === 270
  return {
    width: (swap ? heightPt : widthPt) * pxPerPt,
    height: (swap ? widthPt : heightPt) * pxPerPt,
  }
}

/** Width of the UNROTATED page in display pixels (the unit of stored sizes). */
export function unrotatedWidthPx(v: Viewport): number {
  return v.rotation === 90 || v.rotation === 270 ? v.height : v.width
}

const clamp = (n: number) => Math.min(1, Math.max(0, n))

/** Display pixel → normalized unrotated point. */
export function toNormalized(px: number, py: number, v: Viewport): [number, number] {
  const fx = px / v.width
  const fy = py / v.height
  switch (v.rotation) {
    case 90:
      return [clamp(fy), clamp(1 - fx)]
    case 180:
      return [clamp(1 - fx), clamp(1 - fy)]
    case 270:
      return [clamp(1 - fy), clamp(fx)]
    default:
      return [clamp(fx), clamp(fy)]
  }
}

/** Normalized unrotated point → display pixel. */
export function toDisplay(x: number, y: number, v: Viewport): [number, number] {
  switch (v.rotation) {
    case 90:
      return [(1 - y) * v.width, x * v.height]
    case 180:
      return [(1 - x) * v.width, (1 - y) * v.height]
    case 270:
      return [y * v.width, (1 - x) * v.height]
    default:
      return [x * v.width, y * v.height]
  }
}

export function sizeToNormalized(px: number, v: Viewport): number {
  return px / unrotatedWidthPx(v)
}

export function sizeToDisplay(fraction: number, v: Viewport): number {
  return fraction * unrotatedWidthPx(v)
}

/** Round to 5 decimals (~0.03 px on a 6000 px page) to keep payloads small. */
export const round5 = (n: number) => Math.round(n * 1e5) / 1e5
