import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleCheck, CircleDashed, ExternalLink, FileText, Paperclip, Plus, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { examsApi, type ActiveScheme, type RubricItem, type Scheme } from '../../api/exams'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Badge, EmptyState, Spinner } from '../../components/ui/misc'
import { TextArea } from '../../components/ui/TextArea'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { formatCents, formatMarks, sumCents, toCents } from '../../lib/marks'
import { looksLikePdf, putToSignedUrl } from '../../lib/upload'
import { useExam } from './exam-context'

interface RubricRow extends Omit<RubricItem, 'keywords'> {
  keywords: string
}

function SchemeView({ scheme }: { scheme: Scheme }) {
  const exam = useExam()
  const toast = useToast()
  const openDocument = useMutation({
    mutationFn: () => examsApi.schemeDocumentUrl(exam.id, scheme.id),
    onSuccess: ({ url }) => window.open(url, '_blank', 'noopener,noreferrer'),
    onError: (err: ApiError) => toast.show(err.message, 'error'),
  })
  return (
    <div className="space-y-3 text-sm">
      {scheme.document_path && (
        <Button
          variant="secondary"
          size="sm"
          onClick={() => openDocument.mutate()}
          loading={openDocument.isPending}
          icon={<ExternalLink aria-hidden className="h-4 w-4" />}
        >
          Open scheme document
        </Button>
      )}
      {scheme.model_answer && (
        <div>
          <h4 className="font-medium text-slate-700">Model answer</h4>
          <p className="mt-1 whitespace-pre-wrap text-slate-800">{scheme.model_answer}</p>
        </div>
      )}
      {scheme.rubric.length > 0 && (
        <div>
          <h4 className="font-medium text-slate-700">Rubric</h4>
          <table className="mt-1 w-full text-left">
            <tbody className="divide-y divide-slate-100">
              {scheme.rubric.map((r) => (
                <tr key={r.id}>
                  <td className="py-1 pr-2 align-top font-mono text-xs text-slate-500">{r.id}</td>
                  <td className="py-1 pr-2">
                    {r.description}
                    {r.keywords.length > 0 && (
                      <span className="ml-1 text-xs text-slate-500">({r.keywords.join(', ')})</span>
                    )}
                  </td>
                  <td className="py-1 text-right tabular-nums">{formatMarks(r.marks)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {scheme.alternative_methods.length > 0 && (
        <div>
          <h4 className="font-medium text-slate-700">Accepted alternative methods</h4>
          <ul className="mt-1 list-disc pl-5">
            {scheme.alternative_methods.map((a) => (
              <li key={a.description}>{a.description}</li>
            ))}
          </ul>
        </div>
      )}
      {scheme.evaluator_notes && (
        <div>
          <h4 className="font-medium text-slate-700">Notes for evaluators</h4>
          <p className="mt-1 whitespace-pre-wrap">{scheme.evaluator_notes}</p>
        </div>
      )}
    </div>
  )
}

function NewVersionForm({
  question,
  base,
  onSaved,
  onCancel,
}: {
  question: ActiveScheme
  base: Scheme | null
  onSaved: () => void
  onCancel: () => void
}) {
  const exam = useExam()
  const [modelAnswer, setModelAnswer] = useState(base?.model_answer ?? '')
  const [notes, setNotes] = useState(base?.evaluator_notes ?? '')
  const [alternatives, setAlternatives] = useState(
    (base?.alternative_methods ?? []).map((a) => a.description).join('\n'),
  )
  const [rubric, setRubric] = useState<RubricRow[]>(
    (base?.rubric ?? []).map((r) => ({ ...r, keywords: r.keywords.join(', ') })),
  )
  const [error, setError] = useState<string | null>(null)
  const [document, setDocument] = useState<File | null>(null)
  const maxCents = toCents(question.max_marks) ?? 0
  const rubricCents = sumCents(rubric.map((r) => r.marks))

  const mutation = useMutation({
    mutationFn: async () => {
      let documentPath: string | null = null
      if (document) {
        const slot = await examsApi.schemeDocumentUpload(exam.id, {
          file_name: document.name,
          size_bytes: document.size,
        })
        await putToSignedUrl(slot.upload_url, document)
        documentPath = slot.document_path
      }
      return examsApi.createScheme(exam.id, question.exam_question_id, {
        document_path: documentPath,
        model_answer: modelAnswer.trim() || null,
        evaluator_notes: notes.trim() || null,
        alternative_methods: alternatives
          .split('\n')
          .map((s) => s.trim())
          .filter(Boolean)
          .map((description) => ({ description })),
        rubric: rubric.map((r) => ({
          id: r.id.trim(),
          description: r.description.trim(),
          marks: r.marks.trim(),
          keywords: r.keywords.split(',').map((k) => k.trim()).filter(Boolean),
        })),
      })
    },
    onSuccess: onSaved,
    onError: (err: Error) => setError(err.message),
  })

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    if (!modelAnswer.trim() && rubric.length === 0 && !notes.trim() && !document) {
      setError('Provide a model answer, rubric points, evaluator notes or a scheme document.')
      return
    }
    if (rubric.some((r) => !r.id.trim() || !r.description.trim() || (toCents(r.marks) ?? 0) <= 0)) {
      setError('Every rubric point needs an id, a description and marks greater than 0.')
      return
    }
    if (rubric.length > 0 && rubricCents !== maxCents) {
      setError(`Rubric points add up to ${formatCents(rubricCents)}, but the question is worth ${formatCents(maxCents)}.`)
      return
    }
    mutation.mutate()
  }

  const updateRow = (index: number, patch: Partial<RubricRow>) =>
    setRubric(rubric.map((r, i) => (i === index ? { ...r, ...patch } : r)))
  const cell =
    'rounded-md border-0 px-2 py-1.5 text-sm ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-indigo-600'

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {error && <Alert tone="error">{error}</Alert>}
      <TextArea label="Model answer" rows={4} maxLength={20000} value={modelAnswer} onChange={(e) => setModelAnswer(e.target.value)} />
      <div>
        <div className="flex items-center justify-between">
          <span className="text-sm font-medium text-slate-700">Rubric points</span>
          <span className={`text-xs ${rubric.length && rubricCents !== maxCents ? 'text-amber-700' : 'text-slate-500'}`}>
            {formatCents(rubricCents)} of {formatCents(maxCents)} marks
          </span>
        </div>
        {rubric.length > 0 && (
          <div className="mt-2 space-y-2">
            {rubric.map((r, i) => (
              <div key={i} className="flex flex-wrap items-center gap-2">
                <input aria-label={`Rubric ${i + 1} id`} className={`${cell} w-16`} value={r.id} maxLength={20} onChange={(e) => updateRow(i, { id: e.target.value })} />
                <input aria-label={`Rubric ${i + 1} description`} className={`${cell} min-w-48 flex-1`} placeholder="What earns these marks" value={r.description} maxLength={1000} onChange={(e) => updateRow(i, { description: e.target.value })} />
                <input aria-label={`Rubric ${i + 1} keywords`} className={`${cell} w-48`} placeholder="Keywords, comma separated" value={r.keywords} onChange={(e) => updateRow(i, { keywords: e.target.value })} />
                <input aria-label={`Rubric ${i + 1} marks`} className={`${cell} w-20 text-right`} inputMode="decimal" value={r.marks} onChange={(e) => updateRow(i, { marks: e.target.value })} />
                <button type="button" aria-label={`Remove rubric point ${i + 1}`} className="rounded p-1 text-slate-500 hover:bg-slate-100" onClick={() => setRubric(rubric.filter((_, j) => j !== i))}>
                  <Trash2 aria-hidden className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>
        )}
        <Button
          variant="ghost"
          size="sm"
          className="mt-1"
          icon={<Plus aria-hidden className="h-4 w-4" />}
          onClick={() => setRubric([...rubric, { id: `r${rubric.length + 1}`, description: '', marks: '', keywords: '' }])}
        >
          Add rubric point
        </Button>
      </div>
      <TextArea
        label="Accepted alternative methods"
        hint="One per line."
        rows={2}
        value={alternatives}
        onChange={(e) => setAlternatives(e.target.value)}
      />
      <TextArea label="Notes for evaluators" rows={2} maxLength={5000} value={notes} onChange={(e) => setNotes(e.target.value)} />
      <div>
        <span className="text-sm font-medium text-slate-700">Scheme document (optional PDF)</span>
        <label className="mt-1 flex cursor-pointer items-center gap-2 rounded-md border border-dashed border-slate-300 px-3 py-2 text-sm hover:bg-slate-50">
          <Paperclip aria-hidden className="h-4 w-4 text-slate-500" />
          <span>{document ? document.name : 'Attach the official answer key or scheme'}</span>
          <input
            type="file"
            accept="application/pdf,.pdf"
            className="sr-only"
            aria-label="Scheme document"
            onChange={async (e) => {
              const file = e.target.files?.[0] ?? null
              e.target.value = ''
              if (file && !(await looksLikePdf(file))) {
                setError('The scheme document must be a PDF.')
                return
              }
              setDocument(file)
            }}
          />
        </label>
      </div>
      <div className="flex justify-end gap-2">
        <Button variant="secondary" onClick={onCancel} disabled={mutation.isPending}>
          Cancel
        </Button>
        <Button type="submit" loading={mutation.isPending}>
          Save as version {(base?.version ?? 0) + 1}
        </Button>
      </div>
    </form>
  )
}

function QuestionSchemes({ question }: { question: ActiveScheme }) {
  const exam = useExam()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState(false)
  const versions = useQuery({
    queryKey: ['scheme-versions', exam.id, question.exam_question_id],
    queryFn: () => examsApi.schemeVersions(exam.id, question.exam_question_id),
  })
  const locked = exam.status === 'completed' || exam.status === 'archived'
  const active = versions.data?.find((v) => v.is_active) ?? null

  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-base font-semibold">
          Question {question.number} <span className="font-normal text-slate-500">· {formatMarks(question.max_marks)} marks</span>
        </h3>
        {!editing && !locked && (
          <Button size="sm" onClick={() => setEditing(true)} icon={<Plus aria-hidden className="h-4 w-4" />}>
            {active ? 'New version' : 'Add marking scheme'}
          </Button>
        )}
      </div>
      {editing ? (
        <NewVersionForm
          question={question}
          base={active}
          onCancel={() => setEditing(false)}
          onSaved={() => {
            setEditing(false)
            void queryClient.invalidateQueries({ queryKey: ['scheme-versions', exam.id, question.exam_question_id] })
            void queryClient.invalidateQueries({ queryKey: ['active-schemes', exam.id] })
            void queryClient.invalidateQueries({ queryKey: ['exam-structure', exam.id] })
            toast.show('Marking scheme saved.')
          }}
        />
      ) : versions.isPending ? (
        <Spinner />
      ) : versions.isError ? (
        <Alert tone="error">{(versions.error as ApiError).message}</Alert>
      ) : versions.data.length === 0 ? (
        <EmptyState icon={<FileText aria-hidden className="h-8 w-8" />} title="No marking scheme yet">
          Add a model answer and rubric points so evaluators and AI suggestions use the same criteria.
        </EmptyState>
      ) : (
        <div className="space-y-4">
          {versions.data.map((v) => (
            <details key={v.id} open={v.is_active} className="rounded-md p-3 ring-1 ring-slate-200">
              <summary className="cursor-pointer text-sm">
                <span className="font-medium">Version {v.version}</span>{' '}
                {v.is_active ? <Badge tone="success">Active</Badge> : <Badge>Superseded</Badge>}
                <span className="ml-2 text-xs text-slate-500">{formatDateTime(v.created_at)}</span>
              </summary>
              <div className="mt-3">
                <SchemeView scheme={v} />
              </div>
            </details>
          ))}
        </div>
      )}
    </div>
  )
}

export function SchemesTab() {
  const exam = useExam()
  const [selected, setSelected] = useState<string | null>(null)
  const query = useQuery({
    queryKey: ['active-schemes', exam.id],
    queryFn: () => examsApi.activeSchemes(exam.id),
  })
  if (query.isPending) return <Spinner label="Loading marking schemes…" />
  if (query.isError) return <Alert tone="error">{(query.error as ApiError).message}</Alert>
  const questions = query.data
  if (questions.length === 0) {
    return (
      <EmptyState icon={<FileText aria-hidden className="h-10 w-10" />} title="No questions yet">
        Add sections and questions first; marking schemes belong to individual questions and
        sub-questions.
      </EmptyState>
    )
  }
  const current = questions.find((q) => q.exam_question_id === selected) ?? questions[0]!
  const done = questions.filter((q) => q.scheme).length

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[16rem_1fr]">
      <nav aria-label="Questions" className="rounded-lg bg-white p-2 shadow-sm ring-1 ring-slate-200">
        <p className="px-2 py-1 text-xs text-slate-500">
          {done} of {questions.length} questions have a scheme
        </p>
        <ul>
          {questions.map((q) => (
            <li key={q.exam_question_id}>
              <button
                type="button"
                onClick={() => setSelected(q.exam_question_id)}
                aria-current={q.exam_question_id === current.exam_question_id ? 'true' : undefined}
                className={`flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left text-sm ${
                  q.exam_question_id === current.exam_question_id ? 'bg-indigo-50 text-indigo-700' : 'hover:bg-slate-50'
                }`}
              >
                <span className="flex items-center gap-2">
                  {q.scheme ? (
                    <CircleCheck aria-label="has scheme" className="h-4 w-4 text-emerald-600" />
                  ) : (
                    <CircleDashed aria-label="no scheme" className="h-4 w-4 text-slate-400" />
                  )}
                  Q{q.number}
                </span>
                <span className="tabular-nums text-slate-500">{formatMarks(q.max_marks)}</span>
              </button>
            </li>
          ))}
        </ul>
      </nav>
      <section className="rounded-lg bg-white p-5 shadow-sm ring-1 ring-slate-200">
        <QuestionSchemes key={current.exam_question_id} question={current} />
      </section>
    </div>
  )
}
