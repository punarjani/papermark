import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, CloudOff, LoaderCircle, TriangleAlert } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router'

import { workspaceApi, type Annotation, type SessionBundle } from '../../api/workspace'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Spinner } from '../../components/ui/misc'
import type { AIRegion } from '../../api/ai'
import { AISuggestionsPanel } from './AISuggestionsPanel'
import { SubmitPanel } from './SubmitPanel'
import type { ApiError } from '../../lib/api'
import { round5, sizeToNormalized, toDisplay, toNormalized } from './geometry'
import { MarksPanel } from './MarksPanel'
import type { LayerHandlers } from './fabric-layer'
import { pageViewport } from './page-viewport'
import { PageView } from './PageView'
import { fetchPdfBytes, openPdf, type OpenedPdf, type PDFDocumentProxy } from './pdf'
import { indexedDbQueueStore } from './queue-store'
import { newId, nextZ, stampFromDisplay, strokeFromDisplay, type Tool } from './shapes'
import type { SaveState } from './sync'
import { Toolbar } from './Toolbar'
import { MAX_ZOOM, MIN_ZOOM, TOOL_KEYS } from './tools'
import { useWorkspace, type WorkspaceDeps, type WorkspaceModel } from './useWorkspace'

/** Route: /teacher/scripts/:assignmentId — opens or resumes the evaluation. */
export function WorkspacePage() {
  const { assignmentId = '' } = useParams()
  const query = useQuery({
    queryKey: ['workspace', assignmentId],
    queryFn: () => workspaceApi.open(assignmentId),
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
    retry: false,
  })
  if (query.isPending) return <Spinner label="Opening answer script…" />
  if (query.isError) return <Alert tone="error">{(query.error as ApiError).message}</Alert>
  const b = query.data
  const reload = () => void query.refetch()
  // Remount on reload so the model starts again from the server snapshot.
  return (
    <Workspace
      key={query.dataUpdatedAt}
      bundle={b}
      onReload={reload}
      sidebarExtra={(model, ui) => (
        <>
          {b.ai_enabled && (
            <AISuggestionsPanel
              submissionId={b.session.submission_id}
              structure={b.structure}
              step={b.marks_step}
              canRequest={Boolean(b.ai_can_request)}
              readOnly={b.read_only}
              model={model}
              onHighlight={ui.highlight}
            />
          )}
          {!b.read_only && <SubmitPanel sessionId={b.session.id} model={model} onSubmitted={reload} />}
        </>
      )}
    />
  )
}

export interface WorkspaceProps extends WorkspaceDeps {
  bundle: SessionBundle
  onReload(): void
  /** Extra panel content below the marks (Phase 6 submit, Phase 8 AI suggestions). */
  sidebarExtra?: (model: WorkspaceModel, ui: { highlight(regions: AIRegion[]): void }) => ReactNode
  /** Replaces the marks panel (admin review shows result marks instead). */
  sidebar?: ReactNode
  backTo?: string
  title?: string
}

const SAVE_LABEL: Record<SaveState, string> = {
  saved: 'All changes saved',
  pending: 'Unsaved changes…',
  saving: 'Saving…',
  offline: 'Offline — changes kept on this device',
  conflict: 'Saved elsewhere',
  error: 'Could not save',
}

