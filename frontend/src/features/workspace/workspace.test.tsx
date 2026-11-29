import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { Structure } from '../../api/exams'
import type { AnnotationBatch, MarkIn, MarksOut, SessionBundle } from '../../api/workspace'
import { renderPage } from '../../test/utils'
import { allLeaves, markError, previewTotals } from './marks-preview'
import type { PageViewProps } from './PageView'
import { memoryQueueStore } from './queue-store'
import type { SyncTransport } from './sync'
import { Workspace } from './WorkspacePage'

vi.mock('./pdf', () => ({
  fetchPdfBytes: vi.fn(async () => new Uint8Array([37, 80, 68, 70])),
  openPdf: vi.fn(async () => ({ doc: { numPages: 2 }, close: async () => {} })),
}))

// The real PageView draws with PDF.js and Fabric (canvas), which jsdom lacks. This stand-in
// exposes the same handler contract, so the workspace logic is tested end to end.
vi.mock('./page-viewport', () => ({
  pageViewport: (info: { width_pt: string; height_pt: string }, zoom: number) => ({
    width: Math.round(Number(info.width_pt) * zoom), height: Math.round(Number(info.height_pt) * zoom), rotation: 0,
  }),
}))
vi.mock('./PageView', () => ({
  PageView: ({ info, annotations, handlers, readOnly, tool, children }: PageViewProps) => (
    <div data-testid={`page-${info.page_number}`} data-count={annotations.length}>
      <button disabled={readOnly} onClick={() => handlers.onPlace(tool === 'text' ? 'text' : 'tick', 100, 50)}>
        stamp {info.page_number}
      </button>
      <button disabled={readOnly} onClick={() => handlers.onStroke('pen', [[10, 10], [60, 60]], 2)}>
        draw {info.page_number}
      </button>
      <button disabled={readOnly} onClick={() => annotations[0] && handlers.onErase(annotations[0].id)}>
        erase {info.page_number}
      </button>
      {children}
    </div>
  ),
}))

vi.mock('../../api/workspace', () => ({ workspaceApi: { setLastPage: vi.fn(async () => ({})) } }))

const Q1 = '00000000-0000-4000-8000-0000000000a1'
const Q2A = '00000000-0000-4000-8000-0000000000a2'
const Q2B = '00000000-0000-4000-8000-0000000000a3'
const Q3 = '00000000-0000-4000-8000-0000000000a4'
const Q4 = '00000000-0000-4000-8000-0000000000a5'

function q(id: string, number: string, max: string, children: Structure['sections'][0]['questions'] = []) {
  return { id, number, max_marks: max, display_order: 0, has_active_scheme: false, is_optional: false, children }
}

const structure: Structure = {
  exam_id: 'e1', status: 'evaluating', editable: false, total_max_marks: '20.00', sections_total: '20.00',
  problems: [], ready_to_publish: true,
  sections: [
    {
      id: 'sA', label: 'A', display_order: 0, choice_rule: 'best_n', required_answers: null, max_marks: '10.00',
      questions: [q(Q1, '1', '4.00'), q('q2', '2', '6.00', [q(Q2A, 'a', '3.00'), q(Q2B, 'b', '3.00')])],
    },
    {
      id: 'sB', label: 'B', display_order: 1, choice_rule: 'best_n', required_answers: 1, max_marks: '10.00',
      questions: [q(Q3, '3', '10.00'), q(Q4, '4', '10.00')],
    },
  ],
}

function marksOut(version: number): MarksOut {
  return { session_id: 's1', version, marks: [], totals: { sections: [], overall: '7.00', max: '20.00' }, unmarked_question_ids: [] }
}

function bundle(overrides: Partial<SessionBundle> = {}): SessionBundle {
  return {
    session: {
      id: 's1', assignment_id: 'as1', submission_id: 'sub1', status: 'in_progress', version: 1, last_page: 1,
      computed_total: null, last_saved_at: null,
    },
    file_url: 'https://storage.example.test/signed', file_url_expires_in: 300, register_number: 'SYN-001',
    exam_id: 'e1', exam_title: 'Synthetic exam', marks_step: '0.50',
    pages: [
      { page_number: 1, width_pt: '595', height_pt: '842', rotation: 0 },
      { page_number: 2, width_pt: '595', height_pt: '842', rotation: 0 },
    ],
    structure,
    marks: { ...marksOut(1), totals: { sections: [], overall: '0.00', max: '20.00' } },
    annotations: [],
    read_only: false,
    ...overrides,
  }
}

