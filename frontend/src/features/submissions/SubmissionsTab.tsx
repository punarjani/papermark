import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, ExternalLink, FileStack, Pencil, Search, Trash2, Upload } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { submissionsApi, type Submission, type SubmissionStatus } from '../../api/submissions'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/ConfirmDialog'
import { Badge, EmptyState, Pagination, Spinner } from '../../components/ui/misc'
import { Modal } from '../../components/ui/Modal'
import { TextField } from '../../components/ui/TextField'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatBytes, REGISTER_NUMBER } from '../../lib/upload'
import { useDebounced } from '../../lib/useDebounced'
import { useExam } from '../exams/exam-context'
import { UploadDialog } from './UploadDialog'

const PAGE_SIZE = 50
const STATUS: Record<SubmissionStatus, { label: string; tone: 'neutral' | 'success' | 'warning' | 'danger' | 'info' }> = {
  uploading: { label: 'Uploading', tone: 'neutral' },
  validating: { label: 'Checking', tone: 'neutral' },
  ready: { label: 'Ready', tone: 'success' },
  rejected: { label: 'Rejected', tone: 'danger' },
  assigned: { label: 'Assigned', tone: 'info' },
  in_evaluation: { label: 'In evaluation', tone: 'warning' },
  evaluated: { label: 'Evaluated', tone: 'info' },
  under_review: { label: 'Under review', tone: 'warning' },
  approved: { label: 'Approved', tone: 'success' },
}
import { GoogleImportPanel } from '../integrations/GoogleImportPanel'

const UPLOADABLE = ['draft', 'published', 'evaluating']

function EditDialog({ submission, onClose, onSaved }: { submission: Submission; onClose: () => void; onSaved: () => void }) {
  const [register, setRegister] = useState(submission.register_number)
  const [name, setName] = useState(submission.student_name ?? '')
  const [error, setError] = useState<string | null>(null)
  const mutation = useMutation({
    mutationFn: () =>
      submissionsApi.update(submission.id, { register_number: register.trim(), student_name: name.trim() || null }),
    onSuccess: onSaved,
    onError: (err: ApiError) => setError(err.message),
  })
  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!REGISTER_NUMBER.test(register.trim())) {
      setError('Register number: letters, digits and / _ . - only.')
      return
    }
    mutation.mutate()
  }
  return (
    <Modal
      open
      title="Edit script details"
      onClose={onClose}
      busy={mutation.isPending}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={mutation.isPending}>Cancel</Button>
          <Button type="submit" form="submission-form" loading={mutation.isPending}>Save</Button>
        </>
      }
    >
      <form id="submission-form" onSubmit={onSubmit} noValidate className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        <TextField label="Register number" value={register} maxLength={50} onChange={(e) => setRegister(e.target.value)} required />
        <TextField label="Student name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
      </form>
    </Modal>
  )
}

