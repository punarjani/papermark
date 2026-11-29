import {
  Check,
  ChevronLeft,
  ChevronRight,
  Eraser,
  Highlighter,
  MousePointer2,
  Pen,
  Pencil,
  Redo2,
  Type,
  Undo2,
  X,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import type { ReactNode } from 'react'

import type { Tool } from './shapes'
import { COLORS, MAX_ZOOM, MIN_ZOOM, TOOLS, ZOOM_LEVELS } from './tools'


const ICONS: Record<Tool, ReactNode> = {
  none: <MousePointer2 className="h-4 w-4" aria-hidden />,
  pen: <Pen className="h-4 w-4" aria-hidden />,
  pencil: <Pencil className="h-4 w-4" aria-hidden />,
  highlighter: <Highlighter className="h-4 w-4" aria-hidden />,
  tick: <Check className="h-4 w-4" aria-hidden />,
  cross: <X className="h-4 w-4" aria-hidden />,
  text: <Type className="h-4 w-4" aria-hidden />,
  eraser: <Eraser className="h-4 w-4" aria-hidden />,
}


function IconButton(props: { label: string; pressed?: boolean; disabled?: boolean; onClick(): void; children: ReactNode }) {
  return (
    <button
      type="button"
      title={props.label}
      aria-label={props.label}
      aria-pressed={props.pressed}
      disabled={props.disabled}
      onClick={props.onClick}
      className={`rounded p-1.5 disabled:opacity-40 ${props.pressed ? 'bg-indigo-600 text-white' : 'text-slate-700 hover:bg-slate-100'}`}
    >
      {props.children}
    </button>
  )
}

export interface ToolbarProps {
  tool: Tool
  color: string
  zoom: number
  page: number
  pageCount: number
  readOnly: boolean
  canUndo: boolean
  canRedo: boolean
  onTool(t: Tool): void
  onColor(c: string): void
  onZoom(z: number): void
  onFitWidth(): void
  onPage(p: number): void
  onUndo(): void
  onRedo(): void
}

export function Toolbar(p: ToolbarProps) {
  return (
    <div role="toolbar" aria-label="Annotation tools" className="flex flex-wrap items-center gap-1 border-b border-slate-200 bg-white px-2 py-1">
      {TOOLS.map((t) => (
        <IconButton
          key={t.tool}
          label={`${t.label} (${t.key})`}
          pressed={p.tool === t.tool}
          disabled={p.readOnly && t.tool !== 'none'}
          onClick={() => p.onTool(t.tool)}
        >
          {ICONS[t.tool]}
        </IconButton>
      ))}
      <span className="mx-1 h-5 w-px bg-slate-200" />
      {COLORS.map((c) => (
        <button
          key={c}
          type="button"
          aria-label={`Colour ${c}`}
          aria-pressed={p.color === c}
          disabled={p.readOnly}
          onClick={() => p.onColor(c)}
          className={`h-5 w-5 rounded-full ring-offset-1 ${p.color === c ? 'ring-2 ring-indigo-600' : ''}`}
          style={{ backgroundColor: c }}
        />
      ))}
      <span className="mx-1 h-5 w-px bg-slate-200" />
      <IconButton label="Undo (Ctrl+Z)" disabled={!p.canUndo} onClick={p.onUndo}>
        <Undo2 className="h-4 w-4" aria-hidden />
      </IconButton>
      <IconButton label="Redo (Ctrl+Shift+Z)" disabled={!p.canRedo} onClick={p.onRedo}>
        <Redo2 className="h-4 w-4" aria-hidden />
      </IconButton>
      <span className="mx-1 h-5 w-px bg-slate-200" />
      <IconButton label="Zoom out" disabled={p.zoom <= MIN_ZOOM} onClick={() => p.onZoom([...ZOOM_LEVELS].reverse().find((z) => z < p.zoom - 0.001) ?? MIN_ZOOM)}>
        <ZoomOut className="h-4 w-4" aria-hidden />
      </IconButton>
      <span className="w-12 text-center text-sm tabular-nums" aria-live="polite">
        {Math.round(p.zoom * 100)}%
      </span>
      <IconButton
        label="Zoom in"
        disabled={p.zoom >= MAX_ZOOM}
        onClick={() => p.onZoom(ZOOM_LEVELS.find((z) => z > p.zoom + 0.001) ?? p.zoom)}
      >
        <ZoomIn className="h-4 w-4" aria-hidden />
      </IconButton>
      <button type="button" onClick={p.onFitWidth} className="rounded px-2 py-1 text-sm text-slate-700 hover:bg-slate-100">
        Fit width
      </button>
      <span className="mx-1 h-5 w-px bg-slate-200" />
      <IconButton label="Previous page" disabled={p.page <= 1} onClick={() => p.onPage(p.page - 1)}>
        <ChevronLeft className="h-4 w-4" aria-hidden />
      </IconButton>
      <label className="flex items-center gap-1 text-sm">
        <span className="sr-only">Page</span>
        <input
          type="number"
          min={1}
          max={p.pageCount}
          value={p.page}
          onChange={(e) => {
            const n = Number(e.target.value)
            if (n >= 1 && n <= p.pageCount) p.onPage(n)
          }}
          className="w-14 rounded border border-slate-300 px-1 py-0.5 text-right tabular-nums"
        />
        <span className="text-slate-500">/ {p.pageCount}</span>
      </label>
      <IconButton label="Next page" disabled={p.page >= p.pageCount} onClick={() => p.onPage(p.page + 1)}>
        <ChevronRight className="h-4 w-4" aria-hidden />
      </IconButton>
    </div>
  )
}
