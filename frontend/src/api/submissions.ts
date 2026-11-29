import { api, toApiError } from '../lib/api'

export type SubmissionStatus =
  | 'uploading'
  | 'validating'
  | 'ready'
  | 'rejected'
  | 'assigned'
  | 'in_evaluation'
  | 'evaluated'
  | 'under_review'
  | 'approved'

export interface Submission {
  id: string
  exam_id: string
  register_number: string
  student_name: string | null
  status: SubmissionStatus
  source: string
  original_sha256: string | null
  file_size_bytes: number | null
  page_count: number | null
  rejection_reason: string | null
  final_total: string | null
  uploaded_by: string | null
  created_at: string
  updated_at: string
  duplicate_of: string[]
}

export interface SubmissionPageInfo {
  page_number: number
  width_pt: string
  height_pt: string
  rotation: number
}

export interface SubmissionDetail extends Submission {
  pages: SubmissionPageInfo[]
}

export interface SubmissionList {
  items: Submission[]
  page: number
  page_size: number
  total: number
  counts: Partial<Record<SubmissionStatus, number>>
}

export interface UploadFileRequest {
  register_number: string
  student_name?: string | null
  file_name: string
  size_bytes: number
}

export interface UploadSlot {
  index: number
  register_number: string
  submission_id: string | null
  upload_url: string | null
  expires_at: string | null
  error: string | null
}

export interface UploadSlots {
  max_file_bytes: number
  items: UploadSlot[]
}

export interface SubmissionQuery {
  /** false: scripts not yet in a bundle. */
  assigned?: boolean
  q?: string
  status?: SubmissionStatus
  sort?: string
  page?: number
  page_size?: number
}

async function call<T>(fn: () => Promise<{ data: T }>): Promise<T> {
  try {
    return (await fn()).data
  } catch (err) {
    throw toApiError(err)
  }
}

export const submissionsApi = {
  list: (examId: string, query: SubmissionQuery) =>
    call(() => api().get<SubmissionList>(`/exams/${examId}/submissions`, { params: query })),
  get: (id: string) => call(() => api().get<SubmissionDetail>(`/submissions/${id}`)),
  requestUploads: (examId: string, files: UploadFileRequest[]) =>
    call(() => api().post<UploadSlots>(`/exams/${examId}/submissions/upload-urls`, { files })),
  finalize: (id: string) => call(() => api().post<SubmissionDetail>(`/submissions/${id}:finalize`)),
  fileUrl: (id: string) =>
    call(() => api().get<{ url: string; expires_in: number }>(`/submissions/${id}/file-url`)),
  update: (id: string, body: { register_number?: string; student_name?: string | null }) =>
    call(() => api().patch<SubmissionDetail>(`/submissions/${id}`, body)),
  remove: (id: string) => call(() => api().delete<void>(`/submissions/${id}`)),
}
