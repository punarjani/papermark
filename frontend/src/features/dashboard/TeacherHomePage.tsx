import { useQuery } from '@tanstack/react-query'
import { CalendarClock, ClipboardList } from 'lucide-react'
import { Link } from 'react-router'

import { bundlesApi } from '../../api/bundles'
import { Alert } from '../../components/ui/Alert'
import { EmptyState, PageHeader, Spinner } from '../../components/ui/misc'
import { ProgressBar } from '../../components/ui/ProgressBar'
import type { ApiError } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { useAuth } from '../auth/AuthContext'

function Count({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200">
      <p className="text-sm text-slate-600">{label}</p>
      <p className="text-2xl font-semibold tabular-nums">{value}</p>
    </div>
  )
}

export function TeacherHomePage() {
  const { me } = useAuth()
  const dashboard = useQuery({ queryKey: ['teacher-dashboard'], queryFn: bundlesApi.teacherDashboard })
  const bundles = useQuery({ queryKey: ['my-bundles'], queryFn: bundlesApi.myBundles })

  const error = (dashboard.error ?? bundles.error) as ApiError | null
  return (
    <div>
      <PageHeader title={`Welcome, ${me?.full_name ?? ''}`} description="Answer scripts assigned to you for evaluation." />
      {error && <Alert tone="error">{error.message}</Alert>}
      {dashboard.isPending || bundles.isPending ? (
        <Spinner label="Loading your work…" />
      ) : dashboard.data && bundles.data ? (
        bundles.data.length === 0 ? (
          <EmptyState icon={<ClipboardList aria-hidden className="h-10 w-10" />} title="No scripts assigned to you">
            When an administrator assigns a bundle of answer scripts to you, it will be listed here
            with its due date and progress.
          </EmptyState>
        ) : (
          <div className="space-y-6">
            <section aria-label="Summary" className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Count label="To start" value={dashboard.data.assigned} />
              <Count label="In progress" value={dashboard.data.in_progress} />
              <Count label="Submitted" value={dashboard.data.submitted} />
              <Count label="Bundles" value={dashboard.data.bundles} />
            </section>
            {dashboard.data.next_due_at && (
              <p className="flex items-center gap-2 text-sm text-slate-700">
                <CalendarClock aria-hidden className="h-4 w-4 text-amber-600" />
                Next due: {formatDateTime(dashboard.data.next_due_at)}
              </p>
            )}
            <section>
              <h2 className="mb-2 text-base font-semibold">My bundles</h2>
              <ul className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {bundles.data.map((b) => (
                  <li key={b.id}>
                    <Link
                      to={`/teacher/bundles/${b.id}`}
                      className="block rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200 hover:ring-indigo-300"
                    >
                      <p className="font-medium text-slate-900">{b.name}</p>
                      <p className="mb-3 text-sm text-slate-500">
                        {b.script_count} script(s){b.due_at && ` · due ${formatDateTime(b.due_at)}`}
                      </p>
                      <ProgressBar label={`${b.name} progress`} total={b.progress.total} submitted={b.progress.submitted} inProgress={b.progress.in_progress} />
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          </div>
        )
      ) : null}
    </div>
  )
}
