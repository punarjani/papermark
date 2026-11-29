import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { jobsApi, saveBlob } from '../../api/jobs'
import { evaluationApi, resultsApi, type ResultDetail, type ResultListItem } from '../../api/results'
import { ApiError } from '../../lib/api'
import { makeAuth, makeMe, renderPage, renderRoutes } from '../../test/utils'
import type { WorkspaceModel } from '../workspace/useWorkspace'
import { SubmitPanel } from '../workspace/SubmitPanel'
import { ReviewPanel } from './ResultReviewPage'
import { ResultsTab } from './ResultsTab'

vi.mock('../../api/results', () => ({
  evaluationApi: { validate: vi.fn(), submit: vi.fn(), reopenSession: vi.fn() },
  resultsApi: {
    list: vi.fn(), get: vi.fn(), correct: vi.fn(), approve: vi.fn(), withhold: vi.fn(), reopen: vi.fn(),
    approveBulk: vi.fn(),
  },
}))
vi.mock('../../api/jobs', () => ({
  jobsApi: { evaluatedPdfUrl: vi.fn(), regeneratePdf: vi.fn(), exportZip: vi.fn() },
  saveBlob: vi.fn(),
}))
vi.mock('../exams/exam-context', () => ({ useExam: () => ({ id: 'e1', code: 'SYN1', title: 'Synthetic exam' }) }))

const admin = makeAuth({ me: makeMe({ role: 'admin' }) })
const totals = { sections: [], overall: '7.50', max: '10.00' }

function model(overrides: Partial<WorkspaceModel> = {}): WorkspaceModel {
  return {
    flush: vi.fn(async () => {}), hasUnsaved: () => false, version: () => 7, saveState: 'saved',
    ...overrides,
  } as unknown as WorkspaceModel
}