export function SubmissionsTab() {
  const exam = useExam()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState<'' | SubmissionStatus>('')
  const [page, setPage] = useState(1)
  const [uploading, setUploading] = useState(false)
  const [editing, setEditing] = useState<Submission | null>(null)
  const [deleting, setDeleting] = useState<Submission | null>(null)
  const q = useDebounced(search.trim())

  const query = useQuery({
    queryKey: ['submissions', exam.id, { q, status, page }],
    queryFn: () =>
      submissionsApi.list(exam.id, { q: q || undefined, status: status || undefined, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  })
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['submissions', exam.id] })

  const open = useMutation({
    mutationFn: (id: string) => submissionsApi.fileUrl(id),
    onSuccess: ({ url }) => window.open(url, '_blank', 'noopener,noreferrer'),
    onError: (err: ApiError) => toast.show(err.message, 'error'),
  })
  const remove = useMutation({
    mutationFn: (id: string) => submissionsApi.remove(id),
    onSuccess: () => {
      setDeleting(null)
      refresh()
      toast.show('Script removed.')
    },
    onError: (err: ApiError) => {
      setDeleting(null)
      toast.show(err.message, 'error')
    },
  })

  const data = query.data
  const counts = data?.counts ?? {}
  const total = Object.values(counts).reduce((a, b) => a + (b ?? 0), 0)
  const canUpload = UPLOADABLE.includes(exam.status)

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-2 text-sm">
          <Badge>{total} scripts</Badge>
          {(['ready', 'rejected', 'uploading'] as const).map((s) =>
            counts[s] ? (
              <Badge key={s} tone={STATUS[s].tone}>
                {counts[s]} {STATUS[s].label.toLowerCase()}
              </Badge>
            ) : null,
          )}
        </div>
        {canUpload && (
          <Button onClick={() => setUploading(true)} icon={<Upload aria-hidden className="h-4 w-4" />}>
            Upload scripts
          </Button>
        )}
      </div>

      <div className="mb-4 flex flex-wrap items-end gap-3">
        <div className="relative min-w-64 flex-1">
          <label htmlFor="script-search" className="sr-only">Search scripts</label>
          <Search aria-hidden className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            id="script-search"
            type="search"
            placeholder="Search by register number or name"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setPage(1)
            }}
            className="block w-full rounded-md border-0 py-2 pl-9 pr-3 text-sm shadow-sm ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-indigo-600"
          />
        </div>
        <label className="text-sm text-slate-700">
          <span className="mb-1 block">Status</span>
          <select
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as '' | SubmissionStatus)
              setPage(1)
            }}
            className="rounded-md border-0 py-2 pl-3 pr-8 text-sm ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-indigo-600"
          >
            <option value="">All</option>
            {(Object.keys(STATUS) as SubmissionStatus[]).map((s) => (
              <option key={s} value={s}>{STATUS[s].label}</option>
            ))}
          </select>
        </label>
      </div>

      {query.isError && <Alert tone="error">{(query.error as ApiError).message}</Alert>}
      {query.isPending ? (
        <Spinner label="Loading scripts…" />
      ) : data && data.total === 0 ? (
        <EmptyState
          icon={<FileStack aria-hidden className="h-10 w-10" />}
          title={q || status ? 'No scripts match these filters' : 'No answer scripts yet'}
          action={
            canUpload && !q && !status && (
              <Button onClick={() => setUploading(true)} icon={<Upload aria-hidden className="h-4 w-4" />}>
                Upload scripts
              </Button>
            )
          }
        >
          {!canUpload && !q && !status && `Scripts cannot be uploaded to a ${exam.status.replace('_', ' ')} exam.`}
        </EmptyState>
      ) : (
        data && (
          <div className="overflow-hidden rounded-lg bg-white shadow-sm ring-1 ring-slate-200">
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-sm">
                <thead className="bg-slate-50 text-left text-slate-600">
                  <tr>
                    <th scope="col" className="px-4 py-3 font-medium">Register number</th>
                    <th scope="col" className="px-4 py-3 font-medium">Student</th>
                    <th scope="col" className="px-4 py-3 text-right font-medium">Pages</th>
                    <th scope="col" className="px-4 py-3 text-right font-medium">Size</th>
                    <th scope="col" className="px-4 py-3 font-medium">Status</th>
                    <th scope="col" className="px-4 py-3 text-right font-medium">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {data.items.map((s) => (
                    <tr key={s.id} className="align-top">
                      <td className="px-4 py-3 font-medium">{s.register_number}</td>
                      <td className="px-4 py-3">{s.student_name ?? '—'}</td>
                      <td className="px-4 py-3 text-right tabular-nums">{s.page_count ?? '—'}</td>
                      <td className="px-4 py-3 text-right tabular-nums">{formatBytes(s.file_size_bytes)}</td>
                      <td className="px-4 py-3">
                        <Badge tone={STATUS[s.status].tone}>{STATUS[s.status].label}</Badge>
                        {s.rejection_reason && <p className="mt-1 text-xs text-red-700">{s.rejection_reason}</p>}
                        {s.duplicate_of.length > 0 && (
                          <p className="mt-1 flex items-center gap-1 text-xs text-amber-700">
                            <Copy aria-hidden className="h-3 w-3" />
                            Identical file uploaded {s.duplicate_of.length} more time(s)
                          </p>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1">
                          {s.page_count && (
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => open.mutate(s.id)}
                              icon={<ExternalLink aria-hidden className="h-4 w-4" />}
                              aria-label={`Open the PDF of ${s.register_number}`}
                            >
                              View
                            </Button>
                          )}
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setEditing(s)}
                            icon={<Pencil aria-hidden className="h-4 w-4" />}
                            aria-label={`Edit ${s.register_number}`}
                          >
                            Edit
                          </Button>
                          {['uploading', 'rejected', 'ready'].includes(s.status) && (
                            <Button
                              variant="ghost"
                              size="sm"
                              className="text-red-700"
                              onClick={() => setDeleting(s)}
                              icon={<Trash2 aria-hidden className="h-4 w-4" />}
                              aria-label={`Remove ${s.register_number}`}
                            >
                              Remove
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </div>
        )
      )}

      {uploading && (
        <UploadDialog
          examId={exam.id}
          onClose={() => setUploading(false)}
          onFinished={(ready) => {
            refresh()
            if (ready) toast.show(`${ready} script(s) uploaded and validated.`)
          }}
        />
      )}
      {editing && (
        <EditDialog
          submission={editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null)
            refresh()
            toast.show('Script details updated.')
          }}
        />
      )}
      <ConfirmDialog
        open={deleting !== null}
        title="Remove this script?"
        confirmLabel="Remove"
        tone="danger"
        busy={remove.isPending}
        onCancel={() => setDeleting(null)}
        onConfirm={() => deleting && remove.mutate(deleting.id)}
      >
        The submission for <strong>{deleting?.register_number}</strong> is removed from this exam. A
        validated original stays in private storage under the retention policy.
      </ConfirmDialog>
      <GoogleImportPanel examId={exam.id} canUpload={canUpload} />
    </div>
  )
}