export function Workspace({ bundle, onReload, sidebarExtra, sidebar, backTo = '/teacher', title, ...deps }: WorkspaceProps) {
  const model = useWorkspace(bundle, deps)
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null)
  const [pdfError, setPdfError] = useState<string | null>(null)
  const [tool, setTool] = useState<Tool>('none')
  const [color, setColor] = useState('#d32f2f')
  const [zoom, setZoom] = useState(1)
  const [page, setPage] = useState(Math.min(bundle.session.last_page, Math.max(1, bundle.pages.length)))
  const [visible, setVisible] = useState<Set<number>>(() => new Set([page]))
  const [textDraft, setTextDraft] = useState<{ page: number; x: number; y: number } | null>(null)
  const [highlights, setHighlights] = useState<AIRegion[]>([])
  const scroller = useRef<HTMLDivElement>(null)
  const pageEls = useRef(new Map<number, HTMLDivElement>())
  const initialScrollDone = useRef(false)
  const readOnly = model.readOnly
  const pages = bundle.pages

  // Load the original PDF once (read-only; ADR 0005 §7).
  useEffect(() => {
    const ctl = new AbortController()
    let loaded: OpenedPdf | null = null
    fetchPdfBytes(bundle.file_url, ctl.signal)
      .then(openPdf)
      .then((d) => {
        loaded = d
        if (ctl.signal.aborted) void d.close()
        else setDoc(d.doc)
      })
      .catch((e: unknown) => {
        if (!ctl.signal.aborted) setPdfError(e instanceof Error ? e.message : 'Could not open the answer script.')
      })
    return () => {
      ctl.abort()
      void loaded?.close()
    }
  }, [bundle.file_url])

  // Track the page in view and which pages to render (virtualization).
  useEffect(() => {
    const root = scroller.current
    if (!root || typeof IntersectionObserver === 'undefined') return
    const ratios = new Map<number, number>()
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) ratios.set(Number((e.target as HTMLElement).dataset.pageWrap), e.intersectionRatio)
        const shown = [...ratios].filter(([, r]) => r > 0).map(([p]) => p)
        setVisible(new Set(shown))
        const best = [...ratios].sort((a, b) => b[1] - a[1])[0]
        if (best && best[1] > 0 && initialScrollDone.current) setPage(best[0])
      },
      { root, threshold: [0, 0.25, 0.5, 0.75, 1] },
    )
    for (const el of pageEls.current.values()) io.observe(el)
    return () => io.disconnect()
  }, [pages.length])

  const goTo = useCallback((n: number) => {
    setPage(n)
    pageEls.current.get(n)?.scrollIntoView?.({ block: 'start' })
  }, [])

  // Resume at the last viewed page.
  useEffect(() => {
    if (initialScrollDone.current) return
    const el = pageEls.current.get(page)
    el?.scrollIntoView?.({ block: 'start' })
    initialScrollDone.current = true
  }, [page])

  // Persist the resume position (debounced; does not change the version).
  useEffect(() => {
    if (readOnly || page === bundle.session.last_page) return
    const t = setTimeout(() => void workspaceApi.setLastPage(bundle.session.id, page).catch(() => undefined), 1500)
    return () => clearTimeout(t)
  }, [page, readOnly, bundle.session.id, bundle.session.last_page])

  // Reconnect, leave and hide handling.
  useEffect(() => {
    const online = () => model.retryNow()
    const hide = () => document.visibilityState === 'hidden' && void model.flush()
    const beforeUnload = (e: BeforeUnloadEvent) => {
      if (model.hasUnsaved()) {
        void model.flush()
        e.preventDefault()
      }
    }
    window.addEventListener('online', online)
    document.addEventListener('visibilitychange', hide)
    window.addEventListener('beforeunload', beforeUnload)
    return () => {
      window.removeEventListener('online', online)
      document.removeEventListener('visibilitychange', hide)
      window.removeEventListener('beforeunload', beforeUnload)
    }
  }, [model])

  // Keyboard shortcuts (ignored while typing).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) return
      const k = e.key.toLowerCase()
      if ((e.ctrlKey || e.metaKey) && k === 'z') {
        e.preventDefault()
        if (e.shiftKey) model.redo()
        else model.undo()
      } else if ((e.ctrlKey || e.metaKey) && k === 'y') {
        e.preventDefault()
        model.redo()
      } else if (!e.ctrlKey && !e.metaKey && !e.altKey && TOOL_KEYS[k] && (!readOnly || TOOL_KEYS[k] === 'none')) {
        setTool(TOOL_KEYS[k])
      } else if (k === 'pagedown') goTo(Math.min(pages.length, page + 1))
      else if (k === 'pageup') goTo(Math.max(1, page - 1))
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [model, readOnly, goTo, page, pages.length])

  const fitWidth = useCallback(() => {
    const w = (scroller.current?.clientWidth ?? 900) - 48
    const widest = Math.max(...pages.map((p) => pageViewport(p, 1).width), 1)
    const z = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, w / widest))
    setZoom(Math.round(z * 100) / 100)
  }, [pages])

  // Showing an AI region scrolls to its page (effect: the setter itself is render-safe).
  const ui = useMemo(() => ({ highlight: setHighlights }), [])
  useEffect(() => {
    if (highlights[0]) pageEls.current.get(highlights[0].page)?.scrollIntoView?.({ block: 'start' })
  }, [highlights])

  const zRef = useRef(nextZ(model.annotations.values()))

  // Handlers are read through a ref inside PageView, so a new object per render is cheap.
  const handlersFor = (pageNumber: number, info: (typeof pages)[number]): LayerHandlers => {
      const v = pageViewport(info, zoom)
      return {
        onStroke: (t, pts, widthPx) => {
          const data = strokeFromDisplay(pts, v, t, color, widthPx)
          if (!data) return
          const a: Annotation = { id: newId(), page_number: pageNumber, z_index: zRef.current++, type: t, data }
          model.perform({ kind: 'add', annotation: a })
        },
        onPlace: (t, x, y) => {
          if (t === 'text') return setTextDraft({ page: pageNumber, x, y })
          const a: Annotation = {
            id: newId(), page_number: pageNumber, z_index: zRef.current++, type: t, data: stampFromDisplay(x, y, v, color),
          }
          model.perform({ kind: 'add', annotation: a })
        },
        onErase: (id) => {
          const a = model.annotations.get(id)
          if (a) model.perform({ kind: 'delete', annotation: a })
        },
      }
  }

  function commitText(text: string) {
    const d = textDraft
    setTextDraft(null)
    const value = text.trim()
    if (!d || !value) return
    const info = pages.find((p) => p.page_number === d.page)
    if (!info) return
    const v = pageViewport(info, zoom)
    const [x, y] = toNormalized(d.x, d.y, v)
    const a: Annotation = {
      id: newId(),
      page_number: d.page,
      z_index: zRef.current++,
      type: 'text',
      data: { x: round5(x), y: round5(y), w: 0.3, text: value.slice(0, 2000), font_size: round5(sizeToNormalized(14 * zoom, v)), color },
    }
    model.perform({ kind: 'add', annotation: a })
  }

  const active = (n: number) => [...visible, page].some((p) => Math.abs(p - n) <= 1)

  return (
    <div className="-mx-4 -my-6 flex h-[calc(100vh-3.5rem)] flex-col bg-slate-100">
      <div className="flex items-center gap-3 border-b border-slate-200 bg-white px-3 py-2">
        <Link to={backTo} className="inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900">
          <ArrowLeft aria-hidden className="h-4 w-4" />
          Back
        </Link>
        <div className="min-w-0">
          <h1 className="truncate text-base font-semibold">{title ?? `Script ${bundle.register_number}`}</h1>
          <p className="truncate text-xs text-slate-500">{bundle.exam_title}</p>
        </div>
        {readOnly && <span className="rounded bg-slate-200 px-2 py-0.5 text-xs font-medium">Read-only</span>}
        <SaveIndicator state={model.saveState} detail={model.saveDetail} />
      </div>
      <Toolbar
        tool={tool}
        color={color}
        zoom={zoom}
        page={page}
        pageCount={pages.length}
        readOnly={readOnly}
        canUndo={model.canUndo}
        canRedo={model.canRedo}
        onTool={setTool}
        onColor={setColor}
        onZoom={setZoom}
        onFitWidth={fitWidth}
        onPage={goTo}
        onUndo={model.undo}
        onRedo={model.redo}
      />
      {bundle.session.status === 'reopened' && !readOnly && (
        <div className="border-b border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          Reopened by an administrator{bundle.session.reopen_reason ? `: ${bundle.session.reopen_reason}` : ''}. Make the changes and submit again.
        </div>
      )}
      {model.saveState === 'conflict' && (
        <ConflictBanner sessionId={bundle.session.id} onReload={onReload} />
      )}
      <div className="flex min-h-0 flex-1">
        <div ref={scroller} className="relative min-w-0 flex-1 overflow-auto p-6" data-testid="pages">
          {/* Overlays, not in the flow: pages must not move under the pen when loading ends. */}
          {pdfError && (
            <div className="sticky top-0 z-20">
              <Alert tone="error">{pdfError}</Alert>
            </div>
          )}
          {!doc && !pdfError && (
            <div className="pointer-events-none sticky top-0 z-20 flex justify-center">
              <div className="rounded bg-white/90 px-3 py-1 shadow">
                <Spinner label="Loading pages…" />
              </div>
            </div>
          )}
          <div className="space-y-6">
            {pages.map((info) => (
              <div
                key={info.page_number}
                data-page-wrap={info.page_number}
                ref={(el) => {
                  if (el) pageEls.current.set(info.page_number, el)
                  else pageEls.current.delete(info.page_number)
                }}
              >
                <PageView
                  doc={doc}
                  info={info}
                  zoom={zoom}
                  active={active(info.page_number)}
                  tool={tool}
                  color={color}
                  readOnly={readOnly || !model.restored}
                  annotations={model.byPage.get(info.page_number) ?? EMPTY}
                  handlers={handlersFor(info.page_number, info)}
                >
                  {highlights
                    .filter((h) => h.page === info.page_number)
                    .map((h, i) => (
                      <Highlight key={i} region={h} info={info} zoom={zoom} onClear={() => setHighlights([])} />
                    ))}
                  {textDraft?.page === info.page_number && (
                    <TextDraft x={textDraft.x} y={textDraft.y} onDone={commitText} />
                  )}
                </PageView>
              </div>
            ))}
          </div>
        </div>
        <aside className="flex w-96 shrink-0 flex-col overflow-y-auto border-l border-slate-200 bg-white">
          <div className="min-h-0 flex-1">
            {sidebar ?? <MarksPanel
              key={model.marksRevision}
              structure={bundle.structure}
              marks={model.marks}
              step={bundle.marks_step}
              readOnly={readOnly}
              saved={model.saved}
              onChange={model.setMark}
            />}
          </div>
          {sidebarExtra?.(model, ui)}
        </aside>
      </div>
    </div>
  )
}

