import { api, toApiError } from '../lib/api'
import type { Page } from './types'

/** Marks travel as decimal strings ("12.50") and are never parsed into floats for totals. */
export type Marks = string

export type ExamStatus =
  | 'draft'
  | 'published'
  | 'evaluating'
  | 'under_review'
  | 'completed'
  | 'archived'

export interface Exam {
  id: string
  code: string
  title: string
  course_code: string
  course_name: string
  academic_year: string
  semester: string | null
  class_name: string | null
  exam_date: string | null
  duration_minutes: number | null
  total_max_marks: Marks
  pass_marks: Marks | null
  marks_step: Marks
  valuation_mode: 'single' | 'double'
  ai_enabled: boolean
  teacher_can_trigger_ai: boolean
  status: ExamStatus
  instructions: string | null
  created_by: string | null
  created_at: string
  updated_at: string
}

export interface ExamInput {
  code: string
  title: string
  course_code: string
  course_name: string
  academic_year: string
  semester?: string | null
  class_name?: string | null
  exam_date?: string | null
  duration_minutes?: number | null
  total_max_marks: Marks
  pass_marks?: Marks | null
  marks_step?: Marks
  instructions?: string | null
  ai_enabled?: boolean
  teacher_can_trigger_ai?: boolean
}

export type ExamUpdate = Partial<ExamInput>

export interface QuestionNode {
  id?: string
  number: string
  question_text?: string | null
  max_marks: Marks
  is_optional?: boolean
  children: QuestionNode[]
}

export interface SectionNode {
  id?: string
  label: string
  title?: string | null
  required_answers?: number | null
  choice_rule: 'best_n' | 'first_n'
  max_marks: Marks
  questions: QuestionNode[]
}

export interface QuestionOut extends QuestionNode {
  id: string
  display_order: number
  has_active_scheme: boolean
  children: QuestionOut[]
}

export interface SectionOut extends SectionNode {
  id: string
  display_order: number
  questions: QuestionOut[]
}

export interface Problem {
  path: string
  message: string
}

export interface Structure {
  exam_id: string
  status: ExamStatus
  editable: boolean
  total_max_marks: Marks
  sections_total: Marks
  sections: SectionOut[]
  problems: Problem[]
  ready_to_publish: boolean
}

export interface RubricItem {
  id: string
  description: string
  marks: Marks
  keywords: string[]
}

export interface Scheme {
  id: string
  exam_question_id: string
  version: number
  model_answer: string | null
  rubric: RubricItem[]
  alternative_methods: Array<{ description: string }>
  evaluator_notes: string | null
  document_path: string | null
  is_active: boolean
  created_by: string | null
  created_at: string
}

export interface SchemeInput {
  document_path?: string | null
  model_answer?: string | null
  rubric: RubricItem[]
  alternative_methods: Array<{ description: string }>
  evaluator_notes?: string | null
}

export interface ActiveScheme {
  exam_question_id: string
  number: string
  max_marks: Marks
  scheme: Scheme | null
}

export interface ExamQuery {
  q?: string
  status?: ExamStatus
  academic_year?: string
  sort?: string
  page?: number
  page_size?: number
}

export type ExamAction = 'publish' | 'unpublish' | 'start-evaluation' | 'archive'

async function call<T>(fn: () => Promise<{ data: T }>): Promise<T> {
  try {
    return (await fn()).data
  } catch (err) {
    throw toApiError(err)
  }
}

export const examsApi = {
  list: (query: ExamQuery) => call(() => api().get<Page<Exam>>('/exams', { params: query })),
  get: (id: string) => call(() => api().get<Exam>(`/exams/${id}`)),
  create: (body: ExamInput) => call(() => api().post<Exam>('/exams', body)),
  update: (id: string, body: ExamUpdate) => call(() => api().patch<Exam>(`/exams/${id}`, body)),
  transition: (id: string, action: ExamAction) =>
    call(() => api().post<Exam>(`/exams/${id}:${action}`)),
  structure: (id: string) => call(() => api().get<Structure>(`/exams/${id}/structure`)),
  saveStructure: (id: string, sections: SectionNode[]) =>
    call(() => api().put<Structure>(`/exams/${id}/structure`, { sections })),
  schemeVersions: (examId: string, questionId: string) =>
    call(() => api().get<Scheme[]>(`/exams/${examId}/questions/${questionId}/marking-schemes`)),
  createScheme: (examId: string, questionId: string, body: SchemeInput) =>
    call(() =>
      api().post<Scheme>(`/exams/${examId}/questions/${questionId}/marking-schemes`, body),
    ),
  activeSchemes: (examId: string) =>
    call(() => api().get<ActiveScheme[]>(`/exams/${examId}/marking-schemes/active`)),
  schemeDocumentUpload: (examId: string, file: { file_name: string; size_bytes: number }) =>
    call(() =>
      api().post<{ document_path: string; upload_url: string; expires_at: string }>(
        `/exams/${examId}/scheme-documents/upload-url`,
        file,
      ),
    ),
  schemeDocumentUrl: (examId: string, schemeId: string) =>
    call(() =>
      api().get<{ url: string; expires_in: number }>(
        `/exams/${examId}/marking-schemes/${schemeId}/document-url`,
      ),
    ),
}
