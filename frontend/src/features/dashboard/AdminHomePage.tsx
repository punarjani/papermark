import { useQuery } from '@tanstack/react-query'
import { UserCheck, UserX, Users } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { teachersApi } from '../../api/teachers'
import { Alert } from '../../components/ui/Alert'
import { PageHeader } from '../../components/ui/misc'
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

export function AdminHomePage() {
  const { me } = useAuth()
  const all = useTeacherCount(undefined)
  const active = useTeacherCount(true)
  const inactive = useTeacherCount(false)
  const error = (all.error ?? active.error ?? inactive.error) as ApiError | null
  const show = (q: { data?: number; isPending: boolean }) => (q.isPending ? '…' : (q.data ?? '—'))

  return (
    <div>
      <PageHeader
        title={`Welcome, ${me?.full_name ?? ''}`}
        description="Overview of PaperMark. Examination, script and evaluation statistics appear here as those modules are enabled."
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
      </p>
      <section className="mt-8">
        <h2 className="mb-3 text-base font-semibold">System status</h2>
        <SystemStatusPanel />
      </section>
    </div>
  )
}
