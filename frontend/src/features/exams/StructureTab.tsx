import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowUp, CornerDownRight, ListPlus, Plus, Save, Trash2, Undo2 } from 'lucide-react'
import { useEffect, useMemo, useState, type ReactNode } from 'react'

import { examsApi, type Structure } from '../../api/exams'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { EmptyState, Spinner } from '../../components/ui/misc'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatCents, formatMarks, toCents } from '../../lib/marks'
import { useExam } from './exam-context'
import {
  checkStructure,
  emptyQuestion,
  emptySection,
  fromStructure,
  mapQuestions,
  MAX_DEPTH,
  moveItem,
  nextNumber,
  toPayload,
  type EditorQuestion,
  type EditorSection,
} from './structure-model'

const input =
  'rounded-md border-0 px-2 py-1.5 text-sm ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-indigo-600 disabled:bg-slate-50'

function IconButton({
  label,
  onClick,
  disabled,
  children,
}: {
  label: string
  onClick: () => void
  disabled?: boolean
  children: ReactNode
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      title={label}
      className="rounded p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-800 disabled:opacity-30"
    >
      {children}
    </button>
  )
}

function Errors({ messages }: { messages?: string[] }) {
  if (!messages?.length) return null
  return (
    <ul className="mt-1 text-xs text-red-700">
      {messages.map((m) => (
        <li key={m}>{m}</li>
      ))}
    </ul>
  )
}

interface QuestionListProps {
  questions: EditorQuestion[]
  depth: number
  parentNumber?: string
  errors: Record<string, string[]>
  readOnly: boolean
  onChange: (questions: EditorQuestion[]) => void
}

function QuestionList({ questions, depth, parentNumber, errors, readOnly, onChange }: QuestionListProps) {
  const update = (key: string, patch: Partial<EditorQuestion>) =>
    onChange(questions.map((q) => (q.key === key ? { ...q, ...patch } : q)))

  return (
    <ul className={depth > 1 ? 'ml-6 border-l border-slate-200 pl-3' : ''}>
      {questions.map((q, index) => {
        const childSum = q.children.reduce((t, c) => t + (toCents(c.max_marks) ?? 0), 0)
        return (
          <li key={q.key} className="py-2">
            <div className="flex flex-wrap items-start gap-2">
              {depth > 1 && <CornerDownRight aria-hidden className="mt-2 h-4 w-4 text-slate-400" />}
              <input
                aria-label="Question number"
                className={`${input} w-20`}
                value={q.number}
                maxLength={20}
                disabled={readOnly}
                onChange={(e) => update(q.key, { number: e.target.value })}
              />
              <input
                aria-label={`Question ${q.number || ''} text`}
                className={`${input} min-w-48 flex-1`}
                placeholder="Question text (optional)"
                value={q.question_text}
                maxLength={5000}
                disabled={readOnly}
                onChange={(e) => update(q.key, { question_text: e.target.value })}
              />
              <input
                aria-label={`Question ${q.number || ''} maximum marks`}
                className={`${input} w-24 text-right`}
                placeholder="Marks"
                inputMode="decimal"
                value={q.max_marks}
                disabled={readOnly}
                onChange={(e) => update(q.key, { max_marks: e.target.value })}
              />
              <label className="flex items-center gap-1 pt-1.5 text-xs text-slate-600">
                <input
                  type="checkbox"
                  checked={q.is_optional}
                  disabled={readOnly}
                  onChange={(e) => update(q.key, { is_optional: e.target.checked })}
                />
                Optional
              </label>
              {!readOnly && (
                <div className="flex items-center">
                  <IconButton label="Move up" disabled={index === 0} onClick={() => onChange(moveItem(questions, index, -1))}>
                    <ArrowUp aria-hidden className="h-4 w-4" />
                  </IconButton>
                  <IconButton label="Move down" disabled={index === questions.length - 1} onClick={() => onChange(moveItem(questions, index, 1))}>
                    <ArrowDown aria-hidden className="h-4 w-4" />
                  </IconButton>
                  {depth < MAX_DEPTH && (
                    <IconButton
                      label={`Add sub-question to ${q.number || 'question'}`}
                      onClick={() =>
                        update(q.key, {
                          children: [...q.children, emptyQuestion(nextNumber(q.children, q.number))],
                        })
                      }
                    >
                      <ListPlus aria-hidden className="h-4 w-4" />
                    </IconButton>
                  )}
                  <IconButton
                    label={`Remove question ${q.number || ''}`}
                    onClick={() => onChange(mapQuestions(questions, q.key, () => null))}
                  >
                    <Trash2 aria-hidden className="h-4 w-4" />
                  </IconButton>
                </div>
              )}
            </div>
            {q.children.length > 0 && (
              <p className="ml-1 mt-1 text-xs text-slate-500">
                Sub-questions total {formatCents(childSum)} of {formatMarks(q.max_marks) || '?'}
              </p>
            )}
            <Errors messages={errors[q.key]} />
            {q.children.length > 0 && (
              <QuestionList
                questions={q.children}
                depth={depth + 1}
                parentNumber={q.number}
                errors={errors}
                readOnly={readOnly}
                onChange={(children) => update(q.key, { children })}
              />
            )}
          </li>
        )
      })}
      {parentNumber === undefined && questions.length === 0 && (
        <li className="py-2 text-sm text-slate-500">No questions in this section yet.</li>
      )}
    </ul>
  )
}

