import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { saveBlob } from '../../api/jobs'
import { reportsApi, type ExamSummary } from '../../api/reports'
import { BarChart } from '../../components/charts/BarChart'
import { makeAuth, makeMe, renderPage } from '../../test/utils'
import { ReportsTab } from './ReportsTab'

vi.mock('../../api/reports', () => ({
  reportsApi: { summary: vi.fn(), questions: vi.fn(), teachers: vi.fn(), ai: vi.fn(), marksFile: vi.fn() },
}))
vi.mock('../../api/jobs', () => ({ saveBlob: vi.fn() }))
vi.mock('../exams/exam-context', () => ({ useExam: () => ({ id: 'e1', code: 'SYN1', title: 'Synthetic exam' }) }))

const admin = makeAuth({ me: makeMe({ role: 'admin' }) })

const summary: ExamSummary = {
  exam_id: 'e1', title: 'Synthetic exam', max_marks: '10.00', pass_marks: '4.00', results: 3, approved: 1, count: 3,
  mean: '6.67', median: '6.00', highest: '8.50', lowest: '5.50', pass_count: 3, pass_rate: '100.00',
  distribution: [0, 0, 0, 0, 0, 2, 0, 0, 1, 0], sections: [],
}

describe('reports tab', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(reportsApi.summary).mockResolvedValue(summary)
    vi.mocked(reportsApi.questions).mockResolvedValue([
      { question_id: 'q1', number: '1', max_marks: '4.00', answered: 3, not_attempted: 0, unmarked: 0, mean: '3.67', median: '3.50',
        stdev: '0.24', mean_percent: '91.75', full_marks: 1, zero_marks: 0, distribution: [0, 0, 0, 0, 3] },
    ])
    vi.mocked(reportsApi.teachers).mockResolvedValue([
      { teacher_id: 't1', teacher_name: 'Synthetic Teacher', assigned: 3, in_progress: 0, submitted: 3, mean_minutes: '12.50',
        median_minutes: '11.00', mean_total: '6.50', corrected_scripts: 1, corrections: 1, ai_accepted: 2, ai_modified: 1, ai_rejected: 0 },
    ])
    vi.mocked(reportsApi.ai).mockResolvedValue({
      suggestions: 4, failed: 1, accepted: 2, modified: 1, rejected: 1, pending: 0, accept_rate: '50.00', compared: 4,
      mean_abs_diff: '0.50', exact_rate: '50.00', within_step_rate: '75.00', questions: [],
    })
  })

  it('shows totals, charts, tables and downloads marks', async () => {
    const user = userEvent.setup()
    const blob = new Blob(['x'])
    vi.mocked(reportsApi.marksFile).mockResolvedValue(blob)
    renderPage(<ReportsTab />, { auth: admin })
    expect(await screen.findByText('6.67')).toBeInTheDocument()
    expect(screen.getByText('100 %')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /Students per score band/ })).toBeInTheDocument()
    expect(await screen.findByText('Synthetic Teacher')).toBeInTheDocument()
    expect(screen.getByText('2 / 1 / 0')).toBeInTheDocument()
    expect(await screen.findByText('50 % / 75 %')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Marks (Excel)' }))
    await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(blob, 'SYN1-marks.xlsx'))
    expect(reportsApi.marksFile).toHaveBeenCalledWith('e1', 'xlsx', false)
    await user.click(screen.getByLabelText('Approved results only'))
    await waitFor(() => expect(reportsApi.summary).toHaveBeenLastCalledWith('e1', true))
  })
})

describe('bar chart', () => {
  it('has a tooltip on hover/focus and a table view', async () => {
    const user = userEvent.setup()
    renderPage(<BarChart title="Scripts" valueLabel="Count" data={[{ label: 'Ready', value: 3 }, { label: 'Approved', value: 1 }]} />)
    const mark = screen.getByRole('graphics-symbol', { name: 'Ready: 3' })
    mark.focus()
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Ready: 3')
    await user.click(screen.getByRole('button', { name: 'Show table' }))
    const table = screen.getByRole('table')
    expect(within(table).getByText('Approved')).toBeInTheDocument()
    expect(within(table).getByText('1')).toBeInTheDocument()
  })
})
