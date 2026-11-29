import { useState } from 'react'

import type { QuestionOut, Structure } from '../../api/exams'
import type { MarkIn, MarksOut } from '../../api/workspace'
import { formatCents, formatMarks } from '../../lib/marks'
import { leafQuestions, markError, previewTotals } from './marks-preview'

export interface MarksPanelProps {
  structure: Structure
  marks: Map<string, MarkIn>
  step: string
  readOnly: boolean
  /** Last totals confirmed by the server (authoritative). */
  saved: MarksOut['totals'] | null
  onChange(mark: MarkIn): void
}

/** Question-wise marks entry with a live preview; the backend computes stored totals. */
export function MarksPanel({ structure, marks, step, readOnly, saved, onChange }: MarksPanelProps) {
  const preview = previewTotals(structure, marks)
  return (
    <section aria-label="Marks" className="flex h-full flex-col">
      <div className="border-b border-slate-200 p-3">
        <p className="text-xs uppercase tracking-wide text-slate-500">Total (preview)</p>
        <p className="text-2xl font-semibold tabular-nums" data-testid="preview-total">
          {formatCents(preview.overallCents)}
          <span className="text-base font-normal text-slate-500"> / {formatCents(preview.maxCents)}</span>
        </p>
        <p className="text-xs text-slate-500" data-testid="saved-total">
          Saved total: {saved ? `${formatMarks(saved.overall)} / ${formatMarks(saved.max)}` : '—'}
        </p>
      </div>
      <div className="flex-1 overflow-y-auto p-3">
        {structure.sections.map((s) => {
          const sp = preview.sections.find((x) => x.sectionId === s.id)
          return (
            <fieldset key={s.id} className="mb-4">
              <legend className="mb-1 flex w-full justify-between text-sm font-semibold text-slate-800">
                <span>
                  Section {s.label}
                  {s.required_answers ? ` · answer any ${s.required_answers}` : ''}
                </span>
                <span className="tabular-nums text-slate-600">
                  {sp ? formatCents(sp.totalCents) : 0} / {formatMarks(s.max_marks)}
                </span>
              </legend>
              {s.questions.map((q) => (
                <QuestionRows
                  key={q.id}
                  question={q}
                  marks={marks}
                  step={step}
                  readOnly={readOnly}
                  counted={!sp || sp.countedQuestionIds.includes(q.id) || !s.required_answers}
                  unmarked={preview.unmarkedIds}
                  onChange={onChange}
                />
              ))}
            </fieldset>
          )
        })}
      </div>
    </section>
  )
}

function QuestionRows(props: {
  question: QuestionOut
  marks: Map<string, MarkIn>
  step: string
  readOnly: boolean
  counted: boolean
  unmarked: string[]
  onChange(mark: MarkIn): void
}) {
  const { question, counted } = props
  return (
    <div className={`rounded border border-slate-200 p-2 mb-2 ${counted ? '' : 'opacity-60'}`}>
      {leafQuestions(question).map((leaf) => (
        <LeafRow key={leaf.id} leaf={leaf} parent={question} {...props} />
      ))}
      {!counted && <p className="mt-1 text-xs text-slate-500">Not counted (choice rule)</p>}
    </div>
  )
}

function LeafRow({
  leaf,
  parent,
  marks,
  step,
  readOnly,
  unmarked,
  onChange,
}: {
  leaf: QuestionOut
  parent: QuestionOut
  marks: Map<string, MarkIn>
  step: string
  readOnly: boolean
  unmarked: string[]
  onChange(mark: MarkIn): void
}) {
  const mark = marks.get(leaf.id)
  const [text, setText] = useState(mark?.awarded_marks ? formatMarks(mark.awarded_marks) : '')
  const error = markError(text, leaf.max_marks, step)
  const label = leaf.id === parent.id ? `Q${leaf.number}` : `Q${parent.number} ${leaf.number}`
  const inputId = `mark-${leaf.id}`
  const notAttempted = mark?.not_attempted ?? false

  function commit(value: string) {
    setText(value)
    const v = value.trim()
    if (markError(v, leaf.max_marks, step) || v.endsWith('.')) return
    onChange({
      exam_question_id: leaf.id,
      awarded_marks: v === '' ? null : v,
      not_attempted: false,
      comment: mark?.comment ?? null,
    })
  }

  return (
    <div className="py-1">
      <div className="flex items-center gap-2">
        <label htmlFor={inputId} className="w-20 text-sm font-medium">
          {label}
        </label>
        <input
          id={inputId}
          inputMode="decimal"
          disabled={readOnly || notAttempted}
          value={notAttempted ? '' : text}
          onChange={(e) => commit(e.target.value)}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${inputId}-err` : undefined}
          className={`w-20 rounded border px-2 py-1 text-right text-sm tabular-nums ${error ? 'border-red-500' : unmarked.includes(leaf.id) ? 'border-amber-400' : 'border-slate-300'}`}
        />
        <span className="text-sm text-slate-500">/ {formatMarks(leaf.max_marks)}</span>
        <label className="ml-auto flex items-center gap-1 text-xs text-slate-600">
          <input
            type="checkbox"
            disabled={readOnly}
            checked={notAttempted}
            onChange={(e) => {
              setText('')
              onChange({
                exam_question_id: leaf.id,
                awarded_marks: null,
                not_attempted: e.target.checked,
                comment: mark?.comment ?? null,
              })
            }}
          />
          NA
        </label>
      </div>
      {error && (
        <p id={`${inputId}-err`} role="alert" className="text-xs text-red-600">
          {error}
        </p>
      )}
      <textarea
        aria-label={`Comment for ${label}`}
        disabled={readOnly}
        placeholder="Comment (optional)"
        maxLength={2000}
        rows={1}
        defaultValue={mark?.comment ?? ''}
        onBlur={(e) => {
          const comment = e.target.value.trim() || null
          if (comment === (mark?.comment ?? null)) return
          onChange({
            exam_question_id: leaf.id,
            awarded_marks: mark?.awarded_marks ?? null,
            not_attempted: notAttempted,
            comment,
          })
        }}
        className="mt-1 w-full rounded border border-slate-200 px-2 py-1 text-xs"
      />
    </div>
  )
}
