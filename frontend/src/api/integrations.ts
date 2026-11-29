import { api, toApiError } from '../lib/api'

export type GoogleProduct = 'google_classroom' | 'google_forms'

export interface GoogleConnection {
  id: string
  provider: GoogleProduct
  google_account_email: string
  scopes: string[]
  status: 'active' | 'revoked' | 'error'
  connected_at: string
  last_synced_at: string | null
  last_error: string | null
}

export interface ImportResult {
  found: number
  imported: number
  existing: number
  rejected: number
  unmapped: number
  conflicts: number
  no_file: number
  failed: number
  messages: string[]
}

export interface ExternalSource {
  id: string
  exam_id: string
  integration_id: string
  provider: GoogleProduct
  course_id: string | null
  coursework_id: string | null
  form_id: string | null
  register_number_field: string | null
  file_question_id: string | null
  register_mapping: { mode: 'email_local_part' | 'table'; entries?: Record<string, string> }
  title: string | null
  created_at: string
  last_imported_at: string | null
  last_result: ImportResult | null
}

export interface SourceInput {
  integration_id: string
  course_id?: string
  coursework_id?: string
  form_id?: string
  register_number_field?: string
  file_question_id?: string
  register_mapping?: { mode: 'email_local_part' | 'table'; entries: Record<string, string> }
}

async function call<T>(fn: () => Promise<{ data: T }>): Promise<T> {
  try {
    return (await fn()).data
  } catch (err) {
    throw toApiError(err)
  }
}

export const integrationsApi = {
  list: () => call(() => api().get<GoogleConnection[]>('/integrations/google')),
  start: (provider: GoogleProduct) =>
    call(() => api().post<{ url: string }>('/integrations/google/oauth/start', { provider })),
  disconnect: (id: string) => call(() => api().delete<void>(`/integrations/google/${id}`)),
  courses: (id: string) =>
    call(() => api().get<Array<{ id: string; name: string; section: string | null }>>(`/integrations/google/${id}/classroom/courses`)),
  coursework: (id: string, courseId: string) =>
    call(() =>
      api().get<Array<{ id: string; title: string; state: string }>>(
        `/integrations/google/${id}/classroom/courses/${encodeURIComponent(courseId)}/coursework`,
      ),
    ),
  form: (id: string, formId: string) =>
    call(() =>
      api().get<{ form_id: string; title: string | null; questions: Array<{ question_id: string; title: string; kind: string }> }>(
        `/integrations/google/${id}/forms/${encodeURIComponent(formId)}`,
      ),
    ),
  sources: (examId: string) => call(() => api().get<ExternalSource[]>(`/exams/${examId}/external-sources`)),
  createSource: (examId: string, body: SourceInput) =>
    call(() => api().post<ExternalSource>(`/exams/${examId}/external-sources`, body)),
  runImport: (examId: string, sourceId: string) =>
    call(() => api().post<{ queued: boolean; job_id: string | null }>(`/exams/${examId}/external-sources/${sourceId}:import`)),
}

/** "email,register" lines → mapping table; returns the invalid lines too. */
export function parseMappingTable(text: string): { entries: Record<string, string>; invalid: string[] } {
  const entries: Record<string, string> = {}
  const invalid: string[] = []
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim()
    if (!line) continue
    const [email, register] = line.split(/[,;\t]/).map((x) => x?.trim() ?? '')
    if (!email || !register || !email.includes('@') || !/^[A-Za-z0-9][A-Za-z0-9/_.-]{0,49}$/.test(register)) {
      invalid.push(line)
      continue
    }
    entries[email.toLowerCase()] = register
  }
  return { entries, invalid }
}
