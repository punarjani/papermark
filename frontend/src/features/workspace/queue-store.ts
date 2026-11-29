import type { Annotation, MarkIn } from '../../api/workspace'

/**
 * Offline queue in IndexedDB (docs/01 §3.1). Unsynced annotation and mark changes survive a
 * reload, a crash or a lost connection, and are retried with the same batch id (idempotent on
 * the server). Data is scoped per evaluation session and per browser profile.
 */
export interface PendingBatch {
  /** Idempotency key of the annotations request. */
  batchId: string
  /** Idempotency key of the marks request. */
  marksBatchId: string
  baseVersion: number
  upserts: Annotation[]
  deletes: string[]
  marks: MarkIn[]
}

export interface StoredQueue {
  sessionId: string
  /** Batch sent but not confirmed (retried with the same id). */
  inFlight: PendingBatch | null
  /** Changes made since, not yet sent. */
  upserts: Record<string, Annotation>
  deletes: string[]
  marks: Record<string, MarkIn>
  updatedAt: number
}

export interface QueueStore {
  load(sessionId: string): Promise<StoredQueue | null>
  save(queue: StoredQueue): Promise<void>
  clear(sessionId: string): Promise<void>
}

const DB_NAME = 'papermark-workspace'
const STORE = 'queues'

function openDb(factory: IDBFactory): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = factory.open(DB_NAME, 1)
    req.onupgradeneeded = () => {
      if (!req.result.objectStoreNames.contains(STORE)) {
        req.result.createObjectStore(STORE, { keyPath: 'sessionId' })
      }
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

function run<T>(db: IDBDatabase, mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, mode)
    const req = fn(tx.objectStore(STORE))
    tx.oncomplete = () => resolve(req.result)
    tx.onerror = () => reject(tx.error)
    tx.onabort = () => reject(tx.error)
  })
}

export function indexedDbQueueStore(factory: IDBFactory | undefined = globalThis.indexedDB): QueueStore {
  let dbPromise: Promise<IDBDatabase> | null = null
  const db = () => {
    if (!factory) return Promise.reject(new Error('IndexedDB is not available'))
    dbPromise ??= openDb(factory)
    return dbPromise
  }
  return {
    async load(sessionId) {
      const value = await run(await db(), 'readonly', (s) => s.get(sessionId))
      return (value as StoredQueue | undefined) ?? null
    },
    async save(queue) {
      await run(await db(), 'readwrite', (s) => s.put(queue))
    },
    async clear(sessionId) {
      await run(await db(), 'readwrite', (s) => s.delete(sessionId))
    },
  }
}

/** Fallback when IndexedDB is unavailable (private mode): changes still sync, but a reload while offline loses them. */
export function memoryQueueStore(): QueueStore {
  const data = new Map<string, StoredQueue>()
  return {
    load: async (id) => structuredClone(data.get(id) ?? null),
    save: async (q) => void data.set(q.sessionId, structuredClone(q)),
    clear: async (id) => void data.delete(id),
  }
}
