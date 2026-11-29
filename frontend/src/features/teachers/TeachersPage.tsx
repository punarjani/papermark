import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FileUp, Mail, Pencil, Search, UserPlus, Users } from 'lucide-react'
import { useState } from 'react'

import { teachersApi, type TeacherActionResult } from '../../api/teachers'
import type { Profile } from '../../api/types'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/ConfirmDialog'
import {
  Badge,
  EmptyState,
  PageHeader,
  Pagination,
  Spinner,
} from '../../components/ui/misc'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { useDebounced } from '../../lib/useDebounced'
import { ImportTeachersDialog } from './ImportTeachersDialog'
import { TeacherFormDialog } from './TeacherFormDialog'

const PAGE_SIZE = 25
type StatusFilter = 'all' | 'active' | 'inactive'
type Pending = { kind: 'deactivate' | 'activate' | 'resend'; teacher: Profile } | null

export function TeachersPage() {
  const toast = useToast()
  const queryClient = useQueryClient()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState<StatusFilter>('active')
  const [sort, setSort] = useState('full_name')
  const [page, setPage] = useState(1)
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<Profile | null>(null)
  const [importOpen, setImportOpen] = useState(false)
  const [pending, setPending] = useState<Pending>(null)
  const q = useDebounced(search.trim())

  const query = useQuery({
    queryKey: ['teachers', 'list', { q, status, sort, page }],
    queryFn: () =>
      teachersApi.list({
        q: q || undefined,
        is_active: status === 'all' ? undefined : status === 'active',
        sort,
        page,
        page_size: PAGE_SIZE,
      }),
    placeholderData: keepPreviousData,
  })

  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['teachers'] })

  const action = useMutation({
    mutationFn: (p: NonNullable<Pending>): Promise<TeacherActionResult> =>
      p.kind === 'deactivate'
        ? teachersApi.deactivate(p.teacher.id)
        : p.kind === 'activate'
          ? teachersApi.activate(p.teacher.id)
          : teachersApi.resendInvite(p.teacher.id),
    onSuccess: (result, p) => {
      setPending(null)
      refresh()
      if (result.auth_sync === 'failed') {
        toast.show(result.message ?? 'The login service could not be updated.', 'error')
      } else if (p.kind === 'resend') {
        toast.show(result.message ?? 'Invitation sent.')
      } else {
        toast.show(
          `${p.teacher.full_name} ${p.kind === 'deactivate' ? 'deactivated' : 'activated'}.`,
        )
      }
    },
    onError: (err: ApiError) => {
      setPending(null)
      toast.show(err.message, 'error')
    },
  })

  function openInvite() {
    setEditing(null)
    setFormOpen(true)
  }

  function openEdit(t: Profile) {
    setEditing(t)
    setFormOpen(true)
  }

  const data = query.data
  const filtersActive = Boolean(q) || status !== 'active'

  return (
    <div>
      <PageHeader
        title="Teachers"
        description="Invite teachers, keep their details up to date and control their access."
        actions={
          <>
            <Button
              variant="secondary"
              onClick={() => setImportOpen(true)}
              icon={<FileUp aria-hidden className="h-4 w-4" />}
            >
              Import CSV
            </Button>
            <Button onClick={openInvite} icon={<UserPlus aria-hidden className="h-4 w-4" />}>
              Invite teacher
            </Button>
          </>
        }
      />

      <div className="mb-4 flex flex-wrap items-end gap-3">
        <div className="relative min-w-64 flex-1">
          <label htmlFor="teacher-search" className="sr-only">
            Search teachers
          </label>
          <Search aria-hidden className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            id="teacher-search"
            type="search"
            placeholder="Search by name, email or employee code"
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
              setStatus(e.target.value as StatusFilter)
              setPage(1)
            }}
            className="rounded-md border-0 py-2 pl-3 pr-8 text-sm ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-indigo-600"
          >
            <option value="active">Active</option>
            <option value="inactive">Deactivated</option>
            <option value="all">All</option>
          </select>
        </label>
        <label className="text-sm text-slate-700">
          <span className="mb-1 block">Sort by</span>
          <select
            value={sort}
            onChange={(e) => {
              setSort(e.target.value)
              setPage(1)
            }}
            className="rounded-md border-0 py-2 pl-3 pr-8 text-sm ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-indigo-600"
          >
            <option value="full_name">Name (A–Z)</option>
            <option value="-full_name">Name (Z–A)</option>
            <option value="department">Department</option>
            <option value="-last_login_at">Last sign-in</option>
            <option value="-created_at">Newest first</option>
          </select>
        </label>
      </div>

      {query.isError && <Alert tone="error">{(query.error as ApiError).message}</Alert>}
      {query.isPending ? (
        <Spinner label="Loading teachers…" />
      ) : data && data.total === 0 ? (
        <EmptyState
          icon={<Users aria-hidden className="h-10 w-10" />}
          title={filtersActive ? 'No teachers match these filters' : 'No teachers yet'}
          action={
            !filtersActive && (
              <Button onClick={openInvite} icon={<UserPlus aria-hidden className="h-4 w-4" />}>
                Invite the first teacher
              </Button>
            )
          }
        >
          {!filtersActive && 'Invite teachers one by one or import a CSV file.'}
        </EmptyState>
      ) : (
        data && (
          <div className="overflow-hidden rounded-lg bg-white shadow-sm ring-1 ring-slate-200">
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-sm">
                <thead className="bg-slate-50 text-left text-slate-600">
                  <tr>
                    <th scope="col" className="px-4 py-3 font-medium">Name</th>
                    <th scope="col" className="px-4 py-3 font-medium">Employee code</th>
                    <th scope="col" className="px-4 py-3 font-medium">Department</th>
                    <th scope="col" className="px-4 py-3 font-medium">Status</th>
                    <th scope="col" className="px-4 py-3 font-medium">Last sign-in</th>
                    <th scope="col" className="px-4 py-3 text-right font-medium">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {data.items.map((t) => (
                    <tr key={t.id} className="align-top">
                      <td className="px-4 py-3">
                        <p className="font-medium text-slate-900">{t.full_name}</p>
                        <p className="text-slate-500">{t.email}</p>
                      </td>
                      <td className="px-4 py-3">{t.employee_code ?? '—'}</td>
                      <td className="px-4 py-3">{t.department ?? '—'}</td>
                      <td className="px-4 py-3">
                        {t.is_active ? (
                          t.last_login_at ? (
                            <Badge tone="success">Active</Badge>
                          ) : (
                            <Badge tone="warning">Invited</Badge>
                          )
                        ) : (
                          <Badge tone="danger">Deactivated</Badge>
                        )}
                      </td>
                      <td className="px-4 py-3 text-slate-600">{formatDateTime(t.last_login_at)}</td>
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1">
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => openEdit(t)}
                            icon={<Pencil aria-hidden className="h-4 w-4" />}
                            aria-label={`Edit ${t.full_name}`}
                          >
                            Edit
                          </Button>
                          {t.is_active && !t.last_login_at && (
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => setPending({ kind: 'resend', teacher: t })}
                              icon={<Mail aria-hidden className="h-4 w-4" />}
                              aria-label={`Resend invitation to ${t.full_name}`}
                            >
                              Resend
                            </Button>
                          )}
                          <Button
                            variant="ghost"
                            size="sm"
                            className={t.is_active ? 'text-red-700' : ''}
                            onClick={() =>
                              setPending({
                                kind: t.is_active ? 'deactivate' : 'activate',
                                teacher: t,
                              })
                            }
                            aria-label={`${t.is_active ? 'Deactivate' : 'Activate'} ${t.full_name}`}
                          >
                            {t.is_active ? 'Deactivate' : 'Activate'}
                          </Button>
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

      {formOpen && (
        <TeacherFormDialog
          key={editing?.id ?? 'new'}
          open
          teacher={editing}
          onClose={() => setFormOpen(false)}
          onSaved={(t, created) => {
            setFormOpen(false)
            refresh()
            toast.show(created ? `Invitation sent to ${t.email}.` : 'Teacher updated.')
          }}
        />
      )}
      {importOpen && (
        <ImportTeachersDialog
          open
          onClose={() => setImportOpen(false)}
          onImported={(r) => {
            refresh()
            toast.show(`${r.created} teacher(s) invited.`)
          }}
        />
      )}
      <ConfirmDialog
        open={pending !== null}
        title={
          pending?.kind === 'deactivate'
            ? 'Deactivate teacher?'
            : pending?.kind === 'activate'
              ? 'Activate teacher?'
              : 'Resend invitation?'
        }
        confirmLabel={
          pending?.kind === 'deactivate'
            ? 'Deactivate'
            : pending?.kind === 'activate'
              ? 'Activate'
              : 'Resend'
        }
        tone={pending?.kind === 'deactivate' ? 'danger' : 'primary'}
        busy={action.isPending}
        onCancel={() => setPending(null)}
        onConfirm={() => pending && action.mutate(pending)}
      >
        {pending?.kind === 'deactivate' && (
          <>
            <strong>{pending.teacher.full_name}</strong> will be signed out of PaperMark on their
            next request and cannot sign in again until reactivated. Their past work is kept.
          </>
        )}
        {pending?.kind === 'activate' && (
          <>
            <strong>{pending.teacher.full_name}</strong> will be able to sign in again.
          </>
        )}
        {pending?.kind === 'resend' && (
          <>
            A new invitation email will be sent to <strong>{pending.teacher.email}</strong>.
          </>
        )}
      </ConfirmDialog>
    </div>
  )
}
