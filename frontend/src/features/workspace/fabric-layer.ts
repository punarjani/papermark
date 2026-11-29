/**
 * Fabric.js drawing layer over one PDF page (docs/01 §3.1).
 *
 * Fabric captures input (freehand brush, clicks) and draws the annotations; it is NOT the
 * source of truth. Every finished gesture is converted to normalized page coordinates and
 * reported to the workspace, which records an undoable command, queues it for sync and
 * re-renders this layer from the model. So zoom, rotation and reloads always redraw the same
 * stored geometry.
 */
import { Canvas, Path, PencilBrush, Textbox, type FabricObject } from 'fabric'

import type { Annotation } from '../../api/workspace'
import { sizeToDisplay, toDisplay, unrotatedWidthPx, type Viewport } from './geometry'
import { stampPath, strokePath, TOOL_DEFAULTS, type Tool } from './shapes'

export interface LayerHandlers {
  /** Freehand stroke finished, points in display pixels. */
  onStroke(tool: 'pen' | 'pencil' | 'highlighter', points: Array<[number, number]>, widthPx: number): void
  /** Click with the tick, cross or text tool, in display pixels. */
  onPlace(tool: 'tick' | 'cross' | 'text', x: number, y: number): void
  /** Object eraser hit an annotation. */
  onErase(id: string): void
}

export interface LayerTool {
  tool: Tool
  color: string
  readOnly: boolean
}

function rgba(hex: string, opacity: number): string {
  const n = Number.parseInt(hex.slice(1), 16)
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${opacity})`
}

/** End point of every path command (M/L/Q/C), i.e. the sampled stroke in scene pixels. */
export function pathPoints(path: unknown): Array<[number, number]> {
  if (!Array.isArray(path)) return []
  const out: Array<[number, number]> = []
  for (const cmd of path) {
    if (!Array.isArray(cmd) || cmd.length < 3) continue
    const x = cmd[cmd.length - 2]
    const y = cmd[cmd.length - 1]
    if (typeof x === 'number' && typeof y === 'number') out.push([x, y])
  }
  return out
}

export class FabricLayer {
  private readonly canvas: Canvas
  private readonly ids = new WeakMap<FabricObject, string>()
  private viewport: Viewport = { width: 1, height: 1, rotation: 0 }
  private tool: LayerTool = { tool: 'none', color: '#d32f2f', readOnly: true }

  private readonly handlers: LayerHandlers
  private readonly refreshOffset: () => void

  constructor(element: HTMLCanvasElement, handlers: LayerHandlers) {
    this.handlers = handlers
    this.canvas = new Canvas(element, {
      selection: false,
      skipTargetFind: false,
      enableRetinaScaling: true,
      renderOnAddRemove: false,
    })
    // Fabric caches the canvas position; pages move when the list scrolls or reflows, so
    // refresh it before Fabric reads the pointer (capture phase runs first).
    this.refreshOffset = () => this.canvas.calcOffset()
    this.canvas.wrapperEl.addEventListener('pointerdown', this.refreshOffset, true)
    this.canvas.wrapperEl.addEventListener('mousedown', this.refreshOffset, true)
    this.canvas.wrapperEl.addEventListener('touchstart', this.refreshOffset, { capture: true, passive: true })
    this.canvas.on('path:created', ({ path }) => {
      const t = this.tool.tool
      const points = pathPoints((path as Path).path)
      this.canvas.remove(path)
      if (t === 'pen' || t === 'pencil' || t === 'highlighter') {
        const brush = this.canvas.freeDrawingBrush
        this.handlers.onStroke(t, points, brush?.width ?? 1)
      }
    })
    this.canvas.on('mouse:down', (opt) => {
      const t = this.tool.tool
      if (this.tool.readOnly) return
      if (t === 'eraser') {
        const id = opt.target ? this.ids.get(opt.target) : undefined
        if (id) this.handlers.onErase(id)
        return
      }
      if (t === 'tick' || t === 'cross' || t === 'text') {
        const p = this.canvas.getScenePoint(opt.e)
        this.handlers.onPlace(t, p.x, p.y)
      }
    })
  }

  setViewport(v: Viewport): void {
    this.viewport = v
    this.canvas.setDimensions({ width: v.width, height: v.height })
    this.applyTool()
  }

  setTool(tool: LayerTool): void {
    this.tool = tool
    this.applyTool()
  }

  private applyTool(): void {
    const t = this.tool.tool
    const drawing = !this.tool.readOnly && (t === 'pen' || t === 'pencil' || t === 'highlighter')
    this.canvas.isDrawingMode = drawing
    if (drawing) {
      const d = TOOL_DEFAULTS[t]
      const brush = new PencilBrush(this.canvas)
      brush.width = Math.max(1, d.width * unrotatedWidthPx(this.viewport))
      brush.color = rgba(this.tool.color, d.opacity)
      brush.decimate = 0.6
      this.canvas.freeDrawingBrush = brush
    }
    this.canvas.defaultCursor = t === 'eraser' ? 'not-allowed' : t === 'none' ? 'default' : 'crosshair'
    this.canvas.hoverCursor = t === 'eraser' ? 'pointer' : this.canvas.defaultCursor
  }

  /** Redraw from the model (normalized → display pixels). */
  render(annotations: Annotation[]): void {
    const v = this.viewport
    this.canvas.clear()
    const sorted = [...annotations].sort((a, b) => a.z_index - b.z_index)
    for (const a of sorted) {
      const obj = this.toObject(a, v)
      if (!obj) continue
      obj.set({ selectable: false, evented: this.tool.tool === 'eraser', hasControls: false, objectCaching: false })
      this.ids.set(obj, a.id)
      this.canvas.add(obj)
    }
    this.canvas.requestRenderAll()
  }

  private toObject(a: Annotation, v: Viewport): FabricObject | null {
    switch (a.type) {
      case 'pen':
      case 'pencil':
      case 'highlighter':
        return new Path(strokePath(a.data, v), {
          fill: '',
          stroke: rgba(a.data.color, a.data.opacity),
          strokeWidth: Math.max(1, sizeToDisplay(a.data.width, v)),
          strokeLineCap: 'round',
          strokeLineJoin: 'round',
          perPixelTargetFind: true,
        })
      case 'tick':
      case 'cross':
        return new Path(stampPath(a.type, a.data, v), {
          fill: '',
          stroke: a.data.color,
          strokeWidth: Math.max(2, sizeToDisplay(a.data.size, v) / 8),
          strokeLineCap: 'round',
          strokeLineJoin: 'round',
        })
      case 'text': {
        const [x, y] = toDisplay(a.data.x, a.data.y, v)
        return new Textbox(a.data.text, {
          left: x,
          top: y,
          width: Math.max(20, sizeToDisplay(a.data.w, v)),
          fontSize: Math.max(8, sizeToDisplay(a.data.font_size, v)),
          fill: a.data.color,
          fontFamily: 'ui-sans-serif, system-ui, sans-serif',
          editable: false,
          backgroundColor: 'rgba(255,255,255,0.75)',
        })
      }
      default:
        return null
    }
  }

  dispose(): void {
    const w = this.canvas.wrapperEl
    w.removeEventListener('pointerdown', this.refreshOffset, true)
    w.removeEventListener('mousedown', this.refreshOffset, true)
    w.removeEventListener('touchstart', this.refreshOffset, true)
    void this.canvas.dispose()
  }
}
