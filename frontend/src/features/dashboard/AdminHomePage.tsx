import { useQuery } from '@tanstack/react-query'
import { UserCheck, UserX, Users } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { bundlesApi } from '../../api/bundles'
import { teachersApi } from '../../api/teachers'
import { Alert } from '../../components/ui/Alert'
import { PageHeader } from '../../components/ui/misc'
import { BarChart } from '../../components/charts/BarChart'
import { ProgressBar } from '../../components/ui/ProgressBar'
import type { ApiError } from '../../lib/api'
import { useAuth } from '../auth/AuthContext'
import { SystemStatusPanel } from '../system-status/SystemStatusPage'

function Stat({ label, value, icon }: { label: string; value: ReactNode; icon: ReactNode }) {
  return (
    <div className="flex items-center gap-3 rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200">
      <div className="rounded-md bg-indigo-50 p-2 text-indigo-600">{icon}</div>
      <div>
        <p className="text-sm text-slate-600">{label}</p>
        <p className="text-2xl font-semibold tabular-nums">{value}</p>
      </div>
    </div>
  )
}

/** Counts come from the API (`total` of filtered teacher lists), never from placeholders. */
function useTeacherCount(isActive: boolean | undefined) {
  return useQuery({
    queryKey: ['teachers', 'count', isActive],
    queryFn: () => teachersApi.list({ is_active: isActive, page_size: 1 }),
    select: (page) => page.total,
  })
}

// Pipeline order, so the chart reads left to right like the workflow.
const PIPELINE = ['uploading', 'validating', 'ready', 'assigned', 'in_evaluation', 'evaluated', 'under_review', 'approved', 'rejected']
const STAGE_LABEL: Record<string, string> = {
  uploading: 'Uploading', validating: 'Checking', ready: 'Ready', assigned: 'Assigned', in_evaluation: 'Evaluating',
  evaluated: 'Evaluated', under_review: 'In review', approved: 'Approved', rejected: 'Rejected',
}

function Breakdown({ values, empty }: { values: Record<string, number>; empty: string }) {
  const entries = Object.entries(values).sort((a, b) => b[1] - a[1])
  if (entries.length === 0) return <p className="text-sm text-slate-500">{empty}</p>
  return (
    <dl className="grid grid-cols-2 gap-2 text-sm">
      {entries.map(([status, n]) => (
        <div key={status} className="flex justify-between rounded bg-slate-50 px-3 py-1.5">
          <dt className="capitalize text-slate-600">{status.replace('_', ' ')}</dt>
          <dd className="font-semibold tabular-nums">{n}</dd>
        </div>
      ))}
    </dl>
  )
}

export function AdminHomePage() {
  const { me } = useAuth()
  const all = useTeacherCount(undefined)
  const active = useTeacherCount(true)
  const inactive = useTeacherCount(false)
  const overview = useQuery({ queryKey: ['admin-dashboard'], queryFn: bundlesApi.adminDashboard })
  const error = (all.error ?? active.error ?? inactive.error ?? overview.error) as ApiError | null
  const show = (q: { data?: number; isPending: boolean }) => (q.isPending ? '…' : (q.data ?? '—'))

  return (
    <div>
      <PageHeader
        title={`Welcome, ${me?.full_name ?? ''}`}
        description="Examinations, answer scripts and evaluation progress across PaperMark."
      />
      {error && (
        <div className="mb-4">
          <Alert tone="error">{error.message}</Alert>
        </div>
      )}
      <section aria-label="Teachers" className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Stat label="Teachers" value={show(all)} icon={<Users aria-hidden className="h-5 w-5" />} />
        <Stat label="Active" value={show(active)} icon={<UserCheck aria-hidden className="h-5 w-5" />} />
        <Stat
          label="Deactivated"
          value={show(inactive)}
          icon={<UserX aria-hidden className="h-5 w-5" />}
        />
      </section>
      <p className="mt-3 text-sm">
        <Link to="/admin/teachers" className="text-indigo-600 hover:underline">
          Manage teachers
        </Link>
        {' · '}
        <Link to="/admin/exams" className="text-indigo-600 hover:underline">
          Manage exams
        </Link>
      </p>
      {overview.data && (
        <div className="mt-8 grid grid-cols-1 gap-6 lg:grid-cols-2">
          <section className="rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200">
            <h2 className="mb-3 text-base font-semibold">Exams by status</h2>
            <Breakdown values={overview.data.exams_by_status} empty="No exams yet." />
          </section>
          <section className="rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200">
            <h2 className="mb-3 text-base font-semibold">Answer scripts by status</h2>
            {Object.keys(overview.data.scripts_by_status).length === 0 ? (
              <p className="text-sm text-slate-500">No scripts uploaded yet.</p>
            ) : (
              <BarChart
                title="Scripts at each stage"
                valueLabel="Scripts"
                data={PIPELINE.filter((st) => overview.data.scripts_by_status[st] !== undefined).map((st) => ({
                  label: STAGE_LABEL[st] ?? st,
                  value: overview.data.scripts_by_status[st] ?? 0,
                }))}
              />
            )}
          </section>
          <section className="rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200 lg:col-span-2">
            <h2 className="mb-3 text-base font-semibold">Evaluation progress</h2>
            {overview.data.teachers.length === 0 ? (
              <p className="text-sm text-slate-500">No scripts have been assigned yet.</p>
            ) : (
              <div className="space-y-3">
                <ProgressBar label="All assignments" total={overview.data.assignments.total} submitted={overview.data.assignments.submitted} inProgress={overview.data.assignments.in_progress} />
                <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {overview.data.teachers.map((t) => (
                    <li key={t.teacher_id}>
                      <p className="text-sm font-medium">{t.full_name}</p>
                      <ProgressBar label={`${t.full_name} progress`} total={t.progress.total} submitted={t.progress.submitted} inProgress={t.progress.in_progress} />
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>
        </div>
      )}
      <section className="mt-8">
        <h2 className="mb-3 text-base font-semibold">System status</h2>
        <SystemStatusPanel />
      </section>
    </div>
  )
}
