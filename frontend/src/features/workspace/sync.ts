import type { Annotation, AnnotationBatch, MarkIn, MarksOut } from '../../api/workspace'
import { ApiError, isTransientError } from '../../lib/api'
import type { PendingBatch, QueueStore, StoredQueue } from './queue-store'

/**
 * Batched, versioned autosave (docs/01 §3.1, ADR 0005 §4).
 *
 * - Edits are queued in memory and mirrored to IndexedDB immediately.
 * - A debounced flush (idle 2 s, at most 10 s after the first unsaved edit) sends ONE batch:
 *   annotations first, then marks, each with `If-Match: <version>`.
 * - A batch keeps its `batch_id` and base version until confirmed. After a network failure it
 *   is retried unchanged (with back-off); the server answers an already-applied retry with the
 *   current version, so nothing is applied twice.
 * - Edits made while a batch is in flight wait for the next batch.
 * - 409 VERSION_CONFLICT (another tab/device saved first) stops syncing; the UI offers reload.
 */
export type SaveState = 'saved' | 'pending' | 'saving' | 'offline' | 'conflict' | 'error'

export interface SyncTransport {
  putAnnotations(sessionId: string, version: number, batch: AnnotationBatch): Promise<{ version: number }>
  putMarks(sessionId: string, version: number, body: { batch_id: string; marks: MarkIn[] }): Promise<MarksOut>
}

export interface SyncOptions {
  idleMs?: number
  maxWaitMs?: number
  retryBaseMs?: number
  retryMaxMs?: number
  onState?: (state: SaveState, detail?: string) => void
  onMarks?: (marks: MarksOut) => void
  onVersion?: (version: number) => void
  newBatchId?: () => string
}

export class SyncEngine {
  private version: number
  private upserts = new Map<string, Annotation>()
  private deletes = new Set<string>()
  private marks = new Map<string, MarkIn>()
  private inFlight: PendingBatch | null = null
  private idleTimer: ReturnType<typeof setTimeout> | null = null
  private maxTimer: ReturnType<typeof setTimeout> | null = null
  private retryTimer: ReturnType<typeof setTimeout> | null = null
  private retries = 0
  private flushing: Promise<void> | null = null
  private stopped = false
  private _state: SaveState = 'saved'
  private readonly opts: Required<Omit<SyncOptions, 'onState' | 'onMarks' | 'onVersion'>> &
    Pick<SyncOptions, 'onState' | 'onMarks' | 'onVersion'>

  private readonly sessionId: string
  private readonly transport: SyncTransport
  private readonly store: QueueStore

  constructor(sessionId: string, version: number, transport: SyncTransport, store: QueueStore, options: SyncOptions = {}) {
    this.sessionId = sessionId
    this.transport = transport
    this.store = store
    this.version = version
    this.opts = {
      idleMs: 2000,
      maxWaitMs: 10000,
      retryBaseMs: 2000,
      retryMaxMs: 60000,
      newBatchId: () => crypto.randomUUID(),
      ...options,
    }
  }

  get state(): SaveState {
    return this._state
  }

  get currentVersion(): number {
    return this.version
  }

  /**
   * Take over a version produced by another request of this tab (e.g. accepting an AI
   * suggestion). Only when nothing is queued or in flight, so no edit is based on a stale
   * version; returns false otherwise.
   */
  adoptVersion(version: number): boolean {
    if (this.hasUnsaved() || this.flushing) return false
    this.version = version
    this.opts.onVersion?.(version)
    return true
  }

  hasUnsaved(): boolean {
    return this.inFlight !== null || this.upserts.size > 0 || this.deletes.size > 0 || this.marks.size > 0
  }

  /** Restore a queue left by a previous page load (e.g. offline reload). */
  async restore(): Promise<StoredQueue | null> {
    const q = await this.store.load(this.sessionId)
    if (!q) return null
    this.inFlight = q.inFlight
    for (const [id, a] of Object.entries(q.upserts)) this.upserts.set(id, a)
    for (const id of q.deletes) this.deletes.add(id)
    for (const [id, m] of Object.entries(q.marks)) this.marks.set(id, m)
    if (this.hasUnsaved()) {
      this.setState('pending')
      this.schedule(0)
    }
    return q
  }

  upsert(annotation: Annotation): void {
    this.deletes.delete(annotation.id)
    this.upserts.set(annotation.id, annotation)
    this.changed()
  }

  remove(id: string): void {
    this.upserts.delete(id)
    this.deletes.add(id)
    this.changed()
  }

  setMark(mark: MarkIn): void {
    this.marks.set(mark.exam_question_id, mark)
    this.changed()
  }

  /** Send everything now (e.g. before leaving). Resolves when idle or failed. */
  async flush(): Promise<void> {
    this.clearTimers()
    if (this.flushing) {
      await this.flushing
      if (this.hasUnsaved() && this._state !== 'conflict' && this._state !== 'offline') return this.flush()
      return
    }
    this.flushing = this.doFlush().finally(() => {
      this.flushing = null
    })
    return this.flushing
  }

