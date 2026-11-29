import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { adminApi, type AuditEntry } from '../../api/admin'
import { makeAuth, makeMe, renderPage } from '../../test/utils'
import { AuditLogPage } from './AuditLogPage'
import { SettingsPage } from './SettingsPage'

vi.mock('../../api/admin', () => ({ adminApi: { audit: vi.fn(), auditCsv: vi.fn(), settings: vi.fn(), saveSettings: vi.fn() } }))
vi.mock('../../api/jobs', () => ({ saveBlob: vi.fn() }))

const admin = makeAuth({ me: makeMe({ role: 'admin' }) })

function entry(i: number, over: Partial<AuditEntry> = {}): AuditEntry {
  return {
    id: `a${i}`, occurred_at: '2026-11-29T10:00:00Z', actor_id: 'u1', actor_name: 'Synthetic Admin', actor_role: 'admin',
    action: 'result.correct', entity_type: 'submission_result', entity_id: '1234567890', exam_id: null, before: null,
    after: { reason: '<img src=x onerror=alert(1)>' }, ip_address: null, request_id: null, ...over,
  }
}

describe('audit log page', () => {
  beforeEach(() => vi.clearAllMocks())

  it('filters, pages and renders values as text', async () => {
    const user = userEvent.setup()
    vi.mocked(adminApi.audit)
      .mockResolvedValueOnce({ items: [entry(1)], next_before: '2026-11-29T09:00:00Z' })
      .mockResolvedValueOnce({ items: [entry(2, { action: 'session.submit', actor_name: 'Synthetic Teacher', actor_role: 'teacher' })], next_before: null })
      .mockResolvedValue({ items: [], next_before: null })
    const { container } = renderPage(<AuditLogPage />, { auth: admin })
    expect(await screen.findByText('result.correct')).toBeInTheDocument()
    expect(container.querySelector('img')).toBeNull() // never interpreted as HTML
    await user.click(screen.getByRole('button', { name: 'Older entries' }))
    expect(await screen.findByText('session.submit')).toBeInTheDocument()
    expect(adminApi.audit).toHaveBeenLastCalledWith({}, '2026-11-29T09:00:00Z')
    await user.type(screen.getByLabelText('Action starts with'), 'exam.')
    await user.click(screen.getByRole('button', { name: 'Filter' }))
    await waitFor(() => expect(adminApi.audit).toHaveBeenLastCalledWith({ action: 'exam.' }, undefined))
    expect(await screen.findByText('No entries')).toBeInTheDocument()
  })
})

describe('settings page', () => {
  beforeEach(() => vi.clearAllMocks())

  it('validates and saves allow-listed settings', async () => {
    const user = userEvent.setup()
    vi.mocked(adminApi.settings).mockResolvedValue({
      institution_name: 'PaperMark', support_email: null, retention_years: 7,
      'ai.allowed_providers': ['ollama'], 'ai.hosted_approval_recorded': false,
    })
    vi.mocked(adminApi.saveSettings).mockImplementation(async (b) => ({
      institution_name: b.institution_name ?? '', support_email: b.support_email ?? null, retention_years: b.retention_years ?? 7,
      'ai.allowed_providers': ['ollama'], 'ai.hosted_approval_recorded': false,
    }))
    renderPage(<SettingsPage />, { auth: admin })
    const years = await screen.findByLabelText(/Retention/)
    await user.clear(years)
    await user.type(years, '99')
    expect(screen.getByText('1 to 50 years')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
    await user.clear(years)
    await user.type(years, '10')
    await user.clear(screen.getByLabelText('Institution name'))
    await user.type(screen.getByLabelText('Institution name'), 'Synthetic College')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(adminApi.saveSettings).toHaveBeenCalledWith({ institution_name: 'Synthetic College', retention_years: 10 }))
  })
})
