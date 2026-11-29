import type { Tool } from './shapes'

export const ZOOM_LEVELS = [0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3]
export const MIN_ZOOM = 0.5
export const MAX_ZOOM = 3
export const COLORS = ['#d32f2f', '#1d4ed8', '#15803d', '#111827']

export const TOOLS: Array<{ tool: Tool; label: string; key: string }> = [
  { tool: 'none', label: 'Scroll', key: 'V' },
  { tool: 'pen', label: 'Pen', key: 'P' },
  { tool: 'pencil', label: 'Pencil', key: 'N' },
  { tool: 'highlighter', label: 'Highlighter', key: 'H' },
  { tool: 'tick', label: 'Tick', key: 'T' },
  { tool: 'cross', label: 'Cross', key: 'X' },
  { tool: 'text', label: 'Text comment', key: 'C' },
  { tool: 'eraser', label: 'Eraser', key: 'E' },
]

/** Single-key tool shortcuts (lower case). */
export const TOOL_KEYS: Record<string, Tool> = Object.fromEntries(TOOLS.map((t) => [t.key.toLowerCase(), t.tool]))
