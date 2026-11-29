import type { QuestionNode, SectionNode, Structure } from '../../api/exams'
import { formatCents, isMultipleOf, sumCents, toCents } from '../../lib/marks'

/** Editor state. `key` is a stable client id for React; `id` is the server id (if saved). */
export interface EditorQuestion {
  key: string
  id?: string
  number: string
  question_text: string
  max_marks: string
  is_optional: boolean
  children: EditorQuestion[]
}

export interface EditorSection {
  key: string
  id?: string
  label: string
  title: string
  required_answers: string
  choice_rule: 'best_n' | 'first_n'
  max_marks: string
  questions: EditorQuestion[]
}

export const MAX_DEPTH = 3

let counter = 0
export const newKey = () => `k${Date.now().toString(36)}${(counter++).toString(36)}`

export function fromStructure(structure: Structure): EditorSection[] {
  const q = (node: Structure['sections'][number]['questions'][number]): EditorQuestion => ({
    key: node.id,
    id: node.id,
    number: node.number,
    question_text: node.question_text ?? '',
    max_marks: node.max_marks,
    is_optional: Boolean(node.is_optional),
    children: node.children.map(q),
  })
  return structure.sections.map((s) => ({
    key: s.id,
    id: s.id,
    label: s.label,
    title: s.title ?? '',
    required_answers: s.required_answers ? String(s.required_answers) : '',
    choice_rule: s.choice_rule,
    max_marks: s.max_marks,
    questions: s.questions.map(q),
  }))
}

export function toPayload(sections: EditorSection[]): SectionNode[] {
  const q = (node: EditorQuestion): QuestionNode => ({
    ...(node.id ? { id: node.id } : {}),
    number: node.number.trim(),
    question_text: node.question_text.trim() || null,
    max_marks: node.max_marks.trim(),
    is_optional: node.is_optional,
    children: node.children.map(q),
  })
  return sections.map((s) => ({
    ...(s.id ? { id: s.id } : {}),
    label: s.label.trim(),
    title: s.title.trim() || null,
    required_answers: s.required_answers.trim() ? Number(s.required_answers) : null,
    choice_rule: s.choice_rule,
    max_marks: s.max_marks.trim(),
    questions: s.questions.map(q),
  }))
}

export interface StructureCheck {
  /** Field errors keyed by editor key (they also block saving on the server). */
  errors: Record<string, string[]>
  /** Completeness problems (block publishing only). */
  problems: string[]
  sectionsTotalCents: number
  /** Highest score each section can contribute, by section key. */
  expectedCents: Record<string, number>
}