function SectionCard({
  section,
  index,
  count,
  errors,
  expectedCents,
  readOnly,
  onChange,
  onMove,
  onRemove,
}: {
  section: EditorSection
  index: number
  count: number
  errors: Record<string, string[]>
  expectedCents: number
  readOnly: boolean
  onChange: (s: EditorSection) => void
  onMove: (delta: -1 | 1) => void
  onRemove: () => void
}) {
  const set = (patch: Partial<EditorSection>) => onChange({ ...section, ...patch })
  const own = toCents(section.max_marks)
  return (
    <section className="rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200" aria-label={`Section ${section.label}`}>
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-xs font-medium text-slate-600">
          Section
          <input
            className={`${input} mt-1 block w-20`}
            value={section.label}
            maxLength={20}
            disabled={readOnly}
            onChange={(e) => set({ label: e.target.value })}
          />
        </label>
        <label className="min-w-40 flex-1 text-xs font-medium text-slate-600">
          Title
          <input
            className={`${input} mt-1 block w-full`}
            value={section.title}
            maxLength={200}
            placeholder="e.g. Short answer questions"
            disabled={readOnly}
            onChange={(e) => set({ title: e.target.value })}
          />
        </label>
        <label className="text-xs font-medium text-slate-600">
          Section marks
          <input
            className={`${input} mt-1 block w-24 text-right`}
            inputMode="decimal"
            value={section.max_marks}
            disabled={readOnly}
            onChange={(e) => set({ max_marks: e.target.value })}
          />
        </label>
        <label className="text-xs font-medium text-slate-600">
          Answer any
          <input
            className={`${input} mt-1 block w-20 text-right`}
            inputMode="numeric"
            placeholder="all"
            value={section.required_answers}
            disabled={readOnly}
            onChange={(e) => set({ required_answers: e.target.value })}
          />
        </label>
        {section.required_answers.trim() && (
          <label className="text-xs font-medium text-slate-600">
            Count
            <select
              className={`${input} mt-1 block`}
              value={section.choice_rule}
              disabled={readOnly}
              onChange={(e) => set({ choice_rule: e.target.value as EditorSection['choice_rule'] })}
            >
              <option value="best_n">best answers</option>
              <option value="first_n">first answers</option>
            </select>
          </label>
        )}
        {!readOnly && (
          <div className="ml-auto flex items-center">
            <IconButton label="Move section up" disabled={index === 0} onClick={() => onMove(-1)}>
              <ArrowUp aria-hidden className="h-4 w-4" />
            </IconButton>
            <IconButton label="Move section down" disabled={index === count - 1} onClick={() => onMove(1)}>
              <ArrowDown aria-hidden className="h-4 w-4" />
            </IconButton>
            <IconButton label={`Remove section ${section.label}`} onClick={onRemove}>
              <Trash2 aria-hidden className="h-4 w-4" />
            </IconButton>
          </div>
        )}
      </div>
      <p className={`mt-2 text-xs ${own !== null && own !== expectedCents ? 'text-amber-700' : 'text-slate-500'}`}>
        Questions allow {formatCents(expectedCents)}
        {own !== null && ` of ${formatCents(own)} section marks`}
        {section.required_answers.trim() && ` (any ${section.required_answers})`}
      </p>
      <Errors messages={errors[section.key]} />
      <div className="mt-2">
        <QuestionList
          questions={section.questions}
          depth={1}
          errors={errors}
          readOnly={readOnly}
          onChange={(questions) => set({ questions })}
        />
      </div>
      {!readOnly && (
        <Button
          variant="ghost"
          size="sm"
          className="mt-1"
          icon={<Plus aria-hidden className="h-4 w-4" />}
          onClick={() => set({ questions: [...section.questions, emptyQuestion(nextNumber(section.questions))] })}
        >
          Add question
        </Button>
      )}
    </section>
  )
}

