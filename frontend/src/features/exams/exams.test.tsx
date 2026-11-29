import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { examsApi, type ActiveScheme, type Exam, type Structure } from '../../api/exams'
import { ApiError } from '../../lib/api'
import { makeAuth, makeMe, renderRoutes } from '../../test/utils'
import { ExamDetailsTab } from './ExamDetailsTab'
import { ExamLayout } from './ExamLayout'
import { ExamsPage } from './ExamsPage'
import { SchemesTab } from './SchemesTab'
import { StructureTab } from './StructureTab'

vi.mock('../../api/exams', () => ({
  examsApi: {
    list: vi.fn(),
    get: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    transition: vi.fn(),
    structure: vi.fn(),
    saveStructure: vi.fn(),
    schemeVersions: vi.fn(),
    createScheme: vi.fn(),
    activeSchemes: vi.fn(),
  },
}))

const admin = makeAuth({ me: makeMe({ role: 'admin' }) })

function exam(overrides: Partial<Exam> = {}): Exam {
  return {
    id: 'e1',
    code: 'CS301-ESE',
    title: 'Data Structures',
    course_code: 'CS301',
    course_name: 'Data Structures',
    academic_year: '2026-27',
    semester: 'S5',
    class_name: null,
    exam_date: '2026-12-15',
    duration_minutes: 180,
    total_max_marks: '30.00',
    pass_marks: null,
    marks_step: '0.50',
    valuation_mode: 'single',
    ai_enabled: false,
    teacher_can_trigger_ai: false,
    status: 'draft',
    instructions: null,
    created_by: null,
    created_at: '2026-11-29T00:00:00Z',
    updated_at: '2026-11-29T00:00:00Z',
    ...overrides,
  }
}

function structure(overrides: Partial<Structure> = {}): Structure {
  return {
    exam_id: 'e1',
    status: 'draft',
    editable: true,
    total_max_marks: '30.00',
    sections_total: '10.00',
    sections: [
      {
        id: 's1',
        label: 'A',
        title: null,
        required_answers: null,
        choice_rule: 'best_n',
        max_marks: '10.00',
        display_order: 0,
        questions: [
          { id: 'q1', number: '1', question_text: null, max_marks: '10.00', is_optional: false, display_order: 0, has_active_scheme: false, children: [] },
        ],
      },
    ],
    problems: [{ path: 'total_max_marks', message: 'Sections add up to 10.00, but the exam total is 30.00' }],
    ready_to_publish: false,
    ...overrides,
  }
}

const examRoutes = [
  {
    path: '/admin/exams/:examId',
    element: <ExamLayout />,
    children: [
      { index: true, element: <ExamDetailsTab /> },
      { path: 'structure', element: <StructureTab /> },
      { path: 'schemes', element: <SchemesTab /> },
    ],
  },
  { path: '/admin/exams', element: <ExamsPage /> },
]

beforeEach(() => {
  for (const fn of Object.values(examsApi)) vi.mocked(fn).mockReset()
})

describe('ExamsPage', () => {
  it('lists exams', async () => {
    vi.mocked(examsApi.list).mockResolvedValue({ items: [exam()], page: 1, page_size: 25, total: 1 })
    renderRoutes(examRoutes, { auth: admin, path: '/admin/exams' })
    expect(await screen.findByRole('link', { name: 'Data Structures' })).toHaveAttribute('href', '/admin/exams/e1')
    const row = screen.getByRole('link', { name: 'Data Structures' }).closest('tr')!
    expect(within(row).getByText('Draft')).toBeInTheDocument()
    expect(within(row).getByText('30')).toBeInTheDocument()
  })

  it('validates and creates a draft, then opens its questions', async () => {
    vi.mocked(examsApi.list).mockResolvedValue({ items: [], page: 1, page_size: 25, total: 0 })
    vi.mocked(examsApi.create).mockResolvedValue(exam({ id: 'new1' }))
    vi.mocked(examsApi.get).mockResolvedValue(exam({ id: 'new1' }))
    vi.mocked(examsApi.structure).mockResolvedValue(structure({ sections: [], problems: [] }))
    const { router } = renderRoutes(examRoutes, { auth: admin, path: '/admin/exams' })
    await userEvent.click(await screen.findByRole('button', { name: 'Create the first exam' }))
    const dialog = screen.getByRole('dialog', { name: 'New exam' })
    const year = within(dialog).getByLabelText(/Academic year/)
    await userEvent.clear(year)
    await userEvent.type(year, '2026-28')
    await userEvent.type(within(dialog).getByLabelText(/Maximum marks/), '30.3')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create draft' }))
    expect(within(dialog).getByText('Use consecutive years, e.g. 2026-27.')).toBeInTheDocument()
    expect(within(dialog).getByText('Must be a multiple of the marking step 0.5.')).toBeInTheDocument()
    expect(examsApi.create).not.toHaveBeenCalled()

    await userEvent.clear(year)
    await userEvent.type(year, '2026-27')
    await userEvent.clear(within(dialog).getByLabelText(/Maximum marks/))
    await userEvent.type(within(dialog).getByLabelText(/Maximum marks/), '30')
    for (const [label, value] of [
      [/Exam code/, 'CS301-ESE'],
      [/^Title/, 'Data Structures'],
      [/Course code/, 'CS301'],
      [/Course name/, 'Data Structures'],
    ] as const) {
      await userEvent.type(within(dialog).getByLabelText(label), value)
    }
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create draft' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/admin/exams/new1/structure'))
    expect(examsApi.create).toHaveBeenCalledWith(
      expect.objectContaining({ code: 'CS301-ESE', academic_year: '2026-27', total_max_marks: '30' }),
    )
  })
})