const EMPTY: Annotation[] = []

/** Region an AI suggestion was read from (display only, not an annotation). */
function Highlight({ region, info, zoom, onClear }: { region: AIRegion; info: SessionBundle['pages'][number]; zoom: number; onClear(): void }) {
  const v = pageViewport(info, zoom)
  const [ax, ay] = toDisplay(region.bbox[0], region.bbox[1], v)
  const [bx, by] = toDisplay(region.bbox[2], region.bbox[3], v)
  return (
    <button
      type="button"
      aria-label="Hide AI region"
      onClick={onClear}
      data-testid="ai-highlight"
      className="absolute z-10 rounded border-2 border-dashed border-indigo-500 bg-indigo-400/10"
      style={{ left: Math.min(ax, bx), top: Math.min(ay, by), width: Math.abs(bx - ax), height: Math.abs(by - ay) }}
    />
  )
}

function TextDraft({ x, y, onDone }: { x: number; y: number; onDone(text: string): void }) {
  return (
    <textarea
      autoFocus
      aria-label="Comment text"
      maxLength={2000}
      className="absolute z-10 w-56 rounded border border-indigo-500 bg-white p-1 text-sm shadow"
      style={{ left: x, top: y }}
      onKeyDown={(e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
          e.preventDefault()
          onDone(e.currentTarget.value)
        } else if (e.key === 'Escape') onDone('')
      }}
      onBlur={(e) => onDone(e.currentTarget.value)}
    />
  )
}

