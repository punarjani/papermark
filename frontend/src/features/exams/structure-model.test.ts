import { describe, expect, it } from 'vitest'

import { formatCents, formatMarks, sumCents, toCents } from '../../lib/marks'
import {
  checkStructure,
  emptyQuestion,
  emptySection,
  mapQuestions,
  moveItem,
  nextNumber,
  toPayload,
  type EditorSection,
} from './structure-model'

function paper(): EditorSection[] {
  const a = { ...emptySection('A'), max_marks: '10' }
  const q2 = { ...emptyQuestion('2'), max_marks: '8' }
  q2.children = [
    { ...emptyQuestion('2a'), max_marks: '3' },
    { ...emptyQuestion('2b'), max_marks: '5' },
  ]
  a.questions = [{ ...emptyQuestion('1'), max_marks: '2' }, q2]
  const b = { ...emptySection('B'), max_marks: '20', required_answers: '2' }
  b.questions = ['3', '4', '5'].map((n) => ({ ...emptyQuestion(n), max_marks: '10' }))
  return [a, b]
}

describe('marks arithmetic', () => {
  it('parses and formats without float errors', () => {
    expect(toCents('0.1')! + toCents('0.2')!).toBe(30)
    expect(toCents('12.5')).toBe(1250)
    expect(toCents('12.345')).toBeNull()
    expect(toCents('-1')).toBeNull()
    expect(toCents('abc')).toBeNull()
    expect(formatCents(1250)).toBe('12.5')
    expect(formatCents(1225)).toBe('12.25')
    expect(formatCents(3000)).toBe('30')
    expect(formatMarks('30.00')).toBe('30')
    expect(sumCents(['0.1', '0.2', '0.3'])).toBe(60)
  })
})

describe('checkStructure', () => {
  it('accepts a complete paper', () => {
    const check = checkStructure(paper(), '30', '0.5')
    expect(check.errors).toEqual({})
    expect(check.problems).toEqual([])
    expect(check.sectionsTotalCents).toBe(3000)
  })

  it('flags sub-question sums, duplicates and step multiples', () => {
    const p = paper()
    p[0]!.questions[1]!.children[1]!.max_marks = '4'
    p[1]!.questions[0]!.number = '2A'
    p[0]!.questions[0]!.max_marks = '1.25'
    const messages = Object.values(checkStructure(p, '30', '0.5').errors).flat().join(' | ')
    expect(messages).toContain('Sub-questions add up to 7, but the question is worth 8.')
    expect(messages).toContain('Duplicate question number 2A.')
    expect(messages).toContain('multiple of 0.5')
  })

  it('reports completeness problems separately from errors', () => {
    const p = paper()
    p[1]!.max_marks = '30'
    const check = checkStructure(p, '30', '0.5')
    expect(check.errors).toEqual({})
    expect(check.problems).toEqual([
      'Section B is worth 30, but its questions allow 20.',
      'Sections add up to 40, but the exam total is 30.',
    ])
  })

  it('limits nesting depth', () => {
    const p = paper()
    const deep = { ...emptyQuestion('2bi'), max_marks: '5' }
    deep.children = [{ ...emptyQuestion('2bix'), max_marks: '5' }]
    p[0]!.questions[1]!.children[1]!.children = [deep]
    const messages = Object.values(checkStructure(p, '30', '0.5').errors).flat().join(' | ')
    expect(messages).toContain('nested at most 3 levels')
  })
})

describe('editor helpers', () => {
  it('builds the API payload', () => {
    const payload = toPayload(paper())
    expect(payload[1]).toMatchObject({ label: 'B', required_answers: 2, max_marks: '20' })
    expect(payload[0]!.questions[1]!.children.map((c) => c.number)).toEqual(['2a', '2b'])
    expect(payload[0]!).not.toHaveProperty('id')
  })

  it('updates and removes nested questions immutably', () => {
    const p = paper()
    const key = p[0]!.questions[1]!.children[0]!.key
    const renamed = mapQuestions(p[0]!.questions, key, (q) => ({ ...q, number: '2x' }))
    expect(renamed[1]!.children[0]!.number).toBe('2x')
    expect(p[0]!.questions[1]!.children[0]!.number).toBe('2a')
    const removed = mapQuestions(p[0]!.questions, key, () => null)
    expect(removed[1]!.children.map((c) => c.number)).toEqual(['2b'])
  })

  it('moves items and suggests numbers', () => {
    expect(moveItem([1, 2, 3], 0, 1)).toEqual([2, 1, 3])
    expect(moveItem([1, 2, 3], 0, -1)).toEqual([1, 2, 3])
    const p = paper()
    expect(nextNumber(p[1]!.questions)).toBe('6')
    expect(nextNumber(p[0]!.questions[1]!.children, '2')).toBe('2c')
  })
})
