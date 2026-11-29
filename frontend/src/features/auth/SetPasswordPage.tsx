import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'

import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { FullPageSpinner } from '../../components/ui/misc'
import { TextField } from '../../components/ui/TextField'
import { authClient } from '../../lib/auth-client'
import { useAuth } from './AuthContext'
import { AuthLayout } from './AuthLayout'
import { linkError } from './link-error'
import { MIN_PASSWORD_LENGTH, passwordProblem } from './password'

/**
 * Landing page for invite and password-recovery emails. supabase-js reads the tokens from
 * the URL and starts a session; the user then chooses a password.
 */
export function SetPasswordPage() {
  const auth = useAuth()
  const navigate = useNavigate()
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [urlError] = useState(() => linkError(window.location.hash))

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    const problem = passwordProblem(password, confirmation)
    setError(problem)
    if (problem) return
    setSubmitting(true)
    const failure = await authClient.updatePassword(password)
    setSubmitting(false)
    if (failure) setError(failure)
    else navigate('/', { replace: true })
  }

  if (auth.status === 'loading') return <FullPageSpinner label="Opening your link…" />

  if (urlError || auth.status === 'signedOut') {
    return (
      <AuthLayout
        title="Link not valid"
        footer={
          <Link to="/forgot-password" className="text-indigo-600 hover:underline">
            Request a new password reset
          </Link>
        }
      >
        <Alert tone="error">
          {urlError ??
            'This link is invalid or has expired. Ask your administrator for a new invitation.'}
        </Alert>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout
      title="Choose your password"
      subtitle={auth.session?.user.email ? `For ${auth.session.user.email}` : undefined}
    >
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        <TextField
          label="New password"
          type="password"
          autoComplete="new-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          hint={`At least ${MIN_PASSWORD_LENGTH} characters, with letters and numbers.`}
          required
        />
        <TextField
          label="Confirm password"
          type="password"
          autoComplete="new-password"
          value={confirmation}
          onChange={(e) => setConfirmation(e.target.value)}
          required
        />
        <Button type="submit" className="w-full" loading={submitting}>
          Save password
        </Button>
      </form>
    </AuthLayout>
  )
}
