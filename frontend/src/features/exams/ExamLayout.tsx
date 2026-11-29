import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { useState } from 'react'
import { Link, NavLink, Outlet, useParams } from 'react-router'

import { examsApi, type Exam, type ExamAction } from '../../api/exams'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/ConfirmDialog'
import { Spinner } from '../../components/ui/misc'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import type { ExamContext } from './exam-context'
import { ExamStatusBadge } from './ExamStatusBadge'

const ACTIONS: Record<
  ExamAction,
  { label: string; confirm: string; tone: 'primary' | 'danger'; done: string }
> = {
  publish: {
    label: 'Publish',
    confirm:
      'The structure is checked and locked. Evaluation can start after publishing. You can unpublish to fix mistakes until evaluation starts.',
    tone: 'primary',
    done: 'Exam published.',
  },
  unpublish: {
    label: 'Back to draft',
    confirm: 'The exam returns to draft so its structure can be edited again.',
    tone: 'primary',
    done: 'Exam returned to draft.',
  },
  'start-evaluation': {
    label: 'Start evaluation',
    confirm: 'Teachers can then evaluate scripts. The structure cannot be changed any more.',
    tone: 'primary',
    done: 'Evaluation started.',
  },
  archive: {
    label: 'Archive',
    confirm: 'Archived exams are read-only. This cannot be undone from the application.',
    tone: 'danger',
    done: 'Exam archived.',
  },
}

const AVAILABLE: Record<Exam['status'], ExamAction[]> = {
  draft: ['publish', 'archive'],
  published: ['start-evaluation', 'unpublish', 'archive'],
  evaluating: [],
  under_review: [],
  completed: ['archive'],
  archived: [],
}

export function ExamLayout() {
  const { examId = '' } = useParams()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [pending, setPending] = useState<ExamAction | null>(null)
  const [problems, setProblems] = useState<string[]>([])

  const query = useQuery({ queryKey: ['exam', examId], queryFn: () => examsApi.get(examId) })
  const transition = useMutation({
    mutationFn: (action: ExamAction) => examsApi.transition(examId, action),
    onSuccess: (exam, action) => {
      setPending(null)
      setProblems([])
      queryClient.setQueryData(['exam', examId], exam)
      void queryClient.invalidateQueries({ queryKey: ['exam-structure', examId] })
      void queryClient.invalidateQueries({ queryKey: ['exams', 'list'] })
      toast.show(ACTIONS[action].done)
    },
    onError: (err: ApiError) => {
      setPending(null)
      setProblems(err.details.map((d) => d.message ?? '').filter(Boolean))
      toast.show(err.message, 'error')
    },
  })

  if (query.isPending) return <Spinner label="Loading exam…" />
  if (query.isError) {
    return <Alert tone="error">{(query.error as ApiError).message}</Alert>
  }
  const exam = query.data
  const tab = ({ isActive }: { isActive: boolean }) =>
    `border-b-2 px-1 pb-3 text-sm font-medium ${
      isActive
        ? 'border-indigo-600 text-indigo-700'
        : 'border-transparent text-slate-600 hover:border-slate-300 hover:text-slate-800'
    }`

  return (
    <div>
      <Link to="/admin/exams" className="mb-3 inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900">
        <ArrowLeft aria-hidden className="h-4 w-4" />
        All exams
      </Link>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-semibold tracking-tight">{exam.title}</h1>
            <ExamStatusBadge status={exam.status} />
          </div>
          <p className="mt-1 text-sm text-slate-600">
            {exam.code} · {exam.course_code} {exam.course_name} · {exam.academic_year}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {AVAILABLE[exam.status].map((action) => (
            <Button
              key={action}
              variant={action === 'publish' || action === 'start-evaluation' ? 'primary' : 'secondary'}
              onClick={() => setPending(action)}
            >
              {ACTIONS[action].label}
            </Button>
          ))}
        </div>
      </div>
      {problems.length > 0 && (
        <div className="mb-4">
          <Alert tone="error" title="The exam is not ready to publish">
            <ul className="list-disc pl-5">
              {problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          </Alert>
        </div>
      )}
      <nav aria-label="Exam sections" className="mb-6 flex gap-6 border-b border-slate-200">
        <NavLink to="" end className={tab}>
          Details
        </NavLink>
        <NavLink to="structure" className={tab}>
          Questions
        </NavLink>
        <NavLink to="schemes" className={tab}>
          Marking schemes
        </NavLink>
        <NavLink to="scripts" className={tab}>
          Answer scripts
        </NavLink>
        <NavLink to="allocation" className={tab}>
          Allocation
        </NavLink>
        <NavLink to="results" className={tab}>
          Results
        </NavLink>
        <NavLink to="reports" className={tab}>
          Reports
        </NavLink>
      </nav>
      <Outlet context={{ exam } satisfies ExamContext} />

      <ConfirmDialog
        open={pending !== null}
        title={pending ? `${ACTIONS[pending].label}?` : ''}
        confirmLabel={pending ? ACTIONS[pending].label : ''}
        tone={pending ? ACTIONS[pending].tone : 'primary'}
        busy={transition.isPending}
        onCancel={() => setPending(null)}
        onConfirm={() => pending && transition.mutate(pending)}
      >
        {pending && ACTIONS[pending].confirm}
      </ConfirmDialog>
    </div>
  )
}
