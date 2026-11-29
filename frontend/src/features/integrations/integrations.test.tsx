import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { integrationsApi, parseMappingTable, type GoogleConnection } from '../../api/integrations'
import { makeAuth, makeMe, renderPage } from '../../test/utils'
import { GoogleImportPanel } from './GoogleImportPanel'
import { IntegrationsPage } from './IntegrationsPage'

vi.mock('../../api/integrations', async (orig) => ({
  ...(await orig<typeof import('../../api/integrations')>()),
  integrationsApi: {
    list: vi.fn(), start: vi.fn(), disconnect: vi.fn(), courses: vi.fn(), coursework: vi.fn(), form: vi.fn(),
    sources: vi.fn(), createSource: vi.fn(), runImport: vi.fn(),
  },
}))

const admin = makeAuth({ me: makeMe({ role: 'admin' }) })
const conn: GoogleConnection = {
  id: 'g1', provider: 'google_classroom', google_account_email: 'synthetic.admin@example.test', scopes: [],
  status: 'active', connected_at: '2026-11-29T10:00:00Z', last_synced_at: null, last_error: null,
}

describe('mapping table', () => {
  it('parses email/register lines and reports invalid ones', () => {
    const r = parseMappingTable('A@School.example, SYN-1\nb@school.example;SYN-2\n\nnot-an-email,X\nc@school.example,bad reg')
    expect(r.entries).toEqual({ 'a@school.example': 'SYN-1', 'b@school.example': 'SYN-2' })
    expect(r.invalid).toEqual(['not-an-email,X', 'c@school.example,bad reg'])
  })
})

describe('integrations page', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows the connect outcome, starts consent and disconnects', async () => {
    const user = userEvent.setup()
    vi.mocked(integrationsApi.list).mockResolvedValue([conn])
    vi.mocked(integrationsApi.start).mockResolvedValue({ url: 'https://accounts.google.com/o/oauth2/v2/auth?x' })
    vi.mocked(integrationsApi.disconnect).mockResolvedValue(undefined)
    const assign = vi.fn()
    vi.stubGlobal('location', { ...window.location, assign })
    renderPage(<IntegrationsPage />, { auth: admin, path: '/admin/integrations?google=scopes' })
    expect(await screen.findByText(/did not grant all the read permissions/)).toBeInTheDocument()
    expect(await screen.findByText(/Google Classroom · synthetic.admin@example.test/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Connect Google Forms' }))
    await waitFor(() => expect(integrationsApi.start).toHaveBeenCalledWith('google_forms'))
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://accounts.google.com/o/oauth2/v2/auth?x'))
    await user.click(screen.getByRole('button', { name: 'Disconnect' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Disconnect' }))
    await waitFor(() => expect(integrationsApi.disconnect).toHaveBeenCalledWith('g1'))
    vi.unstubAllGlobals()
  })
})

describe('google import panel', () => {
  beforeEach(() => vi.clearAllMocks())

  it('links Classroom coursework with a mapping table and runs an import', async () => {
    const user = userEvent.setup()
    vi.mocked(integrationsApi.list).mockResolvedValue([conn])
    vi.mocked(integrationsApi.sources).mockResolvedValue([])
    vi.mocked(integrationsApi.courses).mockResolvedValue([{ id: 'c1', name: 'Synthetic Physics', section: 'A' }])
    vi.mocked(integrationsApi.coursework).mockResolvedValue([{ id: 'w1', title: 'Midterm scripts', state: 'PUBLISHED' }])
    vi.mocked(integrationsApi.createSource).mockResolvedValue({} as never)
    renderPage(<GoogleImportPanel examId="e1" canUpload />, { auth: admin })
    await user.click(await screen.findByRole('button', { name: 'Add source' }))
    await user.selectOptions(await screen.findByLabelText('Google connection'), 'g1')
    await user.selectOptions(await screen.findByLabelText('Course'), await screen.findByRole('option', { name: 'Synthetic Physics (A)' }))
    await user.selectOptions(await screen.findByLabelText('Coursework'), await screen.findByRole('option', { name: 'Midterm scripts' }))
    await user.click(screen.getByLabelText(/From a table/))
    const link = screen.getByRole('button', { name: 'Link source' })
    expect(link).toBeDisabled()
    await user.type(screen.getByLabelText('Email, register number'), 'a@school.example,SYN-1')
    expect(link).toBeEnabled()
    await user.click(link)
    await waitFor(() =>
      expect(integrationsApi.createSource).toHaveBeenCalledWith('e1', {
        integration_id: 'g1', course_id: 'c1', coursework_id: 'w1',
        register_mapping: { mode: 'table', entries: { 'a@school.example': 'SYN-1' } },
      }),
    )
  })

  it('shows the last import result and starts another import', async () => {
    const user = userEvent.setup()
    vi.mocked(integrationsApi.sources).mockResolvedValue([{
      id: 's1', exam_id: 'e1', integration_id: 'g1', provider: 'google_forms', course_id: null, coursework_id: null,
      form_id: 'form1', register_number_field: 'q', file_question_id: 'f', register_mapping: { mode: 'email_local_part' },
      title: 'Synthetic upload form', created_at: '2026-11-29T10:00:00Z', last_imported_at: '2026-11-29T11:00:00Z',
      last_result: { found: 5, imported: 3, existing: 0, rejected: 1, unmapped: 1, conflicts: 0, no_file: 0, failed: 0, messages: ['SYN-9: not a PDF'] },
    }])
    vi.mocked(integrationsApi.runImport).mockResolvedValue({ queued: true, job_id: 'j1' })
    renderPage(<GoogleImportPanel examId="e1" canUpload />, { auth: admin })
    expect(await screen.findByTestId('import-result-s1')).toHaveTextContent('3 imported')
    expect(screen.getByText('SYN-9: not a PDF')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Import now' }))
    await waitFor(() => expect(integrationsApi.runImport).toHaveBeenCalledWith('e1', 's1'))
  })
})
