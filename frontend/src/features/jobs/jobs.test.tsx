import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { jobsApi, type Job } from '../../api/jobs'
import { makeAuth, makeMe, renderPage } from '../../test/utils'
import { JobsPage } from './JobsPage'

vi.mock('../../api/jobs', () => ({
  jobsApi: { list: vi.fn(), retry: vi.fn(), cancel: vi.fn() },
  saveBlob: vi.fn(),
}))

const admin = makeAuth({ me: makeMe({ role: 'admin' }) })

function job(overrides: Partial<Job>): Job {
  return {
    id: 'j1', type: 'generate_evaluated_pdf', payload: {}, status: 'failed', attempts: 3, max_attempts: 3,
    run_after: '2026-11-29T10:00:00Z', last_error: 'ObjectNotFound: originals/x.pdf', result: null, created_by: null,
    created_at: '2026-11-29T10:00:00Z', started_at: null, finished_at: null, ...overrides,
  }
}

describe('jobs page', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows failures and lets an admin retry failed and cancel queued jobs', async () => {
    const user = userEvent.setup()
    vi.mocked(jobsApi.list).mockResolvedValue([job({}), job({ id: 'j2', status: 'queued', attempts: 0, last_error: null })])
    vi.mocked(jobsApi.retry).mockResolvedValue(job({ status: 'queued' }))
    vi.mocked(jobsApi.cancel).mockResolvedValue(job({ id: 'j2', status: 'cancelled' }))
    renderPage(<JobsPage />, { auth: admin })
    expect(await screen.findByText(/ObjectNotFound/)).toBeInTheDocument()
    expect(screen.getAllByText('Evaluated PDF')).toHaveLength(2)
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(jobsApi.retry).toHaveBeenCalledWith('j1'))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(jobsApi.cancel).toHaveBeenCalledWith('j2'))
    await user.selectOptions(screen.getByLabelText('Status'), 'failed')
    await waitFor(() => expect(jobsApi.list).toHaveBeenLastCalledWith({ status: 'failed' }))
  })
})
