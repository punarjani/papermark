import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { bundlesApi, type Bundle, type ExamProgress } from '../../api/bundles'
import { examsApi, type Exam } from '../../api/exams'
import { teachersApi } from '../../api/teachers'
import type { Profile } from '../../api/types'
import { makeAuth, makeMe, renderRoutes } from '../../test/utils'
import { TeacherBundlePage } from '../dashboard/TeacherBundlePage'
import { TeacherHomePage } from '../dashboard/TeacherHomePage'
import { ExamLayout } from '../exams/ExamLayout'
import { AllocationTab } from './AllocationTab'

vi.mock('../../api/exams', () => ({ examsApi: { get: vi.fn(), transition: vi.fn() } }))
vi.mock('../../api/teachers', () => ({ teachersApi: { list: vi.fn() } }))
vi.mock('../../api/bundles', () => ({
  bundlesApi: {
    progress: vi.fn(), create: vi.fn(), autoSplit: vi.fn(), get: vi.fn(), assign: vi.fn(),
    reassign: vi.fn(), removeScript: vi.fn(), myBundles: vi.fn(), myAssignments: vi.fn(),
    teacherDashboard: vi.fn(), adminDashboard: vi.fn(),
  },
}))

const admin = makeAuth({ me: makeMe({ role: 'admin' }) })
const teacherAuth = makeAuth({ me: makeMe({ role: 'teacher', full_name: 'Synthetic Teacher' }) })

const exam = {
  id: 'e1', code: 'X1', title: 'Synthetic exam', course_code: 'C', course_name: 'Course',
  academic_year: '2026-27', semester: null, class_name: null, exam_date: null,
  duration_minutes: null, total_max_marks: '10.00', pass_marks: null, marks_step: '0.50',
  valuation_mode: 'single', ai_enabled: false, teacher_can_trigger_ai: false, status: 'published',
  instructions: null, created_by: null, created_at: '2026-11-29T00:00:00Z',
  updated_at: '2026-11-29T00:00:00Z',
} satisfies Exam

function bundle(overrides: Partial<Bundle> = {}): Bundle {
  return {
    id: 'b1', exam_id: 'e1', name: 'Bundle 1', status: 'open', teacher_id: null,
    teacher_name: null, due_at: null, created_at: '2026-11-29T00:00:00Z', script_count: 3,
    progress: { total: 0, assigned: 0, in_progress: 0, submitted: 0 },
    ...overrides,
  }
}

function teacher(id: string, name: string): Profile {
  return {
    id, email: `${id}@example.test`, full_name: name, role: 'teacher', employee_code: null,
    department: null, phone: null, is_active: true, last_login_at: null,
    created_at: '2026-11-01T00:00:00Z',
  }
}

function progress(overrides: Partial<ExamProgress> = {}): ExamProgress {
  return {
    exam_id: 'e1', scripts_total: 5, scripts_ready_unbundled: 5,
    scripts_by_status: { ready: 5 }, bundles: [], teachers: [], ...overrides,
  }
}

const routes = [
  { path: '/admin/exams/:examId', element: <ExamLayout />, children: [{ path: 'allocation', element: <AllocationTab /> }] },
  { path: '/teacher', element: <TeacherHomePage /> },
  { path: '/teacher/bundles/:bundleId', element: <TeacherBundlePage /> },
]

beforeEach(() => {
  vi.mocked(examsApi.get).mockResolvedValue(exam)
  vi.mocked(teachersApi.list).mockResolvedValue({
    items: [teacher('t1', 'Asha Synthetic'), teacher('t2', 'Ravi Synthetic')], page: 1, page_size: 100, total: 2,
  })
  for (const fn of Object.values(bundlesApi)) vi.mocked(fn).mockReset()
})

