import { useQueryClient } from '@tanstack/react-query'
import { Pencil } from 'lucide-react'
import { useState, type ReactNode } from 'react'

import { Button } from '../../components/ui/Button'
import { useToast } from '../../components/ui/toast-context'
import { formatDateTime } from '../../lib/format'
import { formatMarks } from '../../lib/marks'
import { ExamAIPanel } from '../ai/ExamAIPanel'
import { ExamFormDialog } from './ExamFormDialog'
import { useExam } from './exam-context'

function Item({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-sm text-slate-500">{label}</dt>
      <dd className="mt-0.5 text-sm font-medium text-slate-900">{children ?? '—'}</dd>
    </div>
  )
}

export function ExamDetailsTab() {
  const exam = useExam()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState(false)
  const editable = exam.status !== 'archived' && exam.status !== 'completed'

  return (
    <>
    <section className="rounded-lg bg-white p-5 shadow-sm ring-1 ring-slate-200">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-base font-semibold">Exam details</h2>
        {editable && (
          <Button variant="secondary" size="sm" onClick={() => setEditing(true)} icon={<Pencil aria-hidden className="h-4 w-4" />}>
            Edit
          </Button>
        )}
      </div>
      <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Item label="Exam code">{exam.code}</Item>
        <Item label="Course">{`${exam.course_code} · ${exam.course_name}`}</Item>
        <Item label="Academic year">{exam.academic_year}</Item>
        <Item label="Semester">{exam.semester}</Item>
        <Item label="Class">{exam.class_name}</Item>
        <Item label="Exam date">{exam.exam_date}</Item>
        <Item label="Duration">{exam.duration_minutes ? `${exam.duration_minutes} minutes` : null}</Item>
        <Item label="Maximum marks">{formatMarks(exam.total_max_marks)}</Item>
        <Item label="Pass marks">{exam.pass_marks ? formatMarks(exam.pass_marks) : null}</Item>
        <Item label="Marking step">{formatMarks(exam.marks_step)}</Item>
        <Item label="Valuation">First valuation, admin review and approval</Item>
        <Item label="Last updated">{formatDateTime(exam.updated_at)}</Item>
      </dl>
      {exam.instructions && (
        <div className="mt-4">
          <h3 className="text-sm text-slate-500">Instructions for evaluators</h3>
          <p className="mt-1 whitespace-pre-wrap text-sm text-slate-800">{exam.instructions}</p>
        </div>
      )}
      {editing && (
        <ExamFormDialog
          exam={exam}
          onClose={() => setEditing(false)}
          onSaved={(updated) => {
            setEditing(false)
            queryClient.setQueryData(['exam', exam.id], updated)
            void queryClient.invalidateQueries({ queryKey: ['exam-structure', exam.id] })
            toast.show('Exam updated.')
          }}
        />
      )}
    </section>
    <ExamAIPanel exam={exam} />
    </>
  )
}
