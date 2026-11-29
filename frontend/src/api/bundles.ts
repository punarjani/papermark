import { api, toApiError } from '../lib/api'
import type { SubmissionStatus } from './submissions'

export type BundleStatus = 'open' | 'assigned' | 'in_progress' | 'completed'
export type AssignmentStatus = 'assigned' | 'in_progress' | 'submitted' | 'revoked'

export interface Progress {
  total: number
  assigned: number
  in_progress: number
  submitted: number
}

export interface Bundle {
  id: string
  exam_id: string
  name: string
  status: BundleStatus
  teacher_id: string | null
  teacher_name: string | null
  due_at: string | null
  created_at: string
  script_count: number
  progress: Progress
}

export interface BundleScript {
  submission_id: string
  register_number: string
  student_name: string | null
  page_count: number | null
  submission_status: SubmissionStatus
  assignment_id: string | null
  assignment_status: AssignmentStatus | null
}

export interface BundleDetail extends Bundle {
  exam_title: string
  exam_code: string
  scripts: BundleScript[]
}

export interface Assignment {
  id: string
  submission_id: string
  register_number: string
  page_count: number | null
  bundle_id: string
  bundle_name: string
  exam_id: string
  exam_title: string
  exam_code: string
  status: AssignmentStatus
  assigned_at: string
  due_at: string | null
}

export interface TeacherWorkload {
  teacher_id: string
  full_name: string
  bundles: number
  progress: Progress
}

export interface ExamProgress {
  exam_id: string
  scripts_total: number
  scripts_ready_unbundled: number
  scripts_by_status: Record<string, number>
  bundles: Bundle[]
  teachers: TeacherWorkload[]
}

export interface TeacherDashboard {
  assigned: number
  in_progress: number
  submitted: number
  bundles: number
  next_due_at: string | null
  exams: Array<{ exam_id: string; title: string; code: string; total: number; submitted: number }>
}

export interface AdminDashboard {
  exams_by_status: Record<string, number>
  scripts_by_status: Record<string, number>
  teachers_active: number
  teachers: TeacherWorkload[]
  assignments: Progress
}

async function call<T>(fn: () => Promise<{ data: T }>): Promise<T> {
  try {
    return (await fn()).data
  } catch (err) {
    throw toApiError(err)
  }
}

export const bundlesApi = {
  progress: (examId: string) => call(() => api().get<ExamProgress>(`/exams/${examId}/progress`)),
  create: (examId: string, body: { name: string; submission_ids: string[]; due_at?: string | null }) =>
    call(() => api().post<Bundle>(`/exams/${examId}/bundles`, body)),
  autoSplit: (
    examId: string,
    body: { size?: number; teacher_ids?: string[]; due_at?: string | null },
  ) => call(() => api().post<Bundle[]>(`/exams/${examId}/bundles:auto-split`, body)),
  get: (id: string) => call(() => api().get<BundleDetail>(`/bundles/${id}`)),
  assign: (id: string, body: { teacher_id: string; due_at?: string | null }) =>
    call(() => api().post<Bundle>(`/bundles/${id}:assign`, body)),
  reassign: (id: string, body: { teacher_id: string; reason: string }) =>
    call(() => api().post<Bundle>(`/bundles/${id}:reassign`, body)),
  removeScript: (id: string, submissionId: string) =>
    call(() => api().delete<void>(`/bundles/${id}/submissions/${submissionId}`)),
  myBundles: () => call(() => api().get<Bundle[]>('/my/bundles')),
  myAssignments: (params: { bundle_id?: string; status?: AssignmentStatus } = {}) =>
    call(() => api().get<Assignment[]>('/my/assignments', { params })),
  teacherDashboard: () => call(() => api().get<TeacherDashboard>('/dashboard/teacher')),
  adminDashboard: () => call(() => api().get<AdminDashboard>('/dashboard/admin')),
}