describe('teacher submit', () => {
  beforeEach(() => vi.clearAllMocks())

  it('saves first, lists what is missing and does not submit', async () => {
    const user = userEvent.setup()
    vi.mocked(evaluationApi.validate).mockResolvedValue({
      ok: false, totals,
      problems: [{ question_id: 'q2a', number: '2a', issue: 'unmarked', message: 'Question 2a has no marks and is not marked as not attempted' }],
    })
    const m = model()
    renderPage(<SubmitPanel sessionId="s1" model={m} onSubmitted={() => {}} />)
    await user.click(screen.getByRole('button', { name: 'Check and submit' }))
    expect(m.flush).toHaveBeenCalled()
    expect(await screen.findByText(/Question 2a has no marks/)).toBeInTheDocument()
    expect(evaluationApi.submit).not.toHaveBeenCalled()
  })

  it('refuses while changes are unsaved', async () => {
    const user = userEvent.setup()
    renderPage(<SubmitPanel sessionId="s1" model={model({ hasUnsaved: () => true })} onSubmitted={() => {}} />)
    await user.click(screen.getByRole('button', { name: 'Check and submit' }))
    expect(await screen.findByText(/not saved yet/)).toBeInTheDocument()
    expect(evaluationApi.validate).not.toHaveBeenCalled()
  })

  it('confirms the total and submits with the current version', async () => {
    const user = userEvent.setup()
    vi.mocked(evaluationApi.validate).mockResolvedValue({ ok: true, problems: [], totals })
    vi.mocked(evaluationApi.submit).mockResolvedValue({
      session: {} as never, result_id: 'r1', totals,
    })
    const done = vi.fn()
    renderPage(<SubmitPanel sessionId="s1" model={model()} onSubmitted={done} />)
    await user.click(screen.getByRole('button', { name: 'Check and submit' }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('7.5 / 10')
    await user.click(within(dialog).getByRole('button', { name: 'Submit evaluation' }))
    await waitFor(() => expect(done).toHaveBeenCalled())
    expect(evaluationApi.submit).toHaveBeenCalledWith('s1', 7)
  })

  it('shows server-side completeness problems on submit', async () => {
    const user = userEvent.setup()
    vi.mocked(evaluationApi.validate).mockResolvedValue({ ok: true, problems: [], totals })
    vi.mocked(evaluationApi.submit).mockRejectedValue(
      new ApiError(422, 'SUBMIT_INCOMPLETE', '1 question', 'r', [{ field: 'q1', issue: 'unmarked', message: 'Question 1 has no marks' }]),
    )
    renderPage(<SubmitPanel sessionId="s1" model={model()} onSubmitted={() => {}} />)
    await user.click(screen.getByRole('button', { name: 'Check and submit' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Submit evaluation' }))
    expect(await screen.findByText('Question 1 has no marks')).toBeInTheDocument()
  })
})

function item(overrides: Partial<ResultListItem>): ResultListItem {
  return {
    id: 'r1', submission_id: 'sub1', register_number: 'SYN-001', student_name: 'Synthetic Student',
    teacher_id: 't1', teacher_name: 'Synthetic Teacher', session_id: 's1', session_status: 'submitted',
    status: 'pending_review', method: 'single_valuation', total: '7.50', max: '10.00', corrected: false,
    version: 1, submitted_at: '2026-11-29T10:00:00Z', approved_at: null, ...overrides,
  }
}

describe('results tab', () => {
  beforeEach(() => vi.clearAllMocks())

  it('lists results with status and approves in bulk after confirmation', async () => {
    const user = userEvent.setup()
    vi.mocked(resultsApi.list).mockResolvedValue({
      items: [item({}), item({ id: 'r2', register_number: 'SYN-002', status: 'approved', corrected: true })],
      counts: { pending_review: 1, approved: 1 },
    })
    vi.mocked(resultsApi.approveBulk).mockResolvedValue({ approved: 1, skipped: 0 })
    renderRoutes([{ path: '*', element: <ResultsTab /> }], { auth: admin })
    expect(await screen.findByText('SYN-001')).toBeInTheDocument()
    expect(screen.getByText('corrected')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Review SYN-002' })).toHaveAttribute('href', '/admin/results/r2')
    await user.click(screen.getByRole('button', { name: 'Approve all without corrections' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(resultsApi.approveBulk).toHaveBeenCalledWith('e1'))
    await user.click(screen.getByRole('button', { name: /Withheld/ }))
    await waitFor(() => expect(resultsApi.list).toHaveBeenLastCalledWith('e1', 'withheld'))
  })
})

function detail(overrides: Partial<ResultDetail> = {}): ResultDetail {
  return {
    id: 'r1', exam_id: 'e1', exam_title: 'Synthetic exam', marks_step: '0.50', submission_id: 'sub1',
    register_number: 'SYN-001', student_name: 'Synthetic Student', teacher_id: 't1', teacher_name: 'Synthetic Teacher',
    status: 'pending_review', method: 'single_valuation', total: '7.50', totals, version: 3, approved_by: null,
    approved_at: null, withheld_reason: null,
    session: { id: 's1', assignment_id: 'a1', submission_id: 'sub1', status: 'submitted', version: 9, last_page: 1, computed_total: '7.50', last_saved_at: null },
    marks: [
      {
        exam_question_id: 'q1', number: '1', max_marks: '4.00', awarded_marks: '3.50', not_attempted: false, source: 'manual',
        correction_reason: null, teacher_awarded: '3.50', teacher_not_attempted: false, teacher_comment: 'Good', updated_at: null,
      },
    ],
    history: [], file_url: 'https://x.test/f', file_url_expires_in: 300, pages: [], annotations: [], ...overrides,
  }
}

describe('review panel', () => {
  beforeEach(() => vi.clearAllMocks())

  it('requires a reason for every correction and sends it with the result version', async () => {
    const user = userEvent.setup()
    vi.mocked(resultsApi.correct).mockResolvedValue(detail({ total: '8.00', version: 4 }))
    renderPage(<ReviewPanel result={detail()} />, { auth: admin })
    const input = screen.getByLabelText('Final marks for 1')
    await user.clear(input)
    await user.type(input, '4')
    const save = screen.getByRole('button', { name: /Save corrections/ })
    expect(save).toBeDisabled()
    // Approving with unsaved corrections is blocked too.
    expect(screen.getByRole('button', { name: 'Approve final marks' })).toBeDisabled()
    await user.type(screen.getByLabelText('Reason for correcting 1'), 'Step 3 correct')
    expect(save).toBeEnabled()
    await user.click(save)
    await waitFor(() =>
      expect(resultsApi.correct).toHaveBeenCalledWith('r1', 3, [
        { exam_question_id: 'q1', awarded_marks: '4', not_attempted: false, correction_reason: 'Step 3 correct' },
      ]),
    )
  })

  it('rejects marks above the maximum before sending', async () => {
    const user = userEvent.setup()
    renderPage(<ReviewPanel result={detail()} />, { auth: admin })
    const input = screen.getByLabelText('Final marks for 1')
    await user.clear(input)
    await user.type(input, '5')
    await user.type(screen.getByLabelText('Reason for correcting 1'), 'x')
    expect(screen.getByText(/At most 4/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Save corrections/ })).toBeDisabled()
  })

  it('approves after confirmation and returns a valuation only with a reason', async () => {
    const user = userEvent.setup()
    vi.mocked(resultsApi.approve).mockResolvedValue(undefined)
    vi.mocked(evaluationApi.reopenSession).mockResolvedValue({} as never)
    renderPage(<ReviewPanel result={detail()} />, { auth: admin })
    await user.click(screen.getByRole('button', { name: 'Approve final marks' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(resultsApi.approve).toHaveBeenCalledWith('r1', 3))

    await user.click(screen.getByRole('button', { name: 'Return valuation to teacher' }))
    const dialog = await screen.findByRole('dialog')
    const confirm = within(dialog).getByRole('button', { name: 'Return to teacher' })
    expect(confirm).toBeDisabled()
    await user.type(within(dialog).getByLabelText(/Reason/), 'Page 4 not marked')
    await user.click(confirm)
    await waitFor(() => expect(evaluationApi.reopenSession).toHaveBeenCalledWith('s1', 'Page 4 not marked'))
  })

  it('is read-only once approved and offers reopening', () => {
    renderPage(<ReviewPanel result={detail({ status: 'approved', approved_at: '2026-11-29T12:00:00Z' })} />, { auth: admin })
    expect(screen.getByLabelText('Final marks for 1')).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Approve final marks' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Reopen result' })).toBeInTheDocument()
  })
})

describe('evaluated PDFs', () => {
  beforeEach(() => vi.clearAllMocks())

  it('opens the signed evaluated PDF and queues a regeneration', async () => {
    const user = userEvent.setup()
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    vi.mocked(jobsApi.evaluatedPdfUrl).mockResolvedValue({ url: 'https://storage.test/e.pdf', expires_in: 300, version: 2 })
    vi.mocked(jobsApi.regeneratePdf).mockResolvedValue({ status: 'queued' })
    renderPage(<ReviewPanel result={detail()} />, { auth: admin })
    await user.click(screen.getByRole('button', { name: 'Evaluated PDF' }))
    await waitFor(() => expect(open).toHaveBeenCalledWith('https://storage.test/e.pdf', '_blank', 'noopener,noreferrer'))
    await user.click(screen.getByRole('button', { name: 'Regenerate' }))
    await waitFor(() => expect(jobsApi.regeneratePdf).toHaveBeenCalledWith('sub1'))
  })

  it('downloads the approved evaluated PDFs as a ZIP', async () => {
    const user = userEvent.setup()
    vi.mocked(resultsApi.list).mockResolvedValue({ items: [item({ status: 'approved' })], counts: { approved: 1 } })
    const blob = new Blob(['PK'])
    vi.mocked(jobsApi.exportZip).mockResolvedValue(blob)
    renderRoutes([{ path: '*', element: <ResultsTab /> }], { auth: admin })
    await user.click(await screen.findByRole('button', { name: 'Download approved PDFs (ZIP)' }))
    await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(blob, 'SYN1-evaluated.zip'))
    expect(jobsApi.exportZip).toHaveBeenCalledWith('e1', true)
  })
})