class Transport implements SyncTransport {
  version = 1
  batches: AnnotationBatch[] = []
  markBatches: MarkIn[][] = []
  putAnnotations = vi.fn(async (_s: string, _v: number, batch: AnnotationBatch) => {
    this.batches.push(batch)
    return { version: ++this.version }
  })
  putMarks = vi.fn(async (_s: string, _v: number, body: { batch_id: string; marks: MarkIn[] }) => {
    this.markBatches.push(body.marks)
    return marksOut(++this.version)
  })
}

const fast = { idleMs: 10, maxWaitMs: 50, retryBaseMs: 10, retryMaxMs: 20 }

function open(b = bundle(), transport = new Transport(), store = memoryQueueStore()) {
  renderPage(<Workspace bundle={b} onReload={() => {}} transport={transport} store={store} syncOptions={fast} />)
  return { transport, store }
}

describe('marks preview (mirrors backend engine)', () => {
  const m = (entries: Array<[string, string | null, boolean?]>) =>
    new Map(entries.map(([id, v, na]) => [id, { exam_question_id: id, awarded_marks: v, not_attempted: na ?? false }]))

  it('rolls up sub-questions, applies best-of-N and caps', () => {
    const t = previewTotals(structure, m([[Q1, '4'], [Q2A, '2.5'], [Q2B, '3'], [Q3, '6'], [Q4, '8']]))
    expect(t.sections[0]?.totalCents).toBe(950)
    expect(t.sections[1]?.totalCents).toBe(800)
    expect(t.sections[1]?.countedQuestionIds).toEqual([Q4])
    expect(t.overallCents).toBe(1750)
  })

  it('first-N counts the first attempted in paper order', () => {
    const s: Structure = { ...structure, sections: [{ ...structure.sections[1]!, choice_rule: 'first_n' }] }
    const t = previewTotals(s, m([[Q3, '2'], [Q4, '9']]))
    expect(t.sections[0]?.countedQuestionIds).toEqual([Q3])
    expect(t.overallCents).toBe(200)
  })

  it('lists unmarked leaves outside choice sections only', () => {
    const t = previewTotals(structure, m([[Q1, null, true]]))
    expect(t.unmarkedIds).toEqual([Q2A, Q2B])
    expect(allLeaves(structure).map((x) => x.id)).toEqual([Q1, Q2A, Q2B, Q3, Q4])
  })

  it('validates range, format and step', () => {
    expect(markError('', '4.00', '0.50')).toBeNull()
    expect(markError('3.', '4.00', '0.50')).toBeNull()
    expect(markError('4.5', '4.00', '0.50')).toMatch(/At most 4/)
    expect(markError('1.25', '4.00', '0.50')).toMatch(/steps of 0.5/)
    expect(markError('abc', '4.00', '0.50')).toMatch(/number/)
    expect(markError('3.5', '4.00', '0.50')).toBeNull()
  })
})

