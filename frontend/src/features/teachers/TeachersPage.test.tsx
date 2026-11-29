import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { teachersApi } from '../../api/teachers'
import type { Page, Profile } from '../../api/types'
import { ApiError } from '../../lib/api'
import { makeAuth, makeMe, renderPage } from '../../test/utils'
import { TeachersPage } from './TeachersPage'

vi.mock('../../api/teachers', () => ({
  teachersApi: {
    list: vi.fn(),
    invite: vi.fn(),
    update: vi.fn(),
    deactivate: vi.fn(),
    activate: vi.fn(),
    resendInvite: vi.fn(),
    importCsv: vi.fn(),
  },
}))

function teacher(overrides: Partial<Profile> = {}): Profile {
  return {
    id: crypto.randomUUID(),
    email: 'asha.teacher@example.test',
    full_name: 'Asha Synthetic',
    role: 'teacher',
    employee_code: 'T-001',
    department: 'Physics',
    phone: null,
    is_active: true,
    last_login_at: '2026-11-28T10:00:00Z',
    created_at: '2026-11-01T00:00:00Z',
    ...overrides,
  }
}

function page(items: Profile[], total = items.length): Page<Profile> {
  return { items, page: 1, page_size: 25, total }
}

const admin = makeAuth({ me: makeMe({ role: 'admin' }) })

describe('TeachersPage', () => {
  beforeEach(() => {
    vi.mocked(teachersApi.list).mockReset()
    vi.mocked(teachersApi.invite).mockReset()
    vi.mocked(teachersApi.deactivate).mockReset()
  })

  it('lists teachers with status badges', async () => {
    vi.mocked(teachersApi.list).mockResolvedValue(
      page([teacher(), teacher({ full_name: 'Ravi Synthetic', email: 'ravi@example.test', last_login_at: null })]),
    )
    renderPage(<TeachersPage />, { auth: admin })
    expect(await screen.findByText('Asha Synthetic')).toBeInTheDocument()
    const ravi = screen.getByText('Ravi Synthetic').closest('tr')!
    expect(within(ravi).getByText('Invited')).toBeInTheDocument()
    expect(within(ravi).getByRole('button', { name: /Resend invitation/ })).toBeInTheDocument()
    expect(screen.getByText('Showing 1–2 of 2')).toBeInTheDocument()
    expect(teachersApi.list).toHaveBeenCalledWith(
      expect.objectContaining({ is_active: true, sort: 'full_name', page: 1, page_size: 25 }),
    )
  })

  it('shows an empty state with an invite action', async () => {
    vi.mocked(teachersApi.list).mockResolvedValue(page([]))
    renderPage(<TeachersPage />, { auth: admin })
    expect(await screen.findByText('No teachers yet')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Invite the first teacher' })).toBeInTheDocument()
  })

  it('searches after typing stops', async () => {
    vi.mocked(teachersApi.list).mockResolvedValue(page([teacher()]))
    renderPage(<TeachersPage />, { auth: admin })
    await screen.findByText('Asha Synthetic')
    await userEvent.type(screen.getByLabelText('Search teachers'), 'phys')
    await waitFor(() =>
      expect(teachersApi.list).toHaveBeenLastCalledWith(expect.objectContaining({ q: 'phys' })),
    )
  })

  it('validates the invite form before calling the API', async () => {
    vi.mocked(teachersApi.list).mockResolvedValue(page([teacher()]))
    renderPage(<TeachersPage />, { auth: admin })
    await screen.findByText('Asha Synthetic')
    await userEvent.click(screen.getByRole('button', { name: 'Invite teacher' }))
    const dialog = screen.getByRole('dialog', { name: 'Invite teacher' })
    await userEvent.type(within(dialog).getByLabelText(/Email/), 'not-an-email')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Send invitation' }))
    expect(within(dialog).getByText('Enter a valid email address.')).toBeInTheDocument()
    expect(within(dialog).getByText('Full name is required.')).toBeInTheDocument()
    expect(teachersApi.invite).not.toHaveBeenCalled()
  })

  it('invites a teacher and confirms', async () => {
    vi.mocked(teachersApi.list).mockResolvedValue(page([teacher()]))
    vi.mocked(teachersApi.invite).mockResolvedValue(teacher({ email: 'new@example.test' }))
    renderPage(<TeachersPage />, { auth: admin })
    await screen.findByText('Asha Synthetic')
    await userEvent.click(screen.getByRole('button', { name: 'Invite teacher' }))
    const dialog = screen.getByRole('dialog', { name: 'Invite teacher' })
    await userEvent.type(within(dialog).getByLabelText(/Email/), 'new@example.test')
    await userEvent.type(within(dialog).getByLabelText(/Full name/), 'New Synthetic')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Send invitation' }))
    expect(await screen.findByText('Invitation sent to new@example.test.')).toBeInTheDocument()
    expect(teachersApi.invite).toHaveBeenCalledWith({
      email: 'new@example.test',
      full_name: 'New Synthetic',
      employee_code: null,
      department: null,
      phone: null,
    })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('shows server field errors in the form', async () => {
    vi.mocked(teachersApi.list).mockResolvedValue(page([teacher()]))
    vi.mocked(teachersApi.invite).mockRejectedValue(
      new ApiError(409, 'CONFLICT', 'This employee code is already in use', 'r', [
        { field: 'employee_code', issue: 'duplicate' },
      ]),
    )
    renderPage(<TeachersPage />, { auth: admin })
    await screen.findByText('Asha Synthetic')
    await userEvent.click(screen.getByRole('button', { name: 'Invite teacher' }))
    const dialog = screen.getByRole('dialog', { name: 'Invite teacher' })
    await userEvent.type(within(dialog).getByLabelText(/Email/), 'dup@example.test')
    await userEvent.type(within(dialog).getByLabelText(/Full name/), 'Dup')
    await userEvent.type(within(dialog).getByLabelText(/Employee code/), 'T-001')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Send invitation' }))
    expect(await within(dialog).findAllByText('This employee code is already in use')).toHaveLength(2)
    expect(within(dialog).getByLabelText(/Employee code/)).toHaveAttribute('aria-invalid', 'true')
  })

  it('deactivates only after confirmation and reports a failed login sync', async () => {
    const t = teacher()
    vi.mocked(teachersApi.list).mockResolvedValue(page([t]))
    vi.mocked(teachersApi.deactivate).mockResolvedValue({
      teacher: { ...t, is_active: false },
      auth_sync: 'failed',
      message: 'PaperMark access was updated, but the login service could not be updated.',
    })
    renderPage(<TeachersPage />, { auth: admin })
    await userEvent.click(await screen.findByRole('button', { name: 'Deactivate Asha Synthetic' }))
    const dialog = screen.getByRole('dialog', { name: 'Deactivate teacher?' })
    expect(teachersApi.deactivate).not.toHaveBeenCalled()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Deactivate' }))
    expect(teachersApi.deactivate).toHaveBeenCalledWith(t.id)
    expect(await screen.findByRole('alert')).toHaveTextContent('login service could not be updated')
  })

  it('shows API errors when the list fails', async () => {
    vi.mocked(teachersApi.list).mockRejectedValue(
      new ApiError(403, 'FORBIDDEN', 'Administrator access required', 'r'),
    )
    renderPage(<TeachersPage />, { auth: admin })
    expect(await screen.findByRole('alert')).toHaveTextContent('Administrator access required')
  })
})
