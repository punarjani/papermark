import 'fake-indexeddb/auto'

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Annotation, AnnotationBatch, MarkIn, MarksOut } from '../../api/workspace'
import { ApiError } from '../../lib/api'
import { CommandHistory } from './history'
import { indexedDbQueueStore, memoryQueueStore } from './queue-store'
import { SyncEngine, type SaveState, type SyncTransport } from './sync'

function pen(id: string): Annotation {
  return {
    id, page_number: 1, z_index: 1, type: 'pen',
    data: { points: [[0.1, 0.2]], width: 0.002, color: '#d32f2f', opacity: 1 },
  }
}

function marksOut(version: number): MarksOut {
  return { session_id: 's1', version, marks: [], totals: { sections: [], overall: '0.00', max: '10.00' }, unmarked_question_ids: [] }
}

/** Fake server implementing the version and idempotency rules of the real API. */
class FakeServer implements SyncTransport {
  version = 1
  lastBatch: string | null = null
  annotations = new Map<string, Annotation>()
  marks = new Map<string, MarkIn>()
  failNext: Array<'network' | 'after-apply' | 'conflict' | 'invalid'> = []
  calls: string[] = []

  private check(version: number, batchId: string): boolean {
    if (version === this.version) return true
    if (batchId === this.lastBatch) return false
    throw new ApiError(409, 'VERSION_CONFLICT', 'Saved elsewhere', 'r', [{ message: String(this.version) }])
  }

  private fail(): 'after-apply' | null {
    const f = this.failNext.shift()
    if (f === 'network') throw new ApiError(null, 'NETWORK_ERROR', 'offline', null)
    if (f === 'conflict') throw new ApiError(409, 'VERSION_CONFLICT', 'Saved elsewhere', 'r')
    if (f === 'invalid') throw new ApiError(422, 'VALIDATION_ERROR', 'bad', 'r')
    return f === 'after-apply' ? 'after-apply' : null
  }

  async putAnnotations(_s: string, version: number, batch: AnnotationBatch) {
    this.calls.push(`ann v${version}`)
    const after = this.fail()
    if (this.check(version, batch.batch_id)) {
      for (const a of batch.upserts) this.annotations.set(a.id, a)
      for (const id of batch.deletes) this.annotations.delete(id)
      this.version++
      this.lastBatch = batch.batch_id
    }
    if (after) throw new ApiError(null, 'NETWORK_ERROR', 'response lost', null)
    return { version: this.version }
  }

  async putMarks(_s: string, version: number, body: { batch_id: string; marks: MarkIn[] }) {
    this.calls.push(`marks v${version}`)
    const after = this.fail()
    if (this.check(version, body.batch_id)) {
      for (const m of body.marks) this.marks.set(m.exam_question_id, m)
      this.version++
      this.lastBatch = body.batch_id
    }
    if (after) throw new ApiError(null, 'NETWORK_ERROR', 'response lost', null)
    return marksOut(this.version)
  }
}

let ids = 0
const nextId = () => `00000000-0000-4000-8000-${String(++ids).padStart(12, '0')}`

function engine(server: FakeServer, store = memoryQueueStore(), states: SaveState[] = []) {
  return new SyncEngine('s1', server.version, server, store, {
    idleMs: 2000, maxWaitMs: 10000, retryBaseMs: 1000, retryMaxMs: 8000,
    onState: (s) => states.push(s), newBatchId: nextId,
  })
}

// Fake only what SyncEngine uses: fake-indexeddb schedules its callbacks with setImmediate.
beforeEach(() => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] }))
afterEach(() => vi.useRealTimers())

