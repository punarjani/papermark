import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { aiApi, type AIServerStatus, type AISuggestion } from '../../api/ai'
import { examsApi, type Exam, type Structure } from '../../api/exams'
import type { MarksOut } from '../../api/workspace'
import { makeAuth, makeMe, renderPage } from '../../test/utils'
import { AISuggestionsPanel } from '../workspace/AISuggestionsPanel'
import type { WorkspaceModel } from '../workspace/useWorkspace'
import { AISettingsPage } from './AISettingsPage'
import { ExamAIPanel } from './ExamAIPanel'

vi.mock('../../api/ai', () => ({
  aiApi: {
    list: vi.fn(), request: vi.fn(), requestBulk: vi.fn(), accept: vi.fn(), modify: vi.fn(), reject: vi.fn(),
    status: vi.fn(), saveSettings: vi.fn(),
  },
}))
vi.mock('../../api/exams', () => ({ examsApi: { update: vi.fn() } }))

const admin = makeAuth({ me: makeMe({ role: 'admin' }) })

const structure = {
  exam_id: 'e1', status: 'evaluating', editable: false, total_max_marks: '10.00', sections_total: '10.00', problems: [],
  ready_to_publish: true,
  sections: [{
    id: 's', label: 'A', display_order: 0, choice_rule: 'best_n', required_answers: null, max_marks: '10.00',
    questions: [
      { id: 'q1', number: '1', max_marks: '4.00', display_order: 0, has_active_scheme: true, is_optional: false, children: [] },
      { id: 'q2', number: '2', max_marks: '6.00', display_order: 1, has_active_scheme: true, is_optional: false, children: [] },
    ],
  }],
} as unknown as Structure

function suggestion(overrides: Partial<AISuggestion>): AISuggestion {
  return {
    id: 'a1', submission_id: 'sub1', exam_question_id: 'q1', status: 'completed', provider: 'ollama', model: 'm',
    prompt_version: 'grade-v1', transcription: 'F = ma', suggested_marks: '3.50', max_marks: '4.00', confidence: '0.82',
    explanation: 'Law stated; arithmetic slip.', step_analysis: [{ rubric_id: 'R1', awarded: 2, reason: 'stated' }],
    alternative_method: false, flags: ['uncertain_mapping'], regions: [{ page: 2, bbox: [0, 0.1, 1, 0.5] }], error: null,
    decision: 'pending', decided_by: null, decided_at: null, created_at: '2026-11-29T10:00:00Z', ...overrides,
  }
}

function model(): WorkspaceModel {
  return {
    flush: vi.fn(async () => {}), hasUnsaved: () => false, version: () => 12,
    adoptServerMarks: vi.fn(() => true),
  } as unknown as WorkspaceModel
}

const marksOut = { session_id: 's1', version: 13, marks: [], totals: { sections: [], overall: '3.50', max: '10.00' }, unmarked_question_ids: [] } satisfies MarksOut

function panel(m = model(), onHighlight = vi.fn()) {
  renderPage(
    <AISuggestionsPanel submissionId="sub1" structure={structure} step="0.50" canRequest readOnly={false} model={m} onHighlight={onHighlight} />,
  )
  return { m, onHighlight }
}

