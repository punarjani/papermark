import { api, toApiError } from '../lib/api'

export interface AuditEntry {
  id: string
  occurred_at: string
  actor_id: string | null
  actor_name: string | null
  actor_role: 'admin' | 'teacher' | null
  action: string
  entity_type: string
  entity_id: string | null
  exam_id: string | null
  before: Record<string, unknown> | null
  after: Record<string, unknown> | null
  ip_address: string | null
  request_id: string | null
}

export interface AuditQuery {
  action?: string
  entity_type?: string
  exam_id?: string
  actor_id?: string
  since?: string
  until?: string
}

export interface AppSettings {
  institution_name: string
  support_email: string | null
  retention_years: number
  'ai.allowed_providers': string[]
  'ai.hosted_approval_recorded': boolean
}

async function call<T>(fn: () => Promise<{ data: T }>): Promise<T> {
  try {
    return (await fn()).data
  } catch (err) {
    throw toApiError(err)
  }
}

const clean = (q: AuditQuery) => Object.fromEntries(Object.entries(q).filter(([, v]) => v))

export const adminApi = {
  audit: (q: AuditQuery, before?: string) =>
    call(() =>
      api().get<{ items: AuditEntry[]; next_before: string | null }>('/audit-logs', {
        params: { ...clean(q), ...(before ? { before } : {}), limit: 50 },
      }),
    ),
  auditCsv: (q: AuditQuery) =>
    call(() => api().get<Blob>('/audit-logs/export', { params: clean(q), responseType: 'blob' })),
  settings: () => call(() => api().get<AppSettings>('/settings')),
  saveSettings: (body: Partial<Pick<AppSettings, 'institution_name' | 'support_email' | 'retention_years'>>) =>
    call(() => api().patch<AppSettings>('/settings', body)),
}
