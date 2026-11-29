import { api, toApiError } from '../lib/api'

export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'

export interface Job {
  id: string
  type: string
  payload: Record<string, unknown>
  status: JobStatus
  attempts: number
  max_attempts: number
  run_after: string
  last_error: string | null
  result: Record<string, unknown> | null
  created_by: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

async function call<T>(fn: () => Promise<{ data: T }>): Promise<T> {
  try {
    return (await fn()).data
  } catch (err) {
    throw toApiError(err)
  }
}

/** Save a Blob as a file in the browser. */
export function saveBlob(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

export const jobsApi = {
  list: (params: { type?: string; status?: JobStatus } = {}) => call(() => api().get<Job[]>('/jobs', { params })),
  retry: (id: string) => call(() => api().post<Job>(`/jobs/${id}:retry`)),
  cancel: (id: string) => call(() => api().post<Job>(`/jobs/${id}:cancel`)),
  regeneratePdf: (submissionId: string) =>
    call(() => api().post<{ status: string }>(`/submissions/${submissionId}/evaluated-pdf:regenerate`)),
  evaluatedPdfUrl: (submissionId: string) =>
    call(() =>
      api().get<{ url: string; expires_in: number; version: number }>(`/submissions/${submissionId}/evaluated-pdf-url`),
    ),
  /** ZIP of the latest evaluated PDFs (authenticated download, saved as a file). */
  exportZip: async (examId: string, approvedOnly: boolean) => {
    const res = await call(() =>
      api().get<Blob>(`/exams/${examId}/evaluated-pdfs.zip`, {
        params: { approved_only: approvedOnly },
        responseType: 'blob',
      }),
    )
    return res
  },
}