  /** Retry immediately (e.g. the browser came back online). */
  retryNow(): void {
    if (this._state === 'offline' || this._state === 'error') {
      this.retries = 0
      this.schedule(0)
    }
  }

  stop(): void {
    this.stopped = true
    this.clearTimers()
    if (this.retryTimer) clearTimeout(this.retryTimer)
  }

  // ---------------------------------------------------------------------------- internals

  private changed(): void {
    if (this._state === 'conflict') return void this.persist()
    if (this._state !== 'offline' && this._state !== 'saving') this.setState('pending')
    void this.persist()
    this.schedule(this.opts.idleMs)
  }

  private schedule(idleMs: number): void {
    if (this.stopped || this._state === 'conflict') return
    if (this.idleTimer) clearTimeout(this.idleTimer)
    this.idleTimer = setTimeout(() => void this.flush(), idleMs)
    if (!this.maxTimer && idleMs > 0) {
      this.maxTimer = setTimeout(() => void this.flush(), this.opts.maxWaitMs)
    }
  }

  private clearTimers(): void {
    if (this.idleTimer) clearTimeout(this.idleTimer)
    if (this.maxTimer) clearTimeout(this.maxTimer)
    this.idleTimer = null
    this.maxTimer = null
  }

  private snapshot(): StoredQueue {
    return {
      sessionId: this.sessionId,
      inFlight: this.inFlight,
      upserts: Object.fromEntries(this.upserts),
      deletes: [...this.deletes],
      marks: Object.fromEntries(this.marks),
      updatedAt: Date.now(),
    }
  }

  private async persist(): Promise<void> {
    try {
      if (this.hasUnsaved()) await this.store.save(this.snapshot())
      else await this.store.clear(this.sessionId)
    } catch {
      // Storage unavailable: syncing still works, only offline durability is lost.
    }
  }

  private setState(state: SaveState, detail?: string): void {
    this._state = state
    this.opts.onState?.(state, detail)
  }

  private async doFlush(): Promise<void> {
    if (this.stopped || this._state === 'conflict') return
    if (!this.inFlight) {
      if (this.upserts.size === 0 && this.deletes.size === 0 && this.marks.size === 0) {
        if (this._state !== 'saved') this.setState('saved')
        return
      }
      this.inFlight = {
        batchId: this.opts.newBatchId(),
        marksBatchId: this.opts.newBatchId(),
        baseVersion: this.version,
        upserts: [...this.upserts.values()],
        deletes: [...this.deletes],
        marks: [...this.marks.values()],
      }
      this.upserts.clear()
      this.deletes.clear()
      this.marks.clear()
      await this.persist()
    }
    const batch = this.inFlight
    this.setState('saving')
    try {
      // Annotations and marks are two version steps, each idempotent by its own id. Progress
      // is recorded after each confirmed step, so a retry resumes where it stopped.
      if (batch.upserts.length > 0 || batch.deletes.length > 0) {
        const r = await this.transport.putAnnotations(this.sessionId, batch.baseVersion, {
          batch_id: batch.batchId,
          upserts: batch.upserts,
          deletes: batch.deletes,
        })
        batch.upserts = []
        batch.deletes = []
        batch.baseVersion = r.version
        await this.persist()
      }
      if (batch.marks.length > 0) {
        const out = await this.transport.putMarks(this.sessionId, batch.baseVersion, {
          batch_id: batch.marksBatchId,
          marks: batch.marks,
        })
        batch.marks = []
        batch.baseVersion = out.version
        this.opts.onMarks?.(out)
      }
      const version = batch.baseVersion
      this.version = version
      this.opts.onVersion?.(version)
      this.inFlight = null
      this.retries = 0
      await this.persist()
      if (this.hasUnsaved()) {
        this.setState('pending')
        this.schedule(this.opts.idleMs)
      } else {
        this.setState('saved')
      }
    } catch (err) {
      const e = err instanceof ApiError ? err : new ApiError(null, 'NETWORK_ERROR', String(err), null)
      if (e.code === 'VERSION_CONFLICT') {
        this.setState('conflict', e.message)
        return
      }
      if (isTransientError(e) || e.status === null || (e.status !== null && e.status >= 500)) {
        // Keep the same batch (same id) and retry with back-off.
        this.setState('offline', e.message)
        const delay = Math.min(this.opts.retryMaxMs, this.opts.retryBaseMs * 2 ** this.retries)
        this.retries++
        if (this.retryTimer) clearTimeout(this.retryTimer)
        this.retryTimer = setTimeout(() => void this.flush(), delay)
        return
      }
      // Rejected by validation: drop the batch so later edits can save; report it.
      this.inFlight = null
      await this.persist()
      this.setState('error', e.message)
    }
  }
}
