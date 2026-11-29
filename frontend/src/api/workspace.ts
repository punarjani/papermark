import { api, toApiError } from '../lib/api'
import type { Structure } from './exams'
import type { SubmissionPageInfo } from './submissions'

export type AnnotationType = 'pen' | 'pencil' | 'highlighter' | 'tick' | 'cross' | 'text' | 'mark_label'

export interface StrokeData {
  points: Array<[number, number]>
  width: number
  color: string
  opacity: number
}
export interface StampData {
  x: number
  y: number
  size: number
  color: string
}
export interface TextData {
  x: number
  y: number
  w: number
  text: string
  font_size: number
  color: string
}

/** Annotation in normalized, unrotated page space (all geometry in [0, 1]). */
export type Annotation =
  | { id: string; page_number: number; z_index: number; type: 'pen' | 'pencil' | 'highlighter'; data: StrokeData }
  | { id: string; page_number: number; z_index: number; type: 'tick' | 'cross'; data: StampData }
  | { id: string; page_number: number; z_index: number; type: 'text'; data: TextData }

export interface SessionInfo {
  id: string
  assignment_id: string
  submission_id: string
  status: 'in_progress' | 'submitted' | 'reopened'
  version: number
  last_page: number
  computed_total: string | null
  last_saved_at: string | null
  submitted_at?: string | null
  reopened_at?: string | null
  reopen_reason?: string | null
}

export interface MarkIn {
  exam_question_id: string
  awarded_marks: string | null
  not_attempted: boolean
  comment?: string | null
}

export interface MarkOut extends MarkIn {
  source: string
  updated_at: string | null
}

export interface MarksOut {
  session_id: string
  version: number
  marks: MarkOut[]
  totals: {
    sections: Array<{ section_id: string; label: string; total: string; max: string; counted_question_ids: string[] }>
    overall: string
    max: string
  }
  unmarked_question_ids: string[]
}

export interface SessionBundle {
  session: SessionInfo
  file_url: string
  file_url_expires_in: number
  register_number: string
  exam_id: string
  exam_title: string
  marks_step: string
  pages: SubmissionPageInfo[]
  structure: Structure
  marks: MarksOut
  annotations: Annotation[]
  read_only: boolean
  ai_enabled?: boolean
  ai_can_request?: boolean
}

export interface AnnotationBatch {
  batch_id: string
  upserts: Annotation[]
  deletes: string[]
}

async function call<T>(fn: () => Promise<{ data: T }>): Promise<T> {
  try {
    return (await fn()).data
  } catch (err) {
    throw toApiError(err)
  }
}

export const workspaceApi = {
  open: (assignmentId: string) =>
    call(() => api().post<SessionBundle>(`/assignments/${assignmentId}/session`)),
  setLastPage: (sessionId: string, lastPage: number) =>
    call(() => api().patch<SessionInfo>(`/sessions/${sessionId}`, { last_page: lastPage })),
  putAnnotations: (sessionId: string, version: number, batch: AnnotationBatch) =>
    call(() =>
      api().put<{ version: number; applied: number }>(`/sessions/${sessionId}/annotations:batch`, batch, {
        headers: { 'If-Match': String(version) },
      }),
    ),
  putMarks: (sessionId: string, version: number, body: { batch_id: string; marks: MarkIn[] }) =>
    call(() =>
      api().put<MarksOut>(`/sessions/${sessionId}/marks`, body, { headers: { 'If-Match': String(version) } }),
    ),
}
