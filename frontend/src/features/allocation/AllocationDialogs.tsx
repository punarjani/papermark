import { useMutation, useQuery } from '@tanstack/react-query'
import { Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { bundlesApi, type Bundle } from '../../api/bundles'
import { submissionsApi } from '../../api/submissions'
import { teachersApi } from '../../api/teachers'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Badge, Spinner } from '../../components/ui/misc'
import { Modal } from '../../components/ui/Modal'
import { TextArea } from '../../components/ui/TextArea'
import { TextField } from '../../components/ui/TextField'
import type { ApiError } from '../../lib/api'

const select =
  'mt-1 block w-full rounded-md border-0 py-2 pl-3 pr-8 text-sm ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-indigo-600'

function toIso(local: string): string | null {
  return local ? new Date(local).toISOString() : null
}

function useActiveTeachers() {
  return useQuery({
    queryKey: ['teachers', 'active-options'],
    queryFn: () => teachersApi.list({ is_active: true, page_size: 100, sort: 'full_name' }),
    select: (page) => page.items,
  })
}

export function CreateBundleDialog({
  examId,
  onClose,
  onDone,
}: {
  examId: string
  onClose: () => void
  onDone: (bundle: Bundle) => void
}) {
  const [name, setName] = useState('')
  const [due, setDue] = useState('')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [error, setError] = useState<string | null>(null)
  const scripts = useQuery({
    queryKey: ['submissions', examId, 'unbundled'],
    queryFn: () => submissionsApi.list(examId, { status: 'ready', assigned: false, page_size: 100 }),
  })
  const mutation = useMutation({
    mutationFn: () =>
      bundlesApi.create(examId, { name: name.trim(), submission_ids: [...selected], due_at: toIso(due) }),
    onSuccess: onDone,
    onError: (err: ApiError) => setError(err.message),
  })
  const items = scripts.data?.items ?? []
  const toggle = (id: string) =>
    setSelected((s) => {
      const next = new Set(s)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!name.trim()) return setError('Give the bundle a name.')
    if (selected.size === 0) return setError('Select at least one script.')
    mutation.mutate()
  }

  return (
    <Modal
      open
      size="lg"
      title="New bundle"
      onClose={onClose}
      busy={mutation.isPending}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={mutation.isPending}>Cancel</Button>
          <Button type="submit" form="bundle-form" loading={mutation.isPending}>
            Create bundle ({selected.size})
          </Button>
        </>
      }
    >
      <form id="bundle-form" onSubmit={onSubmit} noValidate className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <TextField label="Bundle name" value={name} maxLength={100} onChange={(e) => setName(e.target.value)} required />
          <TextField label="Due (optional)" type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} />
        </div>
        {scripts.isPending ? (
          <Spinner />
        ) : items.length === 0 ? (
          <Alert tone="info">All validated scripts are already in bundles.</Alert>
        ) : (
          <fieldset>
            <legend className="flex w-full items-center justify-between text-sm font-medium text-slate-700">
              <span>Scripts not yet in a bundle ({items.length})</span>
              <button
                type="button"
                className="text-xs text-indigo-600 hover:underline"
                onClick={() =>
                  setSelected(selected.size === items.length ? new Set() : new Set(items.map((s) => s.id)))
                }
              >
                {selected.size === items.length ? 'Clear' : 'Select all'}
              </button>
            </legend>
            <div className="mt-2 grid max-h-64 grid-cols-2 gap-1 overflow-auto rounded-md p-2 ring-1 ring-slate-200 sm:grid-cols-3">
              {items.map((s) => (
                <label key={s.id} className="flex items-center gap-2 rounded px-2 py-1 text-sm hover:bg-slate-50">
                  <input type="checkbox" checked={selected.has(s.id)} onChange={() => toggle(s.id)} />
                  {s.register_number}
                </label>
              ))}
            </div>
            {(scripts.data?.total ?? 0) > items.length && (
              <p className="mt-1 text-xs text-slate-500">
                Showing the first {items.length}; use auto-split for larger allocations.
              </p>
            )}
          </fieldset>
        )}
      </form>
    </Modal>
  )
}

