import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'

import { updateMe } from '../../api/me'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { PageHeader } from '../../components/ui/misc'
import { TextField } from '../../components/ui/TextField'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { authClient } from '../../lib/auth-client'
import { useAuth } from '../auth/AuthContext'
import { MIN_PASSWORD_LENGTH, passwordProblem } from '../auth/password'

function ProfileForm() {
  const { me } = useAuth()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [fullName, setFullName] = useState(me?.full_name ?? '')
  const [phone, setPhone] = useState(me?.phone ?? '')
  const [error, setError] = useState<string | null>(null)

  const mutation = useMutation({
    mutationFn: () => updateMe({ full_name: fullName.trim(), phone: phone.trim() || null }),
    onSuccess: (updated) => {
      queryClient.setQueryData(['me', updated.id], updated)
      toast.show('Profile updated.')
    },
    onError: (err: ApiError) => setError(err.message),
  })

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    if (!fullName.trim()) {
      setError('Full name is required.')
      return
    }
    mutation.mutate()
  }

  if (!me) return null
  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {error && <Alert tone="error">{error}</Alert>}
      <dl className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
        <div>
          <dt className="text-slate-500">Email</dt>
          <dd className="font-medium">{me.email}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Role</dt>
          <dd className="font-medium">{me.role === 'admin' ? 'Administrator' : 'Teacher'}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Department</dt>
          <dd className="font-medium">{me.department ?? '—'}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Employee code</dt>
          <dd className="font-medium">{me.employee_code ?? '—'}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Last sign-in</dt>
          <dd className="font-medium">{formatDateTime(me.last_login_at)}</dd>
        </div>
      </dl>
      <p className="text-xs text-slate-500">
        Email, role, department and employee code are managed by an administrator.
      </p>
      <TextField
        label="Full name"
        value={fullName}
        maxLength={200}
        onChange={(e) => setFullName(e.target.value)}
        required
      />
      <TextField
        label="Phone"
        type="tel"
        value={phone}
        maxLength={30}
        onChange={(e) => setPhone(e.target.value)}
      />
      <Button type="submit" loading={mutation.isPending}>
        Save profile
      </Button>
    </form>
  )
}

function PasswordForm() {
  const toast = useToast()
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    const problem = passwordProblem(password, confirmation)
    setError(problem)
    if (problem) return
    setSaving(true)
    const failure = await authClient.updatePassword(password)
    setSaving(false)
    if (failure) {
      setError(failure)
      return
    }
    setPassword('')
    setConfirmation('')
    toast.show('Password changed.')
  }

  return (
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
        label="Confirm new password"
        type="password"
        autoComplete="new-password"
        value={confirmation}
        onChange={(e) => setConfirmation(e.target.value)}
        required
      />
      <Button type="submit" variant="secondary" loading={saving}>
        Change password
      </Button>
    </form>
  )
}

export function AccountPage() {
  return (
    <div className="max-w-2xl">
      <PageHeader title="My account" />
      <section className="rounded-lg bg-white p-5 shadow-sm ring-1 ring-slate-200">
        <h2 className="mb-4 text-base font-semibold">Profile</h2>
        <ProfileForm />
      </section>
      <section className="mt-6 rounded-lg bg-white p-5 shadow-sm ring-1 ring-slate-200">
        <h2 className="mb-4 text-base font-semibold">Password</h2>
        <PasswordForm />
      </section>
    </div>
  )
}
