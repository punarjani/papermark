import { api, toApiError } from '../lib/api'
import type { AISuggestion } from './ai'
import type { SubmissionPageInfo } from './submissions'
import type { Annotation, MarksOut, SessionInfo } from './workspace'

export type ResultStatus = 'pending_review' | 'approved' | 'withheld'
export type ResultMethod = 'single_valuation' | 'average' | 'moderated' | 'admin_corrected'
export type MarkSource = 'manual' | 'ai_accepted' | 'ai_modified' | 'admin_correction'

export interface SubmitProblem {
  question_id: string
  number: string
  issue: string
  message: string
}

export interface ValidateOut {
  ok: boolean
  problems: SubmitProblem[]
  totals: MarksOut['totals']
}

export interface SubmitOut {
  session: SessionInfo
  result_id: string
  totals: MarksOut['totals']
}

export interface ResultListItem {
  id: string
  submission_id: string
  register_number: string
  student_name: string | null
  teacher_id: string | null
  teacher_name: string | null
  session_id: string | null
  session_status: SessionInfo['status'] | null
  status: ResultStatus
  method: ResultMethod
  total: string
  max: string
  corrected: boolean
  version: number
  submitted_at: string | null
  approved_at: string | null
}

export interface ResultMark {
  exam_question_id: string
  number: string
  max_marks: string
  awarded_marks: string | null
  not_attempted: boolean
  source: MarkSource
  correction_reason: string | null
  teacher_awarded: string | null
  teacher_not_attempted: boolean
  teacher_comment: string | null
  updated_at: string | null
}

export interface HistoryEntry {
  id: string
  exam_question_id: string
  old_awarded: string | null
  new_awarded: string | null
  old_not_attempted: boolean | null
  new_not_attempted: boolean | null
  source: MarkSource
  reason: string | null
  changed_by: string
  changed_at: string
}

export interface ResultDetail {
  id: string
  exam_id: string
  exam_title: string
  marks_step: string
  submission_id: string
  register_number: string
  student_name: string | null
  teacher_id: string | null
  teacher_name: string | null
  status: ResultStatus
  method: ResultMethod
  total: string
  totals: MarksOut['totals']
  version: number
  approved_by: string | null
  approved_at: string | null
  withheld_reason: string | null
  session: (SessionInfo & { reopen_reason?: string | null; submitted_at?: string | null }) | null
  marks: ResultMark[]
  history: HistoryEntry[]
  file_url: string | null
  file_url_expires_in: number
  pages: SubmissionPageInfo[]
  annotations: Annotation[]
  ai_suggestions?: AISuggestion[]
}

export interface Correction {
  exam_question_id: string
  awarded_marks: string | null
  not_attempted: boolean
  correction_reason: string
}

async function call<T>(fn: () => Promise<{ data: T }>): Promise<T> {
  try {
    return (await fn()).data
  } catch (err) {
    throw toApiError(err)
  }
}

export const evaluationApi = {
  validate: (sessionId: string) => call(() => api().post<ValidateOut>(`/sessions/${sessionId}:validate`)),
  submit: (sessionId: string, version: number) =>
    call(() => api().post<SubmitOut>(`/sessions/${sessionId}:submit`, null, { headers: { 'If-Match': String(version) } })),
  reopenSession: (sessionId: string, reason: string) =>
    call(() => api().post<SessionInfo>(`/sessions/${sessionId}:reopen`, { reason })),
}

export const resultsApi = {
  list: (examId: string, status?: ResultStatus) =>
    call(() =>
      api().get<{ items: ResultListItem[]; counts: Partial<Record<ResultStatus, number>> }>(`/exams/${examId}/results`, {
        params: status ? { status } : {},
      }),
    ),
  get: (id: string) => call(() => api().get<ResultDetail>(`/results/${id}`)),
  correct: (id: string, version: number, marks: Correction[]) =>
    call(() => api().put<ResultDetail>(`/results/${id}/marks`, { marks }, { headers: { 'If-Match': String(version) } })),
  approve: (id: string, version: number) =>
    call(() => api().post<void>(`/results/${id}:approve`, null, { headers: { 'If-Match': String(version) } })),
  withhold: (id: string, reason: string) => call(() => api().post<void>(`/results/${id}:withhold`, { reason })),
  reopen: (id: string, reason: string) => call(() => api().post<void>(`/results/${id}:reopen`, { reason })),
  approveBulk: (examId: string) =>
    call(() => api().post<{ approved: number; skipped: number }>(`/exams/${examId}/results:approve-bulk`, { confirm: true })),
}