export function AutoSplitDialog({
  examId,
  unbundled,
  onClose,
  onDone,
}: {
  examId: string
  unbundled: number
  onClose: () => void
  onDone: (bundles: Bundle[]) => void
}) {
  const [mode, setMode] = useState<'teachers' | 'size'>('teachers')
  const [size, setSize] = useState('25')
  const [chosen, setChosen] = useState<Set<string>>(new Set())
  const [due, setDue] = useState('')
  const [error, setError] = useState<string | null>(null)
  const teachers = useActiveTeachers()
  const mutation = useMutation({
    mutationFn: () =>
      bundlesApi.autoSplit(
        examId,
        mode === 'size'
          ? { size: Number(size), due_at: toIso(due) }
          : { teacher_ids: [...chosen], due_at: toIso(due) },
      ),
    onSuccess: onDone,
    onError: (err: ApiError) => setError(err.message),
  })

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (mode === 'size' && !(Number.isInteger(Number(size)) && Number(size) >= 1)) {
      return setError('Enter the number of scripts per bundle.')
    }
    if (mode === 'teachers' && chosen.size === 0) return setError('Choose at least one teacher.')
    mutation.mutate()
  }

  const perTeacher = chosen.size ? Math.ceil(unbundled / chosen.size) : 0
  return (
    <Modal
      open
      size="lg"
      title="Split scripts into bundles"
      description={`${unbundled} validated script(s) are not in a bundle yet. They are split in register-number order.`}
      onClose={onClose}
      busy={mutation.isPending}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={mutation.isPending}>Cancel</Button>
          <Button type="submit" form="split-form" loading={mutation.isPending} disabled={unbundled === 0}>
            Split
          </Button>
        </>
      }
    >
      <form id="split-form" onSubmit={onSubmit} noValidate className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        <div className="flex gap-4 text-sm">
          <label className="flex items-center gap-2">
            <input type="radio" checked={mode === 'teachers'} onChange={() => setMode('teachers')} />
            Evenly across teachers (assigned immediately)
          </label>
          <label className="flex items-center gap-2">
            <input type="radio" checked={mode === 'size'} onChange={() => setMode('size')} />
            Fixed bundle size (assign later)
          </label>
        </div>
        {mode === 'size' ? (
          <TextField label="Scripts per bundle" inputMode="numeric" value={size} onChange={(e) => setSize(e.target.value)} />
        ) : teachers.isPending ? (
          <Spinner />
        ) : (
          <fieldset>
            <legend className="text-sm font-medium text-slate-700">
              Teachers {chosen.size > 0 && `(about ${perTeacher} scripts each)`}
            </legend>
            <div className="mt-2 grid max-h-56 grid-cols-1 gap-1 overflow-auto rounded-md p-2 ring-1 ring-slate-200 sm:grid-cols-2">
              {(teachers.data ?? []).map((t) => (
                <label key={t.id} className="flex items-center gap-2 rounded px-2 py-1 text-sm hover:bg-slate-50">
                  <input
                    type="checkbox"
                    checked={chosen.has(t.id)}
                    onChange={() =>
                      setChosen((s) => {
                        const next = new Set(s)
                        if (next.has(t.id)) next.delete(t.id)
                        else next.add(t.id)
                        return next
                      })
                    }
                  />
                  {t.full_name}
                  {t.department && <span className="text-xs text-slate-500">· {t.department}</span>}
                </label>
              ))}
            </div>
          </fieldset>
        )}
        <TextField label="Due (optional)" type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} />
      </form>
    </Modal>
  )
}

