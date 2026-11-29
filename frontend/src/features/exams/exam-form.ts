import type { Exam } from '../../api/exams'
import { isMultipleOf, toCents } from '../../lib/marks'

export interface Fields {
  code: string
  title: string
  course_code: string
  course_name: string
  academic_year: string
  semester: string
  class_name: string
  exam_date: string
  duration_minutes: string
  total_max_marks: string
  pass_marks: string
  marks_step: string
  instructions: string
}
export type Errors = Partial<Record<keyof Fields, string>>

function defaultYear(): string {
  const now = new Date()
  const start = now.getMonth() >= 5 ? now.getFullYear() : now.getFullYear() - 1
  return `${start}-${String((start + 1) % 100).padStart(2, '0')}`
}

export function initial(exam?: Exam | null): Fields {
  return {
    code: exam?.code ?? '',
    title: exam?.title ?? '',
    course_code: exam?.course_code ?? '',
    course_name: exam?.course_name ?? '',
    academic_year: exam?.academic_year ?? defaultYear(),
    semester: exam?.semester ?? '',
    class_name: exam?.class_name ?? '',
    exam_date: exam?.exam_date ?? '',
    duration_minutes: exam?.duration_minutes ? String(exam.duration_minutes) : '',
    total_max_marks: exam?.total_max_marks ?? '',
    pass_marks: exam?.pass_marks ?? '',
    marks_step: exam?.marks_step ?? '0.5',
    instructions: exam?.instructions ?? '',
  }
}

export function validateExam(f: Fields): Errors {
  const e: Errors = {}
  for (const name of ['code', 'title', 'course_code', 'course_name'] as const) {
    if (!f[name].trim()) e[name] = 'Required.'
  }
  const year = /^(\d{4})-(\d{2})$/.exec(f.academic_year.trim())
  if (!year || (Number(year[1]) + 1) % 100 !== Number(year[2])) {
    e.academic_year = 'Use consecutive years, e.g. 2026-27.'
  }
  const total = toCents(f.total_max_marks)
  const step = toCents(f.marks_step)
  if (total === null || total <= 0) e.total_max_marks = 'Enter the maximum marks (e.g. 100).'
  if (step === null || step <= 0 || step > 1000) e.marks_step = 'Enter a step such as 0.5 or 1.'
  if (total !== null && step !== null && step > 0 && !isMultipleOf(total, step)) {
    e.total_max_marks = `Must be a multiple of the marking step ${f.marks_step}.`
  }
  if (f.pass_marks.trim()) {
    const pass = toCents(f.pass_marks)
    if (pass === null) e.pass_marks = 'Enter a number with up to two decimals.'
    else if (total !== null && pass > total) e.pass_marks = 'Cannot exceed the total.'
  }
  if (f.duration_minutes.trim()) {
    const d = Number(f.duration_minutes)
    if (!Number.isInteger(d) || d < 1 || d > 1440) e.duration_minutes = '1 to 1440 minutes.'
  }
  return e
}
