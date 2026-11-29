import { useMutation } from '@tanstack/react-query'
import { useState, type ChangeEvent, type FormEvent } from 'react'

import { teachersApi } from '../../api/teachers'
import type { Profile } from '../../api/types'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Modal } from '../../components/ui/Modal'
import { TextField } from '../../components/ui/TextField'
import type { ApiError } from '../../lib/api'
import { validateTeacher, type FieldErrors, type Fields } from './validate'


const EMPTY: Fields = { email: '', full_name: '', employee_code: '', department: '', phone: '' }

function fromProfile(p: Profile): Fields {
  return {
    email: p.email,
    full_name: p.full_name,
    employee_code: p.employee_code ?? '',
    department: p.department ?? '',
    phone: p.phone ?? '',
  }
}

/** Server validation errors carry `details[].field`; show them next to the input. */
function serverFieldErrors(err: ApiError): FieldErrors {
  const out: FieldErrors = {}
  for (const d of err.details) {
    const name = d.field?.split('.').pop() as keyof Fields | undefined
    if (name && name in EMPTY) out[name] = d.message || err.message
  }
  return out
}

export function TeacherFormDialog({
  open,
  teacher,
  onClose,
  onSaved,
}: {
  open: boolean
  /** Edit this teacher; omit to invite a new one. */
  teacher?: Profile | null
  onClose: () => void
  onSaved: (teacher: Profile, created: boolean) => void
}) {
  const isEdit = Boolean(teacher)
  // Mounted fresh each time it opens (see TeachersPage), so state starts clean.
  const [fields, setFields] = useState<Fields>(() => (teacher ? fromProfile(teacher) : EMPTY))
  const [errors, setErrors] = useState<FieldErrors>({})
  const [formError, setFormError] = useState<string | null>(null)

  const mutation = useMutation({
    mutationFn: () => {
      const optional = (v: string) => v.trim() || null
      if (teacher) {
        return teachersApi.update(teacher.id, {
          full_name: fields.full_name.trim(),
          employee_code: optional(fields.employee_code),
          department: optional(fields.department),
          phone: optional(fields.phone),
        })
      }
      return teachersApi.invite({
        email: fields.email.trim(),
        full_name: fields.full_name.trim(),
        employee_code: optional(fields.employee_code),
        department: optional(fields.department),
        phone: optional(fields.phone),
      })
    },
    onSuccess: (saved) => onSaved(saved, !isEdit),
    onError: (err: ApiError) => {
      setErrors(serverFieldErrors(err))
      setFormError(err.message)
    },
  })

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    const found = validateTeacher(fields, isEdit)
    setErrors(found)
    setFormError(null)
    if (Object.keys(found).length === 0) mutation.mutate()
  }

  const set = (name: keyof Fields) => (e: ChangeEvent<HTMLInputElement>) =>
    setFields((f) => ({ ...f, [name]: e.target.value }))

  return (
    <Modal
      open={open}
      onClose={onClose}
      busy={mutation.isPending}
      title={isEdit ? 'Edit teacher' : 'Invite teacher'}
      description={
        isEdit
          ? undefined
          : 'The teacher receives an email with a link to choose a password. Public sign-up stays disabled.'
      }
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </Button>
          <Button type="submit" form="teacher-form" loading={mutation.isPending}>
            {isEdit ? 'Save changes' : 'Send invitation'}
          </Button>
        </>
      }
    >
      <form id="teacher-form" onSubmit={onSubmit} noValidate className="space-y-4">
        {formError && <Alert tone="error">{formError}</Alert>}
        {isEdit ? (
          <p className="text-sm text-slate-600">
            Email: <span className="font-medium text-slate-900">{teacher?.email}</span>
          </p>
        ) : (
          <TextField
            label="Email"
            type="email"
            value={fields.email}
            onChange={set('email')}
            error={errors.email}
            maxLength={320}
            required
          />
        )}
        <TextField
          label="Full name"
          value={fields.full_name}
          onChange={set('full_name')}
          error={errors.full_name}
          maxLength={200}
          required
        />
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <TextField
            label="Employee code"
            value={fields.employee_code}
            onChange={set('employee_code')}
            error={errors.employee_code}
            maxLength={50}
          />
          <TextField
            label="Department"
            value={fields.department}
            onChange={set('department')}
            error={errors.department}
            maxLength={120}
          />
        </div>
        <TextField
          label="Phone"
          type="tel"
          value={fields.phone}
          onChange={set('phone')}
          error={errors.phone}
          maxLength={30}
        />
      </form>
    </Modal>
  )
}