export function AssignDialog({
  bundle,
  onClose,
  onDone,
}: {
  bundle: Bundle
  onClose: () => void
  onDone: (bundle: Bundle) => void
}) {
  const reassigning = bundle.status !== 'open'
  const [teacher, setTeacher] = useState('')
  const [reason, setReason] = useState('')
  const [due, setDue] = useState('')
  const [error, setError] = useState<string | null>(null)
  const teachers = useActiveTeachers()
  const mutation = useMutation({
    mutationFn: () =>
      reassigning
        ? bundlesApi.reassign(bundle.id, { teacher_id: teacher, reason: reason.trim() })
        : bundlesApi.assign(bundle.id, { teacher_id: teacher, due_at: toIso(due) }),
    onSuccess: onDone,
    onError: (err: ApiError) => setError(err.message),
  })

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!teacher) return setError('Choose a teacher.')
    if (reassigning && reason.trim().length < 3) return setError('Give a reason for reassigning.')
    mutation.mutate()
  }

  const options = (teachers.data ?? []).filter((t) => t.id !== bundle.teacher_id)
  return (
    <Modal
      open
      title={reassigning ? `Reassign ${bundle.name}` : `Assign ${bundle.name}`}
      description={
        reassigning
          ? `Scripts not yet submitted by ${bundle.teacher_name ?? 'the current teacher'} move to the new teacher. Submitted evaluations stay with their author.`
          : `${bundle.script_count} script(s) will be assigned for evaluation.`
      }
      onClose={onClose}
      busy={mutation.isPending}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={mutation.isPending}>Cancel</Button>
          <Button type="submit" form="assign-form" loading={mutation.isPending}>
            {reassigning ? 'Reassign' : 'Assign'}
          </Button>
        </>
      }
    >
      <form id="assign-form" onSubmit={onSubmit} noValidate className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        <label className="block text-sm font-medium text-slate-700">
          Teacher
          <select className={select} value={teacher} onChange={(e) => setTeacher(e.target.value)}>
            <option value="">Choose…</option>
            {options.map((t) => (
              <option key={t.id} value={t.id}>
                {t.full_name}
                {t.department ? ` — ${t.department}` : ''}
              </option>
            ))}
          </select>
        </label>
        {reassigning ? (
          <TextArea label="Reason (recorded in the audit log)" rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        ) : (
          <TextField label="Due (optional)" type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} />
        )}
      </form>
    </Modal>
  )
}

export function BundleDetailDialog({
  bundleId,
  onClose,
  onChanged,
}: {
  bundleId: string
  onClose: () => void
  onChanged: () => void
}) {
  const detail = useQuery({ queryKey: ['bundle', bundleId], queryFn: () => bundlesApi.get(bundleId) })
  const [error, setError] = useState<string | null>(null)
  const remove = useMutation({
    mutationFn: (submissionId: string) => bundlesApi.removeScript(bundleId, submissionId),
    onSuccess: () => {
      void detail.refetch()
      onChanged()
    },
    onError: (err: ApiError) => setError(err.message),
  })
  const d = detail.data
  return (
    <Modal open size="lg" title={d ? d.name : 'Bundle'} onClose={onClose} footer={<Button onClick={onClose}>Close</Button>}>
      {error && <Alert tone="error">{error}</Alert>}
      {detail.isPending ? (
        <Spinner />
      ) : d ? (
        <div className="space-y-3 text-sm">
          <p>
            {d.teacher_name ? `Assigned to ${d.teacher_name}` : 'Not assigned yet'}
            {d.due_at && ` · due ${new Date(d.due_at).toLocaleString()}`}
          </p>
          <div className="max-h-80 overflow-auto rounded-md ring-1 ring-slate-200">
            <table className="min-w-full">
              <thead className="sticky top-0 bg-slate-50 text-left text-slate-600">
                <tr>
                  <th className="px-3 py-2 font-medium">Register number</th>
                  <th className="px-3 py-2 font-medium">Student</th>
                  <th className="px-3 py-2 font-medium">Evaluation</th>
                  <th className="px-3 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {d.scripts.map((s) => (
                  <tr key={s.submission_id}>
                    <td className="px-3 py-2 font-medium">{s.register_number}</td>
                    <td className="px-3 py-2">{s.student_name ?? '—'}</td>
                    <td className="px-3 py-2">
                      <Badge tone={s.assignment_status === 'submitted' ? 'success' : s.assignment_status === 'in_progress' ? 'warning' : 'neutral'}>
                        {s.assignment_status?.replace('_', ' ') ?? 'not assigned'}
                      </Badge>
                    </td>
                    <td className="px-3 py-2 text-right">
                      {(s.assignment_status === null || s.assignment_status === 'assigned') && (
                        <button
                          type="button"
                          aria-label={`Remove ${s.register_number} from the bundle`}
                          disabled={remove.isPending}
                          className="rounded p-1 text-slate-500 hover:bg-slate-100"
                          onClick={() => remove.mutate(s.submission_id)}
                        >
                          <Trash2 aria-hidden className="h-4 w-4" />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <Alert tone="error">{(detail.error as ApiError).message}</Alert>
      )}
    </Modal>
  )
}