describe('Exam lifecycle', () => {
  it('shows why publishing was refused', async () => {
    vi.mocked(examsApi.get).mockResolvedValue(exam())
    vi.mocked(examsApi.transition).mockRejectedValue(
      new ApiError(409, 'INVALID_STATE', 'The exam is not ready to publish', 'r', [
        { field: 'total_max_marks', message: 'Sections add up to 10.00, but the exam total is 30.00' },
      ]),
    )
    renderRoutes(examRoutes, { auth: admin, path: '/admin/exams/e1' })
    await userEvent.click(await screen.findByRole('button', { name: 'Publish' }))
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Publish' }))
    expect(await screen.findByText('Sections add up to 10.00, but the exam total is 30.00')).toBeInTheDocument()
    expect(examsApi.transition).toHaveBeenCalledWith('e1', 'publish')
  })

  it('offers only the actions valid for the status', async () => {
    vi.mocked(examsApi.get).mockResolvedValue(exam({ status: 'evaluating' }))
    renderRoutes(examRoutes, { auth: admin, path: '/admin/exams/e1' })
    expect(await screen.findByText('Evaluating')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Publish' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Archive' })).not.toBeInTheDocument()
  })
})

describe('StructureTab', () => {
  it('edits, validates live and saves the whole tree', async () => {
    vi.mocked(examsApi.get).mockResolvedValue(exam())
    vi.mocked(examsApi.structure).mockResolvedValue(structure())
    vi.mocked(examsApi.saveStructure).mockImplementation(async () =>
      structure({ ready_to_publish: true, problems: [] }),
    )
    renderRoutes(examRoutes, { auth: admin, path: '/admin/exams/e1/structure' })
    expect(await screen.findByText(/Sections add up to 10, but the exam total is 30/)).toBeInTheDocument()

    // Add a sub-question whose marks do not add up: saving is blocked with a message.
    await userEvent.click(screen.getByRole('button', { name: 'Add sub-question to 1' }))
    const marks = screen.getAllByLabelText(/maximum marks/)
    await userEvent.type(marks[1]!, '4')
    expect(await screen.findByText('Sub-questions add up to 4, but the question is worth 10.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save questions' })).toBeDisabled()

    await userEvent.clear(marks[1]!)
    await userEvent.type(marks[1]!, '10')
    await userEvent.click(screen.getByRole('button', { name: 'Save questions' }))
    await waitFor(() => expect(examsApi.saveStructure).toHaveBeenCalled())
    const [, payload] = vi.mocked(examsApi.saveStructure).mock.calls[0]!
    expect(payload[0]).toMatchObject({ id: 's1', label: 'A', max_marks: '10.00' })
    expect(payload[0]!.questions[0]).toMatchObject({ id: 'q1', number: '1' })
    expect(payload[0]!.questions[0]!.children).toEqual([
      expect.objectContaining({ number: '1a', max_marks: '10' }),
    ])
  })

  it('is read-only after publishing', async () => {
    vi.mocked(examsApi.get).mockResolvedValue(exam({ status: 'published' }))
    vi.mocked(examsApi.structure).mockResolvedValue(structure({ editable: false, status: 'published' }))
    renderRoutes(examRoutes, { auth: admin, path: '/admin/exams/e1/structure' })
    expect(await screen.findByText(/The questions are locked/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save questions' })).not.toBeInTheDocument()
    expect(screen.getAllByLabelText(/maximum marks/)[0]).toBeDisabled()
  })
})

describe('SchemesTab', () => {
  const question: ActiveScheme = { exam_question_id: 'q1', number: '1', max_marks: '5.00', scheme: null }

  it('requires rubric points to add up to the question maximum', async () => {
    vi.mocked(examsApi.get).mockResolvedValue(exam())
    vi.mocked(examsApi.activeSchemes).mockResolvedValue([question])
    vi.mocked(examsApi.schemeVersions).mockResolvedValue([])
    vi.mocked(examsApi.createScheme).mockImplementation(async () => ({
      id: 'v1', exam_question_id: 'q1', version: 1, model_answer: null, rubric: [],
      alternative_methods: [], evaluator_notes: null, document_path: null, is_active: true,
      created_by: null, created_at: '2026-11-29T00:00:00Z',
    }))
    renderRoutes(examRoutes, { auth: admin, path: '/admin/exams/e1/schemes' })
    await userEvent.click(await screen.findByRole('button', { name: 'Add marking scheme' }))
    await userEvent.click(screen.getByRole('button', { name: 'Add rubric point' }))
    await userEvent.type(screen.getByLabelText('Rubric 1 description'), 'Defines a stack')
    await userEvent.type(screen.getByLabelText('Rubric 1 marks'), '3')
    await userEvent.click(screen.getByRole('button', { name: 'Save as version 1' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Rubric points add up to 3, but the question is worth 5.')
    expect(examsApi.createScheme).not.toHaveBeenCalled()

    await userEvent.clear(screen.getByLabelText('Rubric 1 marks'))
    await userEvent.type(screen.getByLabelText('Rubric 1 marks'), '5')
    await userEvent.type(screen.getByLabelText('Rubric 1 keywords'), 'LIFO, push')
    await userEvent.click(screen.getByRole('button', { name: 'Save as version 1' }))
    await waitFor(() =>
      expect(examsApi.createScheme).toHaveBeenCalledWith('e1', 'q1', {
        document_path: null,
        model_answer: null,
        evaluator_notes: null,
        alternative_methods: [],
        rubric: [{ id: 'r1', description: 'Defines a stack', marks: '5', keywords: ['LIFO', 'push'] }],
      }),
    )
  })
})