function Editor({ structure }: { structure: Structure }) {
  const exam = useExam()
  const toast = useToast()
  const queryClient = useQueryClient()
  const initial = useMemo(() => fromStructure(structure), [structure])
  const [sections, setSections] = useState<EditorSection[]>(initial)
  const [serverError, setServerError] = useState<string[] | null>(null)
  const readOnly = !structure.editable
  const dirty = JSON.stringify(toPayload(sections)) !== JSON.stringify(toPayload(initial))
  const check = checkStructure(sections, exam.total_max_marks, exam.marks_step)
  const hasErrors = Object.keys(check.errors).length > 0
  const totalCents = toCents(exam.total_max_marks) ?? 0

  // Warn before leaving the page with unsaved changes.
  useEffect(() => {
    if (!dirty) return
    const handler = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', handler)
    return () => window.removeEventListener('beforeunload', handler)
  }, [dirty])

  const save = useMutation({
    mutationFn: () => examsApi.saveStructure(exam.id, toPayload(sections)),
    onSuccess: (saved) => {
      setServerError(null)
      queryClient.setQueryData(['exam-structure', exam.id], saved)
      toast.show(saved.ready_to_publish ? 'Questions saved. Ready to publish.' : 'Questions saved.')
    },
    onError: (err: ApiError) => {
      setServerError([err.message, ...err.details.map((d) => d.message ?? '').filter(Boolean)])
    },
  })

  return (
    <div className="space-y-4">
      <div className="sticky top-14 z-10 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-white/95 p-3 shadow-sm ring-1 ring-slate-200 backdrop-blur">
        <p className="text-sm">
          Sections total{' '}
          <strong className={check.sectionsTotalCents === totalCents ? 'text-emerald-700' : 'text-amber-700'}>
            {formatCents(check.sectionsTotalCents)}
          </strong>{' '}
          of {formatMarks(exam.total_max_marks)} marks
          {dirty && <span className="ml-2 text-slate-500">· unsaved changes</span>}
        </p>
        {!readOnly && (
          <div className="flex gap-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={!dirty || save.isPending}
              onClick={() => {
                setSections(initial)
                setServerError(null)
              }}
              icon={<Undo2 aria-hidden className="h-4 w-4" />}
            >
              Discard
            </Button>
            <Button
              size="sm"
              disabled={!dirty || hasErrors}
              loading={save.isPending}
              onClick={() => save.mutate()}
              icon={<Save aria-hidden className="h-4 w-4" />}
            >
              Save questions
            </Button>
          </div>
        )}
      </div>

      {readOnly && (
        <Alert tone="info">
          The questions are locked because the exam is {exam.status.replace('_', ' ')}.
          {exam.status === 'published' && ' Use "Back to draft" to change them before evaluation starts.'}
        </Alert>
      )}
      {serverError && (
        <Alert tone="error" title={serverError[0]}>
          {serverError.length > 1 && (
            <ul className="list-disc pl-5">
              {serverError.slice(1).map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          )}
        </Alert>
      )}
      {hasErrors && <Alert tone="error">Fix the highlighted problems before saving.</Alert>}
      {!hasErrors && check.problems.length > 0 && (
        <Alert tone="warning" title="Not ready to publish yet">
          <ul className="list-disc pl-5">
            {check.problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </Alert>
      )}

      {sections.length === 0 && readOnly ? (
        <EmptyState title="No questions were defined" />
      ) : (
        sections.map((s, index) => (
          <SectionCard
            key={s.key}
            section={s}
            index={index}
            count={sections.length}
            errors={check.errors}
            expectedCents={check.expectedCents[s.key] ?? 0}
            readOnly={readOnly}
            onChange={(next) => setSections(sections.map((x) => (x.key === s.key ? next : x)))}
            onMove={(delta) => setSections(moveItem(sections, index, delta))}
            onRemove={() => setSections(sections.filter((x) => x.key !== s.key))}
          />
        ))
      )}
      {!readOnly && (
        <Button
          variant="secondary"
          icon={<Plus aria-hidden className="h-4 w-4" />}
          onClick={() =>
            setSections([...sections, emptySection(String.fromCharCode(65 + sections.length))])
          }
        >
          Add section
        </Button>
      )}
    </div>
  )
}

export function StructureTab() {
  const exam = useExam()
  const query = useQuery({
    queryKey: ['exam-structure', exam.id],
    queryFn: () => examsApi.structure(exam.id),
  })
  if (query.isPending) return <Spinner label="Loading questions…" />
  if (query.isError) return <Alert tone="error">{(query.error as ApiError).message}</Alert>
  // Re-mount the editor when the server copy changes (after save or status change).
  return <Editor key={JSON.stringify([query.data.sections, query.data.editable])} structure={query.data} />
}