function SaveIndicator({ state, detail }: { state: SaveState; detail?: string }) {
  const icon =
    state === 'saving' ? <LoaderCircle aria-hidden className="h-4 w-4 animate-spin" />
    : state === 'offline' ? <CloudOff aria-hidden className="h-4 w-4" />
    : state === 'conflict' || state === 'error' ? <TriangleAlert aria-hidden className="h-4 w-4" />
    : null
  const tone = state === 'error' || state === 'conflict' ? 'text-red-700' : state === 'offline' ? 'text-amber-700' : 'text-slate-600'
  return (
    <p role="status" aria-live="polite" className={`ml-auto flex items-center gap-1 text-sm ${tone}`} title={detail}>
      {icon}
      {SAVE_LABEL[state]}
    </p>
  )
}

function ConflictBanner({ sessionId, onReload }: { sessionId: string; onReload(): void }) {
  return (
    <div className="border-b border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
      This script was saved from another tab or device. Your latest changes have not been saved.
      <Button
        size="sm"
        variant="danger"
        className="ml-3"
        onClick={() => {
          void indexedDbQueueStore()
            .clear(sessionId)
            .catch(() => undefined)
            .finally(onReload)
        }}
      >
        Discard my unsaved changes and load the latest
      </Button>
    </div>
  )
}

