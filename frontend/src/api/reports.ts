import { api, toApiError } from '../lib/api'

export interface ExamSummary {
  exam_id: string
  title: string
  max_marks: string
  pass_marks: string | null
  results: number
  approved: number
  count: number
  mean: string | null
  median: string | null
  highest: string | null
  lowest: string | null
  pass_count: number | null
  pass_rate: string | null
  distribution: number[]
  sections: Array<{ section_id: string; label: string; max: string; mean: string | null }>
}

export interface QuestionReport {
  question_id: string
  number: string
  max_marks: string
  answered: number
  not_attempted: number
  unmarked: number
  mean: string | null
  median: string | null
  stdev: string | null
  mean_percent: string | null
  full_marks: number
  zero_marks: number
  distribution: number[]
}

export interface TeacherReport {
  teacher_id: string
  teacher_name: string
  assigned: number
  in_progress: number
  submitted: number
  mean_minutes: string | null
  median_minutes: string | null
  mean_total: string | null
  corrected_scripts: number
  corrections: number
  ai_accepted: number
  ai_modified: number
  ai_rejected: number
}

export interface AIAgreementReport {
  suggestions: number
  failed: number
  accepted: number
  modified: number
  rejected: number
  pending: number
  accept_rate: string | null
  compared: number
  mean_abs_diff: string | null
  exact_rate: string | null
  within_step_rate: string | null
  questions: Array<{
    question_id: string
    number: string
    suggestions: number
    accepted: number
    modified: number
    rejected: number
    pending: number
    compared: number
    mean_abs_diff: string | null
    exact_rate: string | null
  }>
}

async function call<T>(fn: () => Promise<{ data: T }>): Promise<T> {
  try {
    return (await fn()).data
  } catch (err) {
    throw toApiError(err)
  }
}

export const reportsApi = {
  summary: (examId: string, approvedOnly: boolean) =>
    call(() => api().get<ExamSummary>(`/exams/${examId}/reports/summary`, { params: { approved_only: approvedOnly } })),
  questions: (examId: string, approvedOnly: boolean) =>
    call(() =>
      api().get<QuestionReport[]>(`/exams/${examId}/reports/question-analysis`, { params: { approved_only: approvedOnly } }),
    ),
  teachers: (examId: string) => call(() => api().get<TeacherReport[]>(`/exams/${examId}/reports/teacher-summary`)),
  ai: (examId: string) => call(() => api().get<AIAgreementReport>(`/exams/${examId}/reports/ai-agreement`)),
  marksFile: (examId: string, format: 'csv' | 'xlsx', approvedOnly: boolean) =>
    call(() =>
      api().get<Blob>(`/exams/${examId}/reports/marks`, {
        params: { format, approved_only: approvedOnly },
        responseType: 'blob',
      }),
    ),
}
