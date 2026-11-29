/**
 * Direct-to-storage uploads with signed URLs (files never pass through the API server).
 * Client checks here are for quick feedback only; the server validates every file again.
 */

import { getEnv } from './env'

export const REGISTER_NUMBER = /^[A-Za-z0-9][A-Za-z0-9/_.-]{0,49}$/

/** "21CS042 - Asha.pdf" → "21CS042"; returns '' when nothing usable is found. */
export function registerFromFileName(name: string): string {
  const stem = name.replace(/\.pdf$/i, '').trim()
  const first = stem.split(/[\s_,()-]+/).find((part) => REGISTER_NUMBER.test(part)) ?? ''
  return first.slice(0, 50)
}

export async function looksLikePdf(file: Blob): Promise<boolean> {
  const head = new Uint8Array(await file.slice(0, 5).arrayBuffer())
  return String.fromCharCode(...head) === '%PDF-'
}

export function formatBytes(bytes: number | null | undefined): string {
  if (!bytes) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

/**
 * PUT a file to a Supabase signed upload URL, reporting progress (0–1). The signed token
 * authorises the upload; the publishable key is sent only because Supabase's gateway expects
 * an `apikey` header (it is public by design).
 */
export function putToSignedUrl(
  url: string,
  file: Blob,
  onProgress?: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('PUT', url)
    xhr.setRequestHeader('Content-Type', 'application/pdf')
    xhr.setRequestHeader('x-upsert', 'false')
    xhr.setRequestHeader('apikey', getEnv().supabasePublishableKey)
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress?.(e.loaded / e.total)
    }
    xhr.onload = () =>
      xhr.status >= 200 && xhr.status < 300
        ? resolve()
        : reject(new Error(`Upload failed (HTTP ${xhr.status}).`))
    xhr.onerror = () => reject(new Error('Upload failed: network error.'))
    xhr.onabort = () => reject(new Error('Upload cancelled.'))
    signal?.addEventListener('abort', () => xhr.abort())
    xhr.send(file)
  })
}

/** Run tasks with a concurrency limit; results keep their input order. */
export async function runLimited<T>(tasks: Array<() => Promise<T>>, limit: number): Promise<T[]> {
  const results: T[] = new Array(tasks.length)
  let next = 0
  async function worker() {
    while (next < tasks.length) {
      const index = next++
      results[index] = await tasks[index]!()
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, tasks.length) }, worker))
  return results
}
