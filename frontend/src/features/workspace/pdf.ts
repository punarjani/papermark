/**
 * PDF.js loading (ADR 0005 §7). The original is fetched once through the short-lived signed URL
 * into memory and PDF.js reads the bytes, so no range request can fail after the URL expires.
 * The file is never modified or written back: annotations are stored separately.
 *
 * PDF.js is imported on demand so it is not part of the main bundle.
 */
import type { PDFDocumentProxy, PDFPageProxy, RenderTask } from 'pdfjs-dist'

export type { PDFDocumentProxy, PDFPageProxy }

export const MAX_PDF_BYTES = 50 * 1024 * 1024

let workerConfigured = false

async function pdfjs() {
  const lib = await import('pdfjs-dist')
  if (!workerConfigured) {
    const worker = await import('pdfjs-dist/build/pdf.worker.min.mjs?url')
    lib.GlobalWorkerOptions.workerSrc = worker.default
    workerConfigured = true
  }
  return lib
}

/** Download the original (no credentials: the signed URL is the capability). */
export async function fetchPdfBytes(url: string, signal?: AbortSignal): Promise<Uint8Array> {
  const res = await fetch(url, { signal, credentials: 'omit', cache: 'no-store' })
  if (!res.ok) throw new Error(`Could not download the answer script (HTTP ${res.status}).`)
  const buf = await res.arrayBuffer()
  if (buf.byteLength > MAX_PDF_BYTES) throw new Error('The answer script is larger than expected.')
  return new Uint8Array(buf)
}

export interface OpenedPdf {
  doc: PDFDocumentProxy
  close(): Promise<void>
}

export async function openPdf(bytes: Uint8Array): Promise<OpenedPdf> {
  const lib = await pdfjs()
  // XFA forms are not rendered: answer scripts are untrusted input shown as static pages.
  const task = lib.getDocument({ data: bytes, enableXfa: false })
  return { doc: await task.promise, close: () => task.destroy() }
}

/**
 * Render a page into a canvas at `cssWidth` x `cssHeight` with the given rotation, sharp on
 * high-DPI screens. Returns the render task so a superseded render can be cancelled.
 */
export function renderPage(
  page: PDFPageProxy,
  canvas: HTMLCanvasElement,
  cssWidth: number,
  rotation: number,
): RenderTask {
  const base = page.getViewport({ scale: 1, rotation })
  const scale = cssWidth / base.width
  const dpr = Math.min(window.devicePixelRatio || 1, 3)
  const viewport = page.getViewport({ scale: scale * dpr, rotation })
  canvas.width = Math.floor(viewport.width)
  canvas.height = Math.floor(viewport.height)
  canvas.style.width = `${cssWidth}px`
  canvas.style.height = `${(cssWidth * base.height) / base.width}px`
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('Canvas is not available')
  return page.render({ canvas, canvasContext: ctx, viewport })
}
