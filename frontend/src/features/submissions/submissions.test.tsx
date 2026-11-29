import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { examsApi, type Exam } from '../../api/exams'
import { submissionsApi, type Submission, type SubmissionDetail } from '../../api/submissions'
import { formatBytes, looksLikePdf, registerFromFileName, runLimited } from '../../lib/upload'
import { makeAuth, makeMe, renderRoutes } from '../../test/utils'
import { ExamLayout } from '../exams/ExamLayout'
import { SubmissionsTab } from './SubmissionsTab'

vi.mock('../../api/exams', () => ({ examsApi: { get: vi.fn(), transition: vi.fn() } }))
vi.mock('../../api/submissions', () => ({
  submissionsApi: {
    list: vi.fn(),
    get: vi.fn(),
    requestUploads: vi.fn(),
    finalize: vi.fn(),
    fileUrl: vi.fn(),
    update: vi.fn(),
    remove: vi.fn(),
  },
}))
vi.mock('../../lib/upload', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/upload')>()),
  putToSignedUrl: vi.fn(async (_url: string, _file: Blob, onProgress?: (p: number) => void) => {
    onProgress?.(1)
  }),
}))

const admin = makeAuth({ me: makeMe({ role: 'admin' }) })
const exam = {
  id: 'e1', code: 'X', title: 'Synthetic exam', course_code: 'C', course_name: 'Course',
  academic_year: '2026-27', semester: null, class_name: null, exam_date: null,
  duration_minutes: null, total_max_marks: '10.00', pass_marks: null, marks_step: '0.50',
  valuation_mode: 'single', ai_enabled: false, teacher_can_trigger_ai: false,
  status: 'published', instructions: null, created_by: null,
  created_at: '2026-11-29T00:00:00Z', updated_at: '2026-11-29T00:00:00Z',
} satisfies Exam

function submission(overrides: Partial<Submission> = {}): Submission {
  return {
    id: crypto.randomUUID(), exam_id: 'e1', register_number: 'REG001', student_name: 'Synthetic A',
    status: 'ready', source: 'bulk_upload', original_sha256: 'a'.repeat(64), file_size_bytes: 204800,
    page_count: 4, rejection_reason: null, final_total: null, uploaded_by: null,
    created_at: '2026-11-29T00:00:00Z', updated_at: '2026-11-29T00:00:00Z', duplicate_of: [],
    ...overrides,
  }
}

const routes = [
  {
    path: '/admin/exams/:examId',
    element: <ExamLayout />,
    children: [{ path: 'scripts', element: <SubmissionsTab /> }],
  },
]

function pdfFile(name: string, body = '%PDF-1.7 synthetic') {
  return new File([body], name, { type: 'application/pdf' })
}

beforeEach(() => {
  vi.mocked(examsApi.get).mockResolvedValue(exam)
  for (const fn of Object.values(submissionsApi)) vi.mocked(fn).mockReset()
})

describe('upload helpers', () => {
  it('derives register numbers from file names', () => {
    expect(registerFromFileName('21CS042 - Asha.pdf')).toBe('21CS042')
    expect(registerFromFileName('REG001.PDF')).toBe('REG001')
    expect(registerFromFileName('  .pdf')).toBe('')
  })

  it('checks PDF magic bytes', async () => {
    expect(await looksLikePdf(new Blob(['%PDF-1.4']))).toBe(true)
    expect(await looksLikePdf(new Blob(['\x89PNG']))).toBe(false)
  })

  it('formats sizes', () => {
    expect(formatBytes(204800)).toBe('200 KB')
    expect(formatBytes(5 * 1024 * 1024)).toBe('5.0 MB')
    expect(formatBytes(null)).toBe('—')
  })

  it('limits concurrency and keeps order', async () => {
    let running = 0
    let peak = 0
    const tasks = [30, 10, 20, 5, 15].map((ms, i) => async () => {
      running++
      peak = Math.max(peak, running)
      await new Promise((r) => setTimeout(r, ms))
      running--
      return i
    })
    expect(await runLimited(tasks, 2)).toEqual([0, 1, 2, 3, 4])
    expect(peak).toBe(2)
  })
})

