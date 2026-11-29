import type { SubmissionPageInfo } from '../../api/submissions'
import { displaySize, normalizeRotation, type Viewport } from './geometry'

/** CSS pixels per PDF point at 100 % zoom. */
export const PX_PER_PT = 96 / 72

/** Displayed (rotated) size of a page at a zoom level. */
export function pageViewport(info: SubmissionPageInfo, zoom: number): Viewport {
  const rotation = normalizeRotation(info.rotation)
  const size = displaySize(Number(info.width_pt), Number(info.height_pt), rotation, PX_PER_PT * zoom)
  return { width: Math.round(size.width), height: Math.round(size.height), rotation }
}
