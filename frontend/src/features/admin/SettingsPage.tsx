import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { adminApi, type AppSettings } from '../../api/admin'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { PageHeader, Spinner } from '../../components/ui/misc'
import { TextField } from '../../components/ui/TextField'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'

/** Admin: institution-wide, non-secret settings. Secrets live in the server environment only. */
export function SettingsPage() {
  const query = useQuery({ queryKey: ['settings'], queryFn: adminApi.settings })
  if (query.isPending) return <Spinner label="Loading settings…" />
  if (query.isError) return <Alert tone="error">{(query.error as ApiError).message}</Alert>
  return <SettingsForm initial={query.data} />
}

function SettingsForm({ initial }: { initial: AppSettings }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [form, setForm] = useState({
    institution_name: initial.institution_name,
    support_email: initial.support_email ?? '',
    retention_years: String(initial.retention_years),
  })
  const years = Number(form.retention_years)
  const errors = {
    institution_name: form.institution_name.trim() ? undefined : 'Required',
    support_email: !form.support_email || /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.support_email) ? undefined : 'Enter an email address',
    retention_years: Number.isInteger(years) && years >= 1 && years <= 50 ? undefined : '1 to 50 years',
  }
  const invalid = Object.values(errors).some(Boolean)
  const save = useMutation({
    mutationFn: () =>
      adminApi.saveSettings({
        institution_name: form.institution_name.trim(),
        ...(form.support_email ? { support_email: form.support_email.trim() } : {}),
        retention_years: years,
      }),
    onSuccess: (s) => {
      qc.setQueryData(['settings'], s)
      toast.show('Settings saved', 'success')
    },
    onError: (e) => toast.show((e as ApiError).message, 'error'),
  })

  return (
    <div className="max-w-xl">
      <PageHeader title="Settings" description="Changes are recorded in the audit log." />
      <form
        className="space-y-3 rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200"
        onSubmit={(e) => {
          e.preventDefault()
          if (!invalid) save.mutate()
        }}
      >
        <TextField label="Institution name" value={form.institution_name} error={errors.institution_name} onChange={(e) => setForm({ ...form, institution_name: e.target.value })} />
        <TextField label="Support email" type="email" value={form.support_email} error={errors.support_email} onChange={(e) => setForm({ ...form, support_email: e.target.value })} />
        <TextField
          label="Retention of scripts and records (years)"
          inputMode="numeric"
          value={form.retention_years}
          error={errors.retention_years}
          hint="Used by the retention script; nothing is deleted automatically."
          onChange={(e) => setForm({ ...form, retention_years: e.target.value })}
        />
        <Button type="submit" disabled={invalid} loading={save.isPending}>
          Save
        </Button>
      </form>
      <p className="mt-4 text-sm text-slate-600">
        AI providers and approvals: <Link className="text-indigo-700 underline" to="/admin/ai">AI settings</Link>. Google accounts:{' '}
        <Link className="text-indigo-700 underline" to="/admin/integrations">Integrations</Link>.
      </p>
    </div>
  )
}