describe('AI suggestions panel', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows suggestions with flags and only records marks on accept', async () => {
    const user = userEvent.setup()
    vi.mocked(aiApi.list).mockResolvedValue([
      suggestion({}),
      suggestion({ id: 'a2', exam_question_id: 'q2', status: 'failed', suggested_marks: null, error: 'no answer found', regions: null, flags: [] }),
    ])
    vi.mocked(aiApi.accept).mockResolvedValue(marksOut)
    const { m, onHighlight } = panel()
    const card = await screen.findByTestId('ai-1')
    expect(card).toHaveTextContent('3.5 / 4')
    expect(card).toHaveTextContent('82% sure')
    expect(card).toHaveTextContent('Answer location uncertain')
    expect(screen.getByTestId('ai-2')).toHaveTextContent('No suggestion')
    expect(within(screen.getByTestId('ai-2')).queryByRole('button', { name: 'Accept' })).toBeNull()
    expect(screen.getByText(/you decide every mark/)).toBeInTheDocument()

    await user.click(within(card).getByRole('button', { name: 'Show on script' }))
    expect(onHighlight).toHaveBeenCalledWith([{ page: 2, bbox: [0, 0.1, 1, 0.5] }])

    await user.click(within(card).getByRole('button', { name: 'Accept' }))
    await waitFor(() => expect(aiApi.accept).toHaveBeenCalledWith('a1', 12, expect.any(String)))
    expect(m.flush).toHaveBeenCalled()
    expect(m.adoptServerMarks).toHaveBeenCalledWith(marksOut)
  })

  it('modifies with validation and rejects without a mark', async () => {
    const user = userEvent.setup()
    vi.mocked(aiApi.list).mockResolvedValue([suggestion({})])
    vi.mocked(aiApi.modify).mockResolvedValue(marksOut)
    vi.mocked(aiApi.reject).mockResolvedValue(undefined)
    panel()
    const card = await screen.findByTestId('ai-1')
    await user.click(within(card).getByRole('button', { name: 'Modify' }))
    const input = within(card).getByLabelText('Your marks for Q1')
    await user.clear(input)
    await user.type(input, '4.5')
    expect(within(card).getByText(/At most 4/)).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: 'Save' })).toBeDisabled()
    await user.clear(input)
    await user.type(input, '3')
    await user.click(within(card).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(aiApi.modify).toHaveBeenCalledWith('a1', 12, expect.any(String), '3'))
  })

  it('rejects and requests suggestions', async () => {
    const user = userEvent.setup()
    vi.mocked(aiApi.list).mockResolvedValue([suggestion({})])
    vi.mocked(aiApi.reject).mockResolvedValue(undefined)
    vi.mocked(aiApi.request).mockResolvedValue({ queued: true, job_id: 'j1' })
    panel()
    const card = await screen.findByTestId('ai-1')
    await user.click(within(card).getByRole('button', { name: 'Reject' }))
    await waitFor(() => expect(aiApi.reject).toHaveBeenCalledWith('a1'))
    expect(aiApi.accept).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Request' }))
    await waitFor(() => expect(aiApi.request).toHaveBeenCalledWith('sub1'))
  })
})

const status: AIServerStatus = {
  provider: 'ollama', configured: true, allowed: true, reachable: true, circuit_open: false, queued_jobs: 2, ocr: false,
  vision_model: 'qwen2.5vl:7b', text_model: 'qwen2.5vl:7b', hosted_approval_recorded: false,
  settings: { allowed_providers: ['ollama', 'institution'], hosted_approval: null },
}

describe('AI settings', () => {
  beforeEach(() => vi.clearAllMocks())

  it('requires the full approval record before allowing hosted processing', async () => {
    const user = userEvent.setup()
    vi.mocked(aiApi.status).mockResolvedValue(status)
    vi.mocked(aiApi.saveSettings).mockResolvedValue(status.settings)
    renderPage(<AISettingsPage />, { auth: admin })
    expect(await screen.findByText('qwen2.5vl:7b / qwen2.5vl:7b')).toBeInTheDocument()
    await user.click(screen.getByLabelText(/Hosted service/))
    const save = screen.getByRole('button', { name: 'Save' })
    expect(save).toBeDisabled()
    await user.type(screen.getByLabelText('Approved by'), 'Synthetic Principal')
    await user.type(screen.getByLabelText('Approval date'), '2026-11-01')
    await user.type(screen.getByLabelText('Reference'), 'GB-2026-14')
    await user.type(screen.getByLabelText('Service provider'), 'Example AI')
    expect(save).toBeDisabled()
    await user.click(screen.getByLabelText(/excludes training/))
    await user.click(save)
    await waitFor(() =>
      expect(aiApi.saveSettings).toHaveBeenCalledWith({
        allowed_providers: ['ollama', 'institution', 'hosted'],
        hosted_approval: {
          approver: 'Synthetic Principal', approved_on: '2026-11-01', reference: 'GB-2026-14', provider: 'Example AI',
          no_training_no_retention: true,
        },
      }),
    )
  })
})

describe('exam AI panel', () => {
  beforeEach(() => vi.clearAllMocks())

  it('enables AI for the exam and requests it for all scripts', async () => {
    const user = userEvent.setup()
    vi.mocked(examsApi.update).mockResolvedValue({} as Exam)
    vi.mocked(aiApi.requestBulk).mockResolvedValue({ queued: 3, skipped: 0 })
    const exam = { id: 'e1', status: 'evaluating', ai_enabled: false, teacher_can_trigger_ai: false } as Exam
    renderPage(<ExamAIPanel exam={exam} />, { auth: admin })
    expect(screen.getByRole('button', { name: 'Request AI for all scripts' })).toBeDisabled()
    expect(screen.getByLabelText(/Teachers may request/)).toBeDisabled()
    await user.click(screen.getByLabelText(/Enable AI suggestions/))
    await waitFor(() => expect(examsApi.update).toHaveBeenCalledWith('e1', { ai_enabled: true }))
  })
})