/** Preview of the server rules (docs/ADR 0002 §2). The API remains authoritative. */
export function checkStructure(
  sections: EditorSection[],
  totalMarks: string,
  marksStep: string,
): StructureCheck {
  const errors: Record<string, string[]> = {}
  const add = (key: string, message: string) => (errors[key] ??= []).push(message)
  const stepCents = toCents(marksStep) ?? 50
  const step = formatCents(stepCents)
  const labels = new Set<string>()
  const numbers = new Set<string>()
  const expectedCents: Record<string, number> = {}

  const checkMarks = (key: string, value: string) => {
    const cents = toCents(value)
    if (cents === null || cents <= 0) add(key, 'Enter marks greater than 0 (up to 2 decimals).')
    else if (!isMultipleOf(cents, stepCents)) add(key, `Marks must be a multiple of ${step}.`)
  }

  const visit = (questions: EditorQuestion[], depth: number) => {
    for (const q of questions) {
      const number = q.number.trim()
      if (!number) add(q.key, 'Question number is required.')
      else if (numbers.has(number.toLowerCase())) add(q.key, `Duplicate question number ${number}.`)
      numbers.add(number.toLowerCase())
      checkMarks(q.key, q.max_marks)
      if (depth > MAX_DEPTH) add(q.key, `Questions can be nested at most ${MAX_DEPTH} levels.`)
      if (q.children.length > 0) {
        const childCents = sumCents(q.children.map((c) => c.max_marks))
        const own = toCents(q.max_marks)
        if (own !== null && childCents !== own) {
          add(
            q.key,
            `Sub-questions add up to ${formatCents(childCents)}, but the question is worth ${formatCents(own)}.`,
          )
        }
        visit(q.children, depth + 1)
      }
    }
  }

  for (const s of sections) {
    const label = s.label.trim()
    if (!label) add(s.key, 'Section label is required.')
    else if (labels.has(label.toLowerCase())) add(s.key, `Duplicate section label ${label}.`)
    labels.add(label.toLowerCase())
    checkMarks(s.key, s.max_marks)
    const n = s.required_answers.trim() ? Number(s.required_answers) : null
    if (n !== null && (!Number.isInteger(n) || n < 1 || n > Math.max(1, s.questions.length))) {
      add(s.key, '"Answer any N" must be between 1 and the number of questions.')
    }
    const maxima = s.questions.map((q) => toCents(q.max_marks) ?? 0).sort((a, b) => b - a)
    expectedCents[s.key] = (n === null ? maxima : maxima.slice(0, n)).reduce((a, b) => a + b, 0)
    visit(s.questions, 1)
  }

  const problems: string[] = []
  if (sections.length === 0) problems.push('Add at least one section.')
  for (const s of sections) {
    if (s.questions.length === 0) {
      problems.push(`Section ${s.label || '?'} has no questions.`)
      continue
    }
    const own = toCents(s.max_marks)
    const expected = expectedCents[s.key] ?? 0
    if (own !== null && own !== expected) {
      problems.push(
        `Section ${s.label || '?'} is worth ${formatCents(own)}, but its questions allow ${formatCents(expected)}.`,
      )
    }
  }
  const sectionsTotalCents = sumCents(sections.map((s) => s.max_marks))
  const totalCents = toCents(totalMarks) ?? 0
  if (sections.length > 0 && sectionsTotalCents !== totalCents) {
    problems.push(
      `Sections add up to ${formatCents(sectionsTotalCents)}, but the exam total is ${formatCents(totalCents)}.`,
    )
  }
  return { errors, problems, sectionsTotalCents, expectedCents }
}

export function emptyQuestion(number = ''): EditorQuestion {
  return { key: newKey(), number, question_text: '', max_marks: '', is_optional: false, children: [] }
}

export function emptySection(label = ''): EditorSection {
  return {
    key: newKey(),
    label,
    title: '',
    required_answers: '',
    choice_rule: 'best_n',
    max_marks: '',
    questions: [],
  }
}

/** Immutable update of the question with `key` anywhere in the tree. */
export function mapQuestions(
  questions: EditorQuestion[],
  key: string,
  fn: (q: EditorQuestion) => EditorQuestion | null,
): EditorQuestion[] {
  const out: EditorQuestion[] = []
  for (const q of questions) {
    if (q.key === key) {
      const next = fn(q)
      if (next) out.push(next)
    } else {
      out.push({ ...q, children: mapQuestions(q.children, key, fn) })
    }
  }
  return out
}

export function moveItem<T>(items: T[], index: number, delta: -1 | 1): T[] {
  const target = index + delta
  if (target < 0 || target >= items.length) return items
  const copy = items.slice()
  const [item] = copy.splice(index, 1)
  copy.splice(target, 0, item as T)
  return copy
}

/** Suggests the next question number (e.g. after "2" comes "3"; under "2" comes "2a"). */
export function nextNumber(siblings: EditorQuestion[], parentNumber?: string): string {
  if (parentNumber !== undefined) {
    const letter = String.fromCharCode(97 + siblings.length)
    return `${parentNumber}${letter}`
  }
  const numeric = siblings.map((q) => Number.parseInt(q.number, 10)).filter(Number.isFinite)
  return String(numeric.length ? Math.max(...numeric) + 1 : siblings.length + 1)
}
