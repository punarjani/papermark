import { useMutation } from '@tanstack/react-query'
import { useState, type ChangeEvent, type FormEvent } from 'react'

import { examsApi, type Exam, type ExamInput } from '../../api/exams'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Modal } from '../../components/ui/Modal'
import { TextArea } from '../../components/ui/TextArea'
import { TextField } from '../../components/ui/TextField'
import type { ApiError } from '../../lib/api'
import { toCents } from '../../lib/marks'
import { initial, validateExam, type Errors, type Fields } from './exam-form'

export function ExamFormDialog({
  exam,
  onClose,
  onSaved,
}: {
  /** Edit this exam; omit to create a new draft. */
  exam?: Exam | null
  onClose: () => void
  onSaved: (exam: Exam) => void
}) {
  const isEdit = Boolean(exam)
  const structuralLocked = isEdit && exam?.status !== 'draft'
  const [fields, setFields] = useState<Fields>(() => initial(exam))
  const [errors, setErrors] = useState<Errors>({})
  const [formError, setFormError] = useState<string | null>(null)

  const mutation = useMutation({
    mutationFn: () => {
      const optional = (v: string) => v.trim() || null
      const body: ExamInput = {
        code: fields.code.trim(),
        title: fields.title.trim(),
        course_code: fields.course_code.trim(),
        course_name: fields.course_name.trim(),
        academic_year: fields.academic_year.trim(),
        semester: optional(fields.semester),
        class_name: optional(fields.class_name),
        exam_date: optional(fields.exam_date),
        duration_minutes: fields.duration_minutes.trim() ? Number(fields.duration_minutes) : null,
        total_max_marks: fields.total_max_marks.trim(),
        pass_marks: optional(fields.pass_marks),
        marks_step: fields.marks_step.trim(),
        instructions: optional(fields.instructions),
      }
      if (!exam) return examsApi.create(body)
      // Only send what changed; structural fields are omitted once the exam left draft.
      const changed = Object.fromEntries(
        Object.entries(body).filter(([k, v]) => {
          if (structuralLocked && ['code', 'course_code', 'academic_year', 'total_max_marks', 'marks_step'].includes(k)) {
            return false
          }
          const before = (exam as unknown as Record<string, unknown>)[k] ?? null
          return k.endsWith('marks') || k === 'marks_step'
            ? toCents(String(v ?? '')) !== toCents(String(before ?? ''))
            : v !== before
        }),
      )
      return examsApi.update(exam.id, changed)
    },
    onSuccess: onSaved,
    onError: (err: ApiError) => {
      const fieldErrors: Errors = {}
      for (const d of err.details) {
        const name = d.field?.split('.').pop() as keyof Fields | undefined
        if (name && name in fields) fieldErrors[name] = d.message || err.message
      }
      setErrors(fieldErrors)
      setFormError(err.message)
    },
  })

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    const found = validateExam(fields)
    setErrors(found)
    setFormError(null)
    if (Object.keys(found).length === 0) mutation.mutate()
  }

  const set =
    (name: keyof Fields) => (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setFields((f) => ({ ...f, [name]: e.target.value }))
  const field = (name: keyof Fields, label: string, extra: Record<string, unknown> = {}) => (
    <TextField
      label={label}
      value={fields[name]}
      onChange={set(name)}
      error={errors[name]}
      {...extra}
    />
  )

  return (
    <Modal
      open
      size="lg"
      onClose={onClose}
      busy={mutation.isPending}
      title={isEdit ? 'Edit exam details' : 'New exam'}
      description={
        structuralLocked
          ? 'Code, course code, academic year, total marks and marking step are locked after publishing.'
          : isEdit
            ? undefined
            : 'The exam starts as a draft. Add sections and questions before publishing.'
      }
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </Button>
          <Button type="submit" form="exam-form" loading={mutation.isPending}>
            {isEdit ? 'Save changes' : 'Create draft'}
          </Button>
        </>
      }
    >
      <form id="exam-form" onSubmit={onSubmit} noValidate className="space-y-4">
        {formError && <Alert tone="error">{formError}</Alert>}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {field('code', 'Exam code', { required: true, maxLength: 50, disabled: structuralLocked, hint: 'Unique, e.g. CS301-ESE-2026' })}
          {field('academic_year', 'Academic year', { required: true, disabled: structuralLocked, placeholder: '2026-27' })}
          {field('title', 'Title', { required: true, maxLength: 200, className: 'sm:col-span-2' })}
          {field('course_code', 'Course code', { required: true, maxLength: 30, disabled: structuralLocked })}
          {field('course_name', 'Course name', { required: true, maxLength: 200 })}
          {field('semester', 'Semester', { maxLength: 30, placeholder: 'S5' })}
          {field('class_name', 'Class', { maxLength: 100, placeholder: 'S5 CSE A' })}
          {field('exam_date', 'Exam date', { type: 'date' })}
          {field('duration_minutes', 'Duration (minutes)', { inputMode: 'numeric', placeholder: '180' })}
          {field('total_max_marks', 'Maximum marks', { required: true, inputMode: 'decimal', disabled: structuralLocked })}
          {field('pass_marks', 'Pass marks', { inputMode: 'decimal' })}
          {field('marks_step', 'Marking step', { required: true, inputMode: 'decimal', disabled: structuralLocked, hint: 'Smallest unit a teacher can award, e.g. 0.5' })}
        </div>
        <TextArea
          label="Instructions for evaluators"
          rows={3}
          maxLength={10000}
          value={fields.instructions}
          onChange={set('instructions')}
        />
      </form>
    </Modal>
  )
}
