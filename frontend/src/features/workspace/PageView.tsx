import { useEffect, useRef, useState } from 'react'

import type { SubmissionPageInfo } from '../../api/submissions'
import type { Annotation } from '../../api/workspace'
import { pageViewport } from './page-viewport'
import type { LayerHandlers } from './fabric-layer'
import { renderPage, type PDFDocumentProxy } from './pdf'
import type { Tool } from './shapes'

export interface PageViewProps {
  doc: PDFDocumentProxy | null
  info: SubmissionPageInfo
  zoom: number
  /** Render the PDF and drawing layer (page is on or near the screen). */
  active: boolean
  tool: Tool
  color: string
  readOnly: boolean
  annotations: Annotation[]
  handlers: LayerHandlers
  children?: React.ReactNode
}

/**
 * One page: PDF.js canvas underneath, Fabric layer on top. Pages off screen keep only a sized
 * placeholder (virtualization), so long scripts stay light.
 */
export function PageView({ doc, info, zoom, active, tool, color, readOnly, annotations, handlers, children }: PageViewProps) {
  const v = pageViewport(info, zoom)
  const pdfCanvas = useRef<HTMLCanvasElement>(null)
  const drawCanvas = useRef<HTMLCanvasElement>(null)
  const layer = useRef<import('./fabric-layer').FabricLayer | null>(null)
  const handlersRef = useRef(handlers)
  const [layerReady, setLayerReady] = useState(0)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    handlersRef.current = handlers
  })

  // PDF page render.
  useEffect(() => {
    if (!active || !doc || !pdfCanvas.current) return
    let cancelled = false
    let task: { cancel(): void; promise: Promise<void> } | null = null
    void (async () => {
      try {
        const page = await doc.getPage(info.page_number)
        if (cancelled || !pdfCanvas.current) return
        task = renderPage(page, pdfCanvas.current, v.width, v.rotation)
        await task.promise
      } catch (e) {
        if (!cancelled && !(e instanceof Error && e.name === 'RenderingCancelledException')) {
          setError('This page could not be displayed.')
        }
      }
    })()
    return () => {
      cancelled = true
      task?.cancel()
    }
  }, [active, doc, info.page_number, v.width, v.rotation])

  // Drawing layer lifecycle (created only for active pages).
  useEffect(() => {
    if (!active || !drawCanvas.current) return
    let disposed = false
    void import('./fabric-layer').then(({ FabricLayer }) => {
      if (disposed || !drawCanvas.current) return
      layer.current = new FabricLayer(drawCanvas.current, {
        onStroke: (...a) => handlersRef.current.onStroke(...a),
        onPlace: (...a) => handlersRef.current.onPlace(...a),
        onErase: (...a) => handlersRef.current.onErase(...a),
      })
      setLayerReady((n) => n + 1)
    })
    return () => {
      disposed = true
      layer.current?.dispose()
      layer.current = null
    }
  }, [active])

  useEffect(() => {
    layer.current?.setViewport(v)
  }, [layerReady, v.width, v.height, v.rotation]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    layer.current?.setTool({ tool, color, readOnly })
  }, [layerReady, tool, color, readOnly, v.width])

  useEffect(() => {
    layer.current?.render(annotations)
  }, [layerReady, annotations, v.width, v.height, v.rotation, tool])

  return (
    <div
      className="relative mx-auto bg-white shadow ring-1 ring-slate-300"
      style={{ width: v.width, height: v.height }}
      data-page={info.page_number}
      aria-label={`Page ${info.page_number}`}
      role="region"
    >
      {active ? (
        <>
          <canvas ref={pdfCanvas} className="absolute inset-0" aria-hidden />
          <div className="absolute inset-0">
            <canvas ref={drawCanvas} width={v.width} height={v.height} data-testid={`draw-${info.page_number}`} />
          </div>
        </>
      ) : (
        <div className="flex h-full items-center justify-center text-sm text-slate-400">Page {info.page_number}</div>
      )}
      {error && <p className="absolute inset-x-0 top-2 text-center text-sm text-red-600">{error}</p>}
      {children}
    </div>
  )
}
