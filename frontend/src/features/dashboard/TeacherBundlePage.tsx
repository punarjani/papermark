import { useQuery } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { Link, useParams } from 'react-router'

import { bundlesApi } from '../../api/bundles'
import { Alert } from '../../components/ui/Alert'
import { Badge, Spinner } from '../../components/ui/misc'
import { ProgressBar } from '../../components/ui/ProgressBar'
import type { ApiError } from '../../lib/api'
import { formatDateTime } from '../../lib/format'

const TONE = { assigned: 'neutral', in_progress: 'warning', submitted: 'success', revoked: 'danger' } as const
const ACTION = { assigned: 'Evaluate', in_progress: 'Continue', submitted: 'View', revoked: '' }
const LABEL = { assigned: 'Not started', in_progress: 'In progress', submitted: 'Submitted', revoked: 'Withdrawn' }

/** A teacher's bundle: the scripts to evaluate, identified by register number only. */
export function TeacherBundlePage() {
  const { bundleId = '' } = useParams()
  const query = useQuery({ queryKey: ['bundle', bundleId], queryFn: () => bundlesApi.get(bundleId) })

  if (query.isPending) return <Spinner label="Loading bundle…" />
  if (query.isError) return <Alert tone="error">{(query.error as ApiError).message}</Alert>
  const b = query.data
  return (
    <div>
      <Link to="/teacher" className="mb-3 inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900">
        <ArrowLeft aria-hidden className="h-4 w-4" />
        My work
      </Link>
      <h1 className="text-2xl font-semibold tracking-tight">{b.name}</h1>
      <p className="mt-1 text-sm text-slate-600">
        {b.exam_title} ({b.exam_code}){b.due_at && ` · due ${formatDateTime(b.due_at)}`}
      </p>
      <div className="my-4 max-w-md">
        <ProgressBar label="Bundle progress" total={b.progress.total} submitted={b.progress.submitted} inProgress={b.progress.in_progress} />
      </div>
      <div className="overflow-hidden rounded-lg bg-white shadow-sm ring-1 ring-slate-200">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-left text-slate-600">
            <tr>
              <th scope="col" className="px-4 py-3 font-medium">Register number</th>
              <th scope="col" className="px-4 py-3 text-right font-medium">Pages</th>
              <th scope="col" className="px-4 py-3 font-medium">Status</th>
              <th scope="col" className="px-4 py-3 font-medium"><span className="sr-only">Action</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {b.scripts.map((s) => (
              <tr key={s.submission_id}>
                <td className="px-4 py-3 font-medium">{s.register_number}</td>
                <td className="px-4 py-3 text-right tabular-nums">{s.page_count ?? '—'}</td>
                <td className="px-4 py-3">
                  {s.assignment_status && <Badge tone={TONE[s.assignment_status]}>{LABEL[s.assignment_status]}</Badge>}
                </td>
                <td className="px-4 py-3 text-right">
                  {s.assignment_id && s.assignment_status !== 'revoked' && (
                    <Link
                      to={`/teacher/scripts/${s.assignment_id}`}
                      className="font-medium text-indigo-700 hover:text-indigo-900"
                      aria-label={`${ACTION[s.assignment_status ?? 'assigned']} script ${s.register_number}`}
                    >
                      {ACTION[s.assignment_status ?? 'assigned']}
                    </Link>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
