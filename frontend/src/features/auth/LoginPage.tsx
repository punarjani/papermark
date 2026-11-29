import { useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'

import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { TextField } from '../../components/ui/TextField'
import { authClient } from '../../lib/auth-client'
import { useAuth } from './AuthContext'
import { AuthLayout } from './AuthLayout'

function safeRedirect(from: unknown): string | null {
  // Only same-app paths; never an absolute or protocol-relative URL (open redirect).
  return typeof from === 'string' && from.startsWith('/') && !from.startsWith('//') ? from : null
}

export function LoginPage() {
  const auth = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const from = safeRedirect((location.state as { from?: unknown } | null)?.from)

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    if (!email.trim() || !password) {
      setError('Enter your email and password.')
      return
    }
    setSubmitting(true)
    const failure = await authClient.signIn(email.trim(), password)
    setSubmitting(false)
    if (failure) setError(failure)
    else navigate(from ?? '/', { replace: true })
  }

  // Signed in with Supabase but PaperMark refused the account (no profile / deactivated).
  if (auth.status === 'signedIn' && auth.meError) {
    return (
      <AuthLayout title="Sign in">
        <Alert tone="error" title="Access not available">
          {auth.meError.message}
        </Alert>
        <Button className="mt-4 w-full" variant="secondary" onClick={() => void auth.signOut()}>
          Sign out
        </Button>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout
      title="Sign in"
      subtitle="Accounts are created by your administrator."
      footer={
        <Link to="/forgot-password" className="text-indigo-600 hover:underline">
          Forgot your password?
        </Link>
      }
    >
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {auth.sessionExpired && !error && (
          <Alert tone="warning">Your session has ended. Please sign in again.</Alert>
        )}
        {error && <Alert tone="error">{error}</Alert>}
        <TextField
          label="Email"
          type="email"
          autoComplete="username"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          required
        />
        <TextField
          label="Password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />
        <Button type="submit" className="w-full" loading={submitting}>
          Sign in
        </Button>
      </form>
    </AuthLayout>
  )
}
