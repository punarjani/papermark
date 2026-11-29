import { api, toApiError } from '../lib/api'
import type { MarksOut } from './workspace'

export type AIStatus = 'queued' | 'running' | 'completed' | 'failed'
export type AIDecision = 'pending' | 'accepted' | 'modified' | 'rejected'
export type ProviderName = 'ollama' | 'institution' | 'hosted'

export interface AIRegion {
  page: number
  /** Normalized to the unrotated page: x0, y0, x1, y1. */
  bbox: [number, number, number, number]
}

export interface AISuggestion {
  id: string
  submission_id: string
  exam_question_id: string
  status: AIStatus
  provider: string
  model: string
  prompt_version: string
  transcription: string | null
  suggested_marks: string | null
  max_marks: string
  confidence: string | null
  explanation: string | null
  step_analysis: Array<{ rubric_id: string; awarded: string | number; reason: string }> | null
  alternative_method: boolean
  flags: string[]
  regions: AIRegion[] | null
  error: string | null
  decision: AIDecision
  decided_by: string | null
  decided_at: string | null
  created_at: string
}

export interface HostedApproval {
  approver: string
  approved_on: string
  reference: string
  provider: string
  no_training_no_retention: true
}

export interface AISettings {
  allowed_providers: ProviderName[]
  hosted_approval: HostedApproval | null
}

export interface AIServerStatus {
  provider: string
  configured: boolean
  allowed: boolean
  reachable: boolean | null
  circuit_open: boolean
  queued_jobs: number
  ocr: boolean
  vision_model: string | null
  text_model: string | null
  hosted_approval_recorded: boolean
  settings: AISettings
}

async function call<T>(fn: () => Promise<{ data: T }>): Promise<T> {
  try {
    return (await fn()).data
  } catch (err) {
    throw toApiError(err)
  }
}

const ifMatch = (v: number) => ({ headers: { 'If-Match': String(v) } })

export const aiApi = {
  list: (submissionId: string) => call(() => api().get<AISuggestion[]>(`/submissions/${submissionId}/ai-evaluations`)),
  request: (submissionId: string, questionIds: string[] = []) =>
    call(() =>
      api().post<{ queued: boolean; job_id: string | null }>(`/submissions/${submissionId}/ai-evaluations`, {
        question_ids: questionIds,
      }),
    ),
  requestBulk: (examId: string) =>
    call(() => api().post<{ queued: number; skipped: number }>(`/exams/${examId}/ai-evaluations:bulk`)),
  accept: (id: string, version: number, batchId: string) =>
    call(() => api().post<MarksOut>(`/ai-evaluations/${id}:accept`, { batch_id: batchId }, ifMatch(version))),
  modify: (id: string, version: number, batchId: string, awardedMarks: string, comment?: string) =>
    call(() =>
      api().post<MarksOut>(
        `/ai-evaluations/${id}:modify`,
        { batch_id: batchId, awarded_marks: awardedMarks, comment: comment || null },
        ifMatch(version),
      ),
    ),
  reject: (id: string, reason?: string) =>
    call(() => api().post<void>(`/ai-evaluations/${id}:reject`, { reason: reason || null })),
  status: () => call(() => api().get<AIServerStatus>('/ai/status')),
  saveSettings: (body: AISettings) => call(() => api().put<AISettings>('/settings/ai', body)),
}
