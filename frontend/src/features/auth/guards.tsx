import { ShieldAlert } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, Navigate, Outlet, useLocation } from 'react-router'

import type { UserRole } from '../../api/types'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { FullPageSpinner } from '../../components/ui/misc'
import { isTransientError } from '../../lib/api'
import { useAuth } from './AuthContext'
import { homePath } from './paths'

/** Requires a Supabase session AND a PaperMark profile from the API. */
export function RequireAuth() {
  const auth = useAuth()
  const location = useLocation()

  if (auth.status === 'loading' || auth.meLoading) {
    return <FullPageSpinner label="Checking your session…" />
  }
  if (auth.status === 'signedOut') {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  }
  if (auth.meError) {
    const transient = isTransientError(auth.meError)
    return (
      <div className="mx-auto max-w-md px-4 py-16">
        <Alert
          tone={transient ? 'warning' : 'error'}
          title={transient ? 'Cannot reach PaperMark' : 'Access not available'}
        >
          {auth.meError.message}
        </Alert>
        <div className="mt-4 flex gap-2">
          {transient && <Button onClick={auth.reloadMe}>Try again</Button>}
          <Button variant="secondary" onClick={() => void auth.signOut()}>
            Sign out
          </Button>
        </div>
      </div>
    )
  }
  if (!auth.me) return <FullPageSpinner />
  return <Outlet />
}

/** Renders the nested routes only for the given role. The API enforces this independently. */
export function RequireRole({ role }: { role: UserRole }) {
  const { me } = useAuth()
  if (!me) return <FullPageSpinner />
  if (me.role !== role) {
    return (
      <div className="mx-auto max-w-md px-4 py-16 text-center">
        <ShieldAlert aria-hidden className="mx-auto h-10 w-10 text-slate-400" />
        <h1 className="mt-3 text-lg font-semibold">This area is not available to you</h1>
        <p className="mt-1 text-sm text-slate-600">
          Your account does not have access to this page.
        </p>
        <Link to={homePath(me.role)} className="mt-4 inline-block text-indigo-600 hover:underline">
          Go to your dashboard
        </Link>
      </div>
    )
  }
  return <Outlet />
}

/** `/`: send each user to their own area. */
export function HomeRedirect() {
  const auth = useAuth()
  if (auth.status === 'loading' || auth.meLoading) return <FullPageSpinner />
  if (auth.status === 'signedOut') return <Navigate to="/login" replace />
  if (auth.me) return <Navigate to={homePath(auth.me.role)} replace />
  return <RequireAuth />
}

/** Public-only pages (login): signed-in users go straight to their area. */
export function RedirectIfSignedIn({ children }: { children: ReactNode }) {
  const auth = useAuth()
  if (auth.status === 'loading') return <FullPageSpinner />
  if (auth.status === 'signedIn' && auth.me) return <Navigate to={homePath(auth.me.role)} replace />
  return <>{children}</>
}
