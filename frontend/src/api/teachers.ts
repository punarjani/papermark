import { api, toApiError } from '../lib/api'
import type { Page, Profile } from './types'

export interface TeacherQuery {
  q?: string
  department?: string
  is_active?: boolean
  sort?: string
  page?: number
  page_size?: number
}

export interface TeacherInput {
  email: string
  full_name: string
  employee_code?: string | null
  department?: string | null
  phone?: string | null
}

export type TeacherUpdate = Partial<Omit<TeacherInput, 'email'>>

export interface TeacherActionResult {
  teacher: Profile
  auth_sync: 'ok' | 'failed'
  message: string | null
}

export interface ImportRow {
  row: number
  email: string | null
  status: 'created' | 'valid' | 'skipped' | 'error'
  message: string | null
  teacher_id: string | null
}

export interface ImportResult {
  dry_run: boolean
  total_rows: number
  created: number
  valid: number
  skipped: number
  errors: number
  rows: ImportRow[]
}

async function call<T>(fn: () => Promise<{ data: T }>): Promise<T> {
  try {
    return (await fn()).data
  } catch (err) {
    throw toApiError(err)
  }
}

export const teachersApi = {
  list: (query: TeacherQuery) =>
    call(() => api().get<Page<Profile>>('/teachers', { params: query })),
  get: (id: string) => call(() => api().get<Profile>(`/teachers/${id}`)),
  invite: (body: TeacherInput) => call(() => api().post<Profile>('/teachers', body)),
  update: (id: string, body: TeacherUpdate) =>
    call(() => api().patch<Profile>(`/teachers/${id}`, body)),
  deactivate: (id: string) =>
    call(() => api().post<TeacherActionResult>(`/teachers/${id}:deactivate`)),
  activate: (id: string) =>
    call(() => api().post<TeacherActionResult>(`/teachers/${id}:activate`)),
  resendInvite: (id: string) =>
    call(() => api().post<TeacherActionResult>(`/teachers/${id}:resend-invite`)),
  importCsv: (csv: string, dryRun: boolean) =>
    call(() =>
      api().post<ImportResult>('/teachers/import', csv, {
        params: { dry_run: dryRun },
        headers: { 'Content-Type': 'text/csv' },
      }),
    ),
}
