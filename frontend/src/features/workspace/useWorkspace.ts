import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { workspaceApi, type Annotation, type MarkIn, type MarksOut, type SessionBundle } from '../../api/workspace'
import { CommandHistory, type Command, type Effect } from './history'
import { indexedDbQueueStore, memoryQueueStore, type QueueStore } from './queue-store'
import { SyncEngine, type SaveState, type SyncOptions, type SyncTransport } from './sync'

export interface WorkspaceDeps {
  transport?: SyncTransport
  store?: QueueStore
  syncOptions?: Pick<SyncOptions, 'idleMs' | 'maxWaitMs' | 'retryBaseMs' | 'retryMaxMs'>
}

function defaultStore(): QueueStore {
  return typeof indexedDB === 'undefined' ? memoryQueueStore() : indexedDbQueueStore()
}

/**
 * Workspace state: annotations (model of record in the browser), undo/redo, marks, and the
 * sync engine that saves them. The server snapshot is loaded first, then any changes still
 * queued in IndexedDB from an interrupted visit are re-applied on top and re-sent.
 */
export function useWorkspace(bundle: SessionBundle, deps: WorkspaceDeps = {}) {
  const readOnly = bundle.read_only
  const [annotations, setAnnotations] = useState(() => new Map(bundle.annotations.map((a) => [a.id, a])))
  const [marks, setMarks] = useState(() => new Map(bundle.marks.marks.map((m) => [m.exam_question_id, m as MarkIn])))
  const [saved, setSaved] = useState<MarksOut['totals']>(bundle.marks.totals)
  const [saveState, setSaveState] = useState<SaveState>('saved')
  const [saveDetail, setSaveDetail] = useState<string | undefined>()
  const [restored, setRestored] = useState(readOnly)
  const [marksRevision, setMarksRevision] = useState(0)
  const [undoable, setUndoable] = useState({ canUndo: false, canRedo: false })
  const history = useRef(new CommandHistory())
  const syncRef = useRef<SyncEngine | null>(null)
  const sessionVersion = bundle.session.version

  useEffect(() => {
    const transport: SyncTransport = deps.transport ?? workspaceApi
    const store = deps.store ?? defaultStore()
    const sync = new SyncEngine(bundle.session.id, bundle.session.version, transport, store, {
      onState: (s, d) => {
        setSaveState(s)
        setSaveDetail(d)
      },
      onMarks: (m) => setSaved(m.totals),
      ...deps.syncOptions,
    })
    syncRef.current = sync
    let cancelled = false
    if (!readOnly) {
      void sync
        .restore()
        .then((q) => {
          if (cancelled || !q) return
          const pending = [q.inFlight, { upserts: Object.values(q.upserts), deletes: q.deletes, marks: Object.values(q.marks) }]
          setAnnotations((prev) => {
            const next = new Map(prev)
            for (const p of pending) {
              if (!p) continue
              for (const a of p.upserts) next.set(a.id, a)
              for (const id of p.deletes) next.delete(id)
            }
            return next
          })
          setMarks((prev) => {
            const next = new Map(prev)
            for (const p of pending) for (const m of p?.marks ?? []) next.set(m.exam_question_id, m)
            return next
          })
          setMarksRevision((r) => r + 1)
        })
        .catch(() => undefined)
        .finally(() => !cancelled && setRestored(true))
    }
    return () => {
      cancelled = true
      void sync.flush().finally(() => sync.stop())
    }
  }, [bundle.session.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const applyEffect = useCallback((effect: Effect | null) => {
    if (!effect) return
    const sync = syncRef.current
    if ('upsert' in effect) {
      const a = effect.upsert
      setAnnotations((prev) => new Map(prev).set(a.id, a))
      sync?.upsert(a)
    } else {
      const id = effect.remove.id
      setAnnotations((prev) => {
        const next = new Map(prev)
        next.delete(id)
        return next
      })
      sync?.remove(id)
    }
    setUndoable({ canUndo: history.current.canUndo, canRedo: history.current.canRedo })
  }, [])

  const perform = useCallback(
    (cmd: Command) => {
      if (readOnly) return
      applyEffect(history.current.push(cmd))
    },
    [applyEffect, readOnly],
  )

  const undo = useCallback(() => !readOnly && applyEffect(history.current.undo()), [applyEffect, readOnly])
  const redo = useCallback(() => !readOnly && applyEffect(history.current.redo()), [applyEffect, readOnly])

  const setMark = useCallback(
    (mark: MarkIn) => {
      if (readOnly) return
      setMarks((prev) => new Map(prev).set(mark.exam_question_id, mark))
      syncRef.current?.setMark(mark)
    },
    [readOnly],
  )

  /** Server-confirmed marks from another request of this tab (accepted/modified AI suggestion). */
  const adoptServerMarks = useCallback((out: MarksOut): boolean => {
    if (!syncRef.current?.adoptVersion(out.version)) return false
    setMarks(new Map(out.marks.map((m) => [m.exam_question_id, m as MarkIn])))
    setSaved(out.totals)
    setMarksRevision((r) => r + 1)
    return true
  }, [])

  /** Replace several marks at once from outside the panel (e.g. an accepted AI suggestion). */
  const setMarksExternal = useCallback(
    (list: MarkIn[]) => {
      for (const m of list) setMark(m)
      setMarksRevision((r) => r + 1)
    },
    [setMark],
  )

  const byPage = useMemo(() => {
    const out = new Map<number, Annotation[]>()
    for (const a of annotations.values()) {
      const list = out.get(a.page_number) ?? []
      list.push(a)
      out.set(a.page_number, list)
    }
    return out
  }, [annotations])

  return {
    readOnly,
    annotations,
    byPage,
    marks,
    marksRevision,
    saved,
    saveState,
    saveDetail,
    restored,
    perform,
    undo,
    redo,
    canUndo: !readOnly && undoable.canUndo,
    canRedo: !readOnly && undoable.canRedo,
    setMark,
    setMarksExternal,
    adoptServerMarks,
    flush: () => syncRef.current?.flush() ?? Promise.resolve(),
    retryNow: () => syncRef.current?.retryNow(),
    hasUnsaved: () => syncRef.current?.hasUnsaved() ?? false,
    version: () => syncRef.current?.currentVersion ?? sessionVersion,
  }
}

export type WorkspaceModel = ReturnType<typeof useWorkspace>