describe('evaluation workspace', () => {
  beforeEach(() => vi.clearAllMocks())

  it('saves question marks with a live preview total and rejects invalid entries', async () => {
    const user = userEvent.setup()
    const { transport } = open()
    await user.type(screen.getByLabelText('Q1'), '3.5')
    expect(screen.getByTestId('preview-total')).toHaveTextContent('3.5')
    await user.type(screen.getByLabelText('Q2 a'), '9')
    expect(screen.getByRole('alert')).toHaveTextContent('At most 3')
    await waitFor(() => expect(transport.putMarks).toHaveBeenCalled())
    await waitFor(() => expect(screen.getByTestId('saved-total')).toHaveTextContent('7 / 20'))
    const sent = transport.markBatches.flat()
    expect(sent.findLast((x) => x.exam_question_id === Q1)?.awarded_marks).toBe('3.5')
    expect(sent.some((x) => x.exam_question_id === Q2A)).toBe(false)
    expect(screen.getByRole('status')).toHaveTextContent('All changes saved')
  })

  it('adds, undoes and redoes annotations and syncs each change by client id', async () => {
    const user = userEvent.setup()
    const { transport } = open()
    await user.click(screen.getByText('stamp 1'))
    await user.click(screen.getByText('draw 1'))
    expect(screen.getByTestId('page-1')).toHaveAttribute('data-count', '2')
    // Edits more than idleMs apart are sent in separate batches (by design), so on a slow
    // machine the tick can reach the server before the pen stroke. Wait until both have
    // arrived instead of reading the batches as soon as the first one lands.
    await waitFor(() => expect(transport.batches.flatMap((b) => b.upserts)).toHaveLength(2))
    const added = transport.batches.flatMap((b) => b.upserts)
    expect(added.map((a) => a.type).sort()).toEqual(['pen', 'tick'])
    const tick = added.find((a) => a.type === 'tick')!
    // 100 px of a 595 px-wide page → normalized x.
    expect(tick.type === 'tick' && tick.data.x).toBeCloseTo(100 / 595, 4)

    await user.click(screen.getByRole('button', { name: /^Undo/ }))
    expect(screen.getByTestId('page-1')).toHaveAttribute('data-count', '1')
    await waitFor(() => expect(transport.batches.at(-1)?.deletes.length).toBe(1))
    await user.click(screen.getByRole('button', { name: /^Redo/ }))
    expect(screen.getByTestId('page-1')).toHaveAttribute('data-count', '2')
    await waitFor(() => expect(transport.batches.at(-1)?.upserts.length).toBe(1))
    await user.click(screen.getByText('erase 1'))
    expect(screen.getByTestId('page-1')).toHaveAttribute('data-count', '1')
  })

  it('creates a text comment from the text tool', async () => {
    const user = userEvent.setup()
    const { transport } = open()
    await user.click(screen.getByRole('button', { name: 'Text comment (C)' }))
    await user.click(screen.getByText('stamp 1'))
    await user.type(screen.getByLabelText('Comment text'), 'Show the working{Enter}')
    await waitFor(() => expect(transport.batches.length).toBeGreaterThan(0))
    const text = transport.batches[0]?.upserts[0]
    expect(text?.type).toBe('text')
    expect(text?.type === 'text' && text.data.text).toBe('Show the working')
  })

  it('re-applies and re-sends changes left in the offline queue', async () => {
    const store = memoryQueueStore()
    const pending = {
      id: '00000000-0000-4000-8000-00000000c0de', page_number: 2, z_index: 1, type: 'tick' as const,
      data: { x: 0.5, y: 0.5, size: 0.035, color: '#d32f2f' },
    }
    await store.save({
      sessionId: 's1', inFlight: null, upserts: { [pending.id]: pending }, deletes: [],
      marks: { [Q1]: { exam_question_id: Q1, awarded_marks: '2', not_attempted: false } }, updatedAt: 1,
    })
    const { transport } = open(bundle(), new Transport(), store)
    await waitFor(() => expect(screen.getByTestId('page-2')).toHaveAttribute('data-count', '1'))
    await waitFor(() => expect(transport.batches[0]?.upserts[0]?.id).toBe(pending.id))
    await waitFor(() => expect(transport.markBatches[0]?.[0]?.awarded_marks).toBe('2'))
    await waitFor(async () => expect(await store.load('s1')).toBeNull())
    expect(screen.getByLabelText('Q1')).toHaveValue('2')
  })

  it('is read-only for a submitted session', () => {
    const b = bundle({ read_only: true, session: { ...bundle().session, status: 'submitted' } })
    open(b)
    expect(screen.getByText('Read-only')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Pen (P)' })).toBeDisabled()
    expect(screen.getByLabelText('Q1')).toBeDisabled()
    expect(screen.getByText('stamp 1')).toBeDisabled()
  })

  it('shows the conflict banner when another device saved first', async () => {
    const transport = new Transport()
    const { ApiError } = await import('../../lib/api')
    transport.putAnnotations.mockRejectedValueOnce(new ApiError(409, 'VERSION_CONFLICT', 'Saved elsewhere', 'r'))
    const user = userEvent.setup()
    open(bundle(), transport)
    await user.click(screen.getByText('stamp 1'))
    expect(await screen.findByRole('button', { name: /Discard my unsaved changes/ })).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('Saved elsewhere')
  })
})
