/**
 * Live preview of totals while marks are typed. Mirrors backend/app/marks/engine.py
 * (sub-question roll-up, "answer any N" best/first, section and exam caps) using integer
 * hundredths. Display only: the backend recomputes and stores the authoritative totals.
 */
import type { QuestionOut, SectionOut, Structure } from '../../api/exams'
import type { MarkIn } from '../../api/workspace'
import { isMultipleOf, toCents } from '../../lib/marks'

export function leafQuestions(q: QuestionOut): QuestionOut[] {
  return q.children.length === 0 ? [q] : q.children.flatMap(leafQuestions)
}

export function allLeaves(structure: Structure): QuestionOut[] {
  return structure.sections.flatMap((s) => s.questions.flatMap(leafQuestions))
}

export interface SectionPreview {
  sectionId: string
  label: string
  totalCents: number
  maxCents: number
  countedQuestionIds: string[]
}

export interface PreviewTotals {
  sections: SectionPreview[]
  overallCents: number
  maxCents: number
  unmarkedIds: string[]
}

function score(q: QuestionOut, marks: Map<string, MarkIn>): [number, boolean] {
  let total = 0
  let attempted = false
  for (const leaf of leafQuestions(q)) {
    const c = toCents(marks.get(leaf.id)?.awarded_marks)
    if (c !== null) {
      total += c
      attempted = true
    }
  }
  return [total, attempted]
}

function sectionPreview(s: SectionOut, marks: Map<string, MarkIn>, unmarked: string[]): SectionPreview {
  const scored = s.questions.map((q) => {
    const [t, a] = score(q, marks)
    return { q, t, a }
  })
  let counted = scored
  if (s.required_answers === null || s.required_answers === undefined) {
    for (const q of s.questions) {
      if (q.is_optional) continue
      for (const leaf of leafQuestions(q)) {
        const m = marks.get(leaf.id)
        if (!m || (m.awarded_marks === null && !m.not_attempted)) unmarked.push(leaf.id)
      }
    }
  } else {
    const attempted = scored.filter((x) => x.a)
    const n = s.required_answers
    counted =
      s.choice_rule === 'first_n'
        ? attempted.slice(0, n)
        : [...attempted].sort((x, y) => y.t - x.t).slice(0, n) // stable: ties keep paper order
  }
  const raw = counted.reduce((sum, x) => sum + x.t, 0)
  const maxCents = toCents(s.max_marks) ?? 0
  return {
    sectionId: s.id,
    label: s.label,
    totalCents: Math.min(raw, maxCents),
    maxCents,
    countedQuestionIds: counted.map((x) => x.q.id),
  }
}

export function previewTotals(structure: Structure, marks: Map<string, MarkIn>): PreviewTotals {
  const unmarked: string[] = []
  const sections = structure.sections.map((s) => sectionPreview(s, marks, unmarked))
  const maxCents = toCents(structure.total_max_marks) ?? 0
  const overall = sections.reduce((sum, s) => sum + s.totalCents, 0)
  return { sections, overallCents: Math.min(overall, maxCents), maxCents, unmarkedIds: unmarked }
}

/** Client-side check of one entered mark; the API applies the same rules again. */
export function markError(value: string, maxMarks: string, step: string): string | null {
  const text = value.trim()
  if (text === '' || /^\d{1,4}\.$/.test(text)) return null // empty or still typing "3."
  const cents = toCents(text)
  if (cents === null) return 'Enter a number with at most two decimals'
  const max = toCents(maxMarks) ?? 0
  if (cents > max) return `At most ${maxMarks.replace(/\.00$/, '')}`
  const stepCents = toCents(step) ?? 0
  if (stepCents > 0 && !isMultipleOf(cents, stepCents)) return `Use steps of ${step.replace(/\.?0+$/, '')}`
  return null
}