describe('AllocationTab', () => {
  it('splits scripts evenly across chosen teachers', async () => {
    vi.mocked(bundlesApi.progress).mockResolvedValue(progress())
    vi.mocked(bundlesApi.autoSplit).mockImplementation(async () => [
      bundle({ status: 'assigned', teacher_id: 't1' }), bundle({ id: 'b2', status: 'assigned', teacher_id: 't2' }),
    ])
    renderRoutes(routes, { auth: admin, path: '/admin/exams/e1/allocation' })
    await userEvent.click(await screen.findByRole('button', { name: 'Auto-split' }))
    const dialog = screen.getByRole('dialog', { name: 'Split scripts into bundles' })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Split' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Choose at least one teacher.')
    await userEvent.click(await within(dialog).findByLabelText('Asha Synthetic'))
    await userEvent.click(within(dialog).getByLabelText('Ravi Synthetic'))
    expect(within(dialog).getByText(/about 3 scripts each/)).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Split' }))
    await waitFor(() =>
      expect(bundlesApi.autoSplit).toHaveBeenCalledWith('e1', { teacher_ids: ['t1', 't2'], due_at: null }),
    )
    expect(await screen.findByText('2 bundle(s) created.')).toBeInTheDocument()
  })

  it('requires a reason to reassign', async () => {
    vi.mocked(bundlesApi.progress).mockResolvedValue(
      progress({ bundles: [bundle({ status: 'assigned', teacher_id: 't1', teacher_name: 'Asha Synthetic', progress: { total: 3, assigned: 3, in_progress: 0, submitted: 0 } })] }),
    )
    vi.mocked(bundlesApi.reassign).mockImplementation(async () => bundle({ status: 'assigned', teacher_id: 't2', teacher_name: 'Ravi Synthetic' }))
    renderRoutes(routes, { auth: admin, path: '/admin/exams/e1/allocation' })
    await userEvent.click(await screen.findByRole('button', { name: 'Reassign' }))
    const dialog = screen.getByRole('dialog', { name: 'Reassign Bundle 1' })
    // The current teacher is not offered.
    const select = within(dialog).getByLabelText('Teacher')
    await waitFor(() => expect(within(select).queryByRole('option', { name: /Ravi/ })).toBeInTheDocument())
    expect(within(select).queryByRole('option', { name: /Asha/ })).not.toBeInTheDocument()
    await userEvent.selectOptions(select, 't2')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Reassign' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Give a reason')
    await userEvent.type(within(dialog).getByLabelText(/Reason/), 'Teacher on leave')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Reassign' }))
    await waitFor(() =>
      expect(bundlesApi.reassign).toHaveBeenCalledWith('b1', { teacher_id: 't2', reason: 'Teacher on leave' }),
    )
  })

  it('explains that allocation waits for publishing', async () => {
    vi.mocked(examsApi.get).mockResolvedValue({ ...exam, status: 'draft' })
    vi.mocked(bundlesApi.progress).mockResolvedValue(progress())
    renderRoutes(routes, { auth: admin, path: '/admin/exams/e1/allocation' })
    expect(await screen.findByText(/once the exam is published/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Auto-split' })).not.toBeInTheDocument()
  })
})

describe('Teacher pages', () => {
  it('shows real counts and bundles', async () => {
    vi.mocked(bundlesApi.teacherDashboard).mockResolvedValue({
      assigned: 2, in_progress: 1, submitted: 3, bundles: 1, next_due_at: '2026-12-20T10:00:00Z', exams: [],
    })
    vi.mocked(bundlesApi.myBundles).mockResolvedValue([
      bundle({ status: 'in_progress', teacher_id: 'me', script_count: 6, progress: { total: 6, assigned: 2, in_progress: 1, submitted: 3 } }),
    ])
    renderRoutes(routes, { auth: teacherAuth, path: '/teacher' })
    expect(await screen.findByText('Bundle 1')).toBeInTheDocument()
    expect(screen.getByText('To start').nextSibling).toHaveTextContent('2')
    expect(screen.getByText('3 of 6 submitted · 1 in progress')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Bundle 1/ })).toHaveAttribute('href', '/teacher/bundles/b1')
  })

  it('shows an empty state without assignments', async () => {
    vi.mocked(bundlesApi.teacherDashboard).mockResolvedValue({
      assigned: 0, in_progress: 0, submitted: 0, bundles: 0, next_due_at: null, exams: [],
    })
    vi.mocked(bundlesApi.myBundles).mockResolvedValue([])
    renderRoutes(routes, { auth: teacherAuth, path: '/teacher' })
    expect(await screen.findByText('No scripts assigned to you')).toBeInTheDocument()
  })

  it('lists bundle scripts by register number', async () => {
    vi.mocked(bundlesApi.get).mockResolvedValue({
      ...bundle({ status: 'assigned', progress: { total: 1, assigned: 1, in_progress: 0, submitted: 0 } }),
      exam_title: 'Synthetic exam', exam_code: 'X1',
      scripts: [{ submission_id: 's1', register_number: 'REG001', student_name: null, page_count: 4, submission_status: 'assigned', assignment_id: 'a1', assignment_status: 'assigned' }],
    })
    renderRoutes(routes, { auth: teacherAuth, path: '/teacher/bundles/b1' })
    expect(await screen.findByText('REG001')).toBeInTheDocument()
    expect(screen.getByText('Not started')).toBeInTheDocument()
    expect(screen.queryByText('Student')).not.toBeInTheDocument()
  })
})