describe('SubmissionsTab', () => {
  it('lists scripts with status, rejection reasons and duplicate warnings', async () => {
    vi.mocked(submissionsApi.list).mockResolvedValue({
      items: [
        submission(),
        submission({ register_number: 'REG002', status: 'rejected', page_count: null, rejection_reason: 'The PDF is password-protected or encrypted.' }),
        submission({ register_number: 'REG003', duplicate_of: ['x'] }),
      ],
      page: 1, page_size: 50, total: 3, counts: { ready: 2, rejected: 1 },
    })
    renderRoutes(routes, { auth: admin, path: '/admin/exams/e1/scripts' })
    expect(await screen.findByText('REG001')).toBeInTheDocument()
    expect(screen.getByText('3 scripts')).toBeInTheDocument()
    expect(screen.getByText('The PDF is password-protected or encrypted.')).toBeInTheDocument()
    expect(screen.getByText('Identical file uploaded 1 more time(s)')).toBeInTheDocument()
  })

  it('opens the original through a short-lived URL', async () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    const s = submission()
    vi.mocked(submissionsApi.list).mockResolvedValue({ items: [s], page: 1, page_size: 50, total: 1, counts: { ready: 1 } })
    vi.mocked(submissionsApi.fileUrl).mockResolvedValue({ url: 'https://storage.test/signed', expires_in: 300 })
    renderRoutes(routes, { auth: admin, path: '/admin/exams/e1/scripts' })
    await userEvent.click(await screen.findByRole('button', { name: 'Open the PDF of REG001' }))
    await waitFor(() => expect(open).toHaveBeenCalledWith('https://storage.test/signed', '_blank', 'noopener,noreferrer'))
    expect(submissionsApi.fileUrl).toHaveBeenCalledWith(s.id)
  })

  it('uploads, validates and reports per-file results', async () => {
    vi.mocked(submissionsApi.list).mockResolvedValue({ items: [], page: 1, page_size: 50, total: 0, counts: {} })
    vi.mocked(submissionsApi.requestUploads).mockResolvedValue({
      max_file_bytes: 41943040,
      items: [
        { index: 0, register_number: 'REG001', submission_id: 's1', upload_url: 'https://storage.test/u1', expires_at: null, error: null },
        { index: 1, register_number: 'REG002', submission_id: 's2', upload_url: 'https://storage.test/u2', expires_at: null, error: null },
      ],
    })
    vi.mocked(submissionsApi.finalize).mockImplementation(async (id) =>
      ({
        ...submission({ id }),
        status: id === 's1' ? 'ready' : 'rejected',
        rejection_reason: id === 's1' ? null : 'The PDF is damaged and cannot be opened.',
        pages: [],
      }) as SubmissionDetail,
    )
    renderRoutes(routes, { auth: admin, path: '/admin/exams/e1/scripts' })
    await userEvent.click(await screen.findByRole('button', { name: 'Upload scripts' }))
    const dialog = screen.getByRole('dialog', { name: 'Upload answer scripts' })
    await userEvent.upload(within(dialog).getByLabelText('Answer script files'), [
      pdfFile('REG001.pdf'),
      pdfFile('REG002.pdf'),
      pdfFile('notes.pdf', 'plain text, not a pdf'),
    ])
    expect(await within(dialog).findByText('The file is not a PDF.')).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Upload 2 file(s)' }))

    expect(await within(dialog).findByText('4 page(s)')).toBeInTheDocument()
    expect(within(dialog).getByText('The PDF is damaged and cannot be opened.')).toBeInTheDocument()
    expect(submissionsApi.requestUploads).toHaveBeenCalledWith('e1', [
      { register_number: 'REG001', student_name: null, file_name: 'REG001.pdf', size_bytes: 18 },
      { register_number: 'REG002', student_name: null, file_name: 'REG002.pdf', size_bytes: 18 },
    ])
    expect(await screen.findByText('1 script(s) uploaded and validated.')).toBeInTheDocument()
  })

  it('blocks duplicate register numbers before uploading', async () => {
    vi.mocked(submissionsApi.list).mockResolvedValue({ items: [], page: 1, page_size: 50, total: 0, counts: {} })
    renderRoutes(routes, { auth: admin, path: '/admin/exams/e1/scripts' })
    await userEvent.click(await screen.findByRole('button', { name: 'Upload scripts' }))
    const dialog = screen.getByRole('dialog', { name: 'Upload answer scripts' })
    await userEvent.upload(within(dialog).getByLabelText('Answer script files'), [
      pdfFile('REG9 a.pdf'),
      pdfFile('REG9 b.pdf'),
    ])
    expect(await within(dialog).findAllByText('Register number used twice.')).toHaveLength(2)
    expect(within(dialog).getByRole('button', { name: 'Upload 0 file(s)' })).toBeDisabled()
    await userEvent.clear(within(dialog).getByLabelText('Register number for REG9 b.pdf'))
    await userEvent.type(within(dialog).getByLabelText('Register number for REG9 b.pdf'), 'REG10')
    expect(within(dialog).getByRole('button', { name: 'Upload 2 file(s)' })).toBeEnabled()
  })
})