describe('SyncEngine', () => {
  it('debounces edits into one batch', async () => {
    const server = new FakeServer()
    const states: SaveState[] = []
    const sync = engine(server, memoryQueueStore(), states)
    sync.upsert(pen('a1'))
    await vi.advanceTimersByTimeAsync(1000)
    sync.upsert(pen('a2'))
    sync.setMark({ exam_question_id: 'q1', awarded_marks: '2.5', not_attempted: false })
    expect(server.calls).toEqual([])
    await vi.advanceTimersByTimeAsync(2000)
    expect(server.calls).toEqual(['ann v1', 'marks v2'])
    expect(server.annotations.size).toBe(2)
    expect(sync.currentVersion).toBe(3)
    expect(states.at(-1)).toBe('saved')
  })

  it('saves at the latest after maxWait during continuous drawing', async () => {
    const server = new FakeServer()
    const sync = engine(server)
    for (let i = 0; i < 12; i++) {
      sync.upsert(pen(`a${i}`))
      await vi.advanceTimersByTimeAsync(1000)
    }
    expect(server.calls.length).toBeGreaterThanOrEqual(1)
  })

  it('retries a lost response with the same batch id without applying twice', async () => {
    const server = new FakeServer()
    const states: SaveState[] = []
    const sync = engine(server, memoryQueueStore(), states)
    server.failNext = ['after-apply']
    sync.upsert(pen('a1'))
    await sync.flush()
    expect(states.at(-1)).toBe('offline')
    expect(server.version).toBe(2) // applied once on the server
    await vi.advanceTimersByTimeAsync(1000)
    expect(server.calls).toEqual(['ann v1', 'ann v1'])
    expect(server.version).toBe(2)
    expect(states.at(-1)).toBe('saved')
    expect(sync.currentVersion).toBe(2)
  })

  it('resumes at the marks step when only that response was lost', async () => {
    const server = new FakeServer()
    const sync = engine(server)
    server.failNext = [null as never, 'after-apply'].filter(Boolean) as never
    server.failNext = []
    sync.upsert(pen('a1'))
    sync.setMark({ exam_question_id: 'q1', awarded_marks: '1', not_attempted: false })
    // First call succeeds, second (marks) is applied but its response is lost.
    const orig = server.putMarks.bind(server)
    let first = true
    server.putMarks = async (...args) => {
      const out = await orig(...args)
      if (first) {
        first = false
        throw new ApiError(null, 'NETWORK_ERROR', 'lost', null)
      }
      return out
    }
    await sync.flush()
    await vi.advanceTimersByTimeAsync(1000)
    expect(server.calls).toEqual(['ann v1', 'marks v2', 'marks v2'])
    expect(server.version).toBe(3)
    expect(sync.currentVersion).toBe(3)
    expect(sync.hasUnsaved()).toBe(false)
  })

  it('backs off while offline and retries immediately when back online', async () => {
    const server = new FakeServer()
    const sync = engine(server)
    server.failNext = ['network', 'network', 'network']
    sync.upsert(pen('a1'))
    await sync.flush()
    await vi.advanceTimersByTimeAsync(1000) // retry 1 fails
    await vi.advanceTimersByTimeAsync(1999) // retry 2 not yet (2s back-off)
    expect(server.calls.length).toBe(2)
    sync.retryNow()
    await vi.advanceTimersByTimeAsync(0) // fails (3rd)
    sync.retryNow()
    await vi.advanceTimersByTimeAsync(0)
    expect(server.annotations.has('a1')).toBe(true)
    expect(sync.state).toBe('saved')
  })

  it('stops on a version conflict and keeps local changes', async () => {
    const server = new FakeServer()
    const states: SaveState[] = []
    const store = memoryQueueStore()
    const sync = engine(server, store, states)
    server.version = 5 // another tab saved
    sync.upsert(pen('a1'))
    await sync.flush()
    expect(states.at(-1)).toBe('conflict')
    sync.upsert(pen('a2'))
    await vi.advanceTimersByTimeAsync(20000)
    expect(server.calls).toEqual(['ann v1'])
    expect((await store.load('s1'))?.upserts).toHaveProperty('a2')
  })

  it('drops a rejected batch and reports it, so later edits still save', async () => {
    const server = new FakeServer()
    const states: SaveState[] = []
    const sync = engine(server, memoryQueueStore(), states)
    server.failNext = ['invalid']
    sync.upsert(pen('bad'))
    await sync.flush()
    expect(states.at(-1)).toBe('error')
    sync.upsert(pen('good'))
    await vi.advanceTimersByTimeAsync(2000)
    expect([...server.annotations.keys()]).toEqual(['good'])
  })

  it('edits made during a save go into the next batch', async () => {
    const server = new FakeServer()
    const sync = engine(server)
    sync.upsert(pen('a1'))
    const saving = sync.flush()
    sync.upsert(pen('a2'))
    sync.remove('a1')
    await saving
    await vi.advanceTimersByTimeAsync(2000)
    expect([...server.annotations.keys()]).toEqual(['a2'])
    expect(server.calls).toEqual(['ann v1', 'ann v2'])
  })
})

describe('offline durability (IndexedDB)', () => {
  it('restores unsent and in-flight changes after a reload and syncs them once', async () => {
    const store = indexedDbQueueStore()
    const server = new FakeServer()
    server.failNext = ['network']
    const before = engine(server, store)
    before.upsert(pen('kept'))
    before.setMark({ exam_question_id: 'q1', awarded_marks: '3', not_attempted: false })
    await before.flush() // fails: network
    before.upsert(pen('later'))
    await vi.advanceTimersByTimeAsync(0)
    before.stop() // "tab closed"

    const saved = await store.load('s1')
    expect(saved?.inFlight?.upserts.map((a) => a.id)).toEqual(['kept'])
    expect(Object.keys(saved?.upserts ?? {})).toEqual(['later'])

    const after = engine(server, store)
    await after.restore()
    // IndexedDB completes on real (unfaked) callbacks, so await the flushes instead of timers:
    // first the restored in-flight batch (same id), then the edits queued after it.
    await after.flush()
    await after.flush()
    expect([...server.annotations.keys()].sort()).toEqual(['kept', 'later'])
    // The first attempt failed before reaching the server; the retry keeps the same base version.
    expect(server.calls).toEqual(['ann v1', 'ann v1', 'marks v2', 'ann v3'])
    expect(server.marks.get('q1')?.awarded_marks).toBe('3')
    expect(await store.load('s1')).toBeNull()
  })
})

describe('CommandHistory', () => {
  it('undoes and redoes add, delete and modify', () => {
    const h = new CommandHistory()
    const a = pen('a')
    const moved: Annotation = { ...a, data: { ...a.data, color: '#000000' } } as Annotation
    expect(h.push({ kind: 'add', annotation: a })).toEqual({ upsert: a })
    h.push({ kind: 'modify', before: a, after: moved })
    h.push({ kind: 'delete', annotation: moved })
    expect(h.undo()).toEqual({ upsert: moved })
    expect(h.undo()).toEqual({ upsert: a })
    expect(h.undo()).toEqual({ remove: a })
    expect(h.undo()).toBeNull()
    expect(h.redo()).toEqual({ upsert: a })
    expect(h.canRedo).toBe(true)
    h.push({ kind: 'add', annotation: pen('b') })
    expect(h.canRedo).toBe(false)
  })
})
