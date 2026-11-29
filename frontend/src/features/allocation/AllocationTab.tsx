import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Layers, Plus, Split } from 'lucide-react'
import { useState } from 'react'

import { bundlesApi, type Bundle } from '../../api/bundles'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Badge, EmptyState, Spinner } from '../../components/ui/misc'
import { ProgressBar } from '../../components/ui/ProgressBar'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { useExam } from '../exams/exam-context'
import { AssignDialog, AutoSplitDialog, BundleDetailDialog, CreateBundleDialog } from './AllocationDialogs'

const BUNDLE_TONE = { open: 'neutral', assigned: 'info', in_progress: 'warning', completed: 'success' } as const

export function AllocationTab() {
  const exam = useExam()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [dialog, setDialog] = useState<
    { kind: 'create' } | { kind: 'split' } | { kind: 'assign'; bundle: Bundle } | { kind: 'view'; id: string } | null
  >(null)
  const progress = useQuery({ queryKey: ['exam-progress', exam.id], queryFn: () => bundlesApi.progress(exam.id) })
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['exam-progress', exam.id] })
    void queryClient.invalidateQueries({ queryKey: ['submissions', exam.id] })
  }
  const allocatable = exam.status === 'published' || exam.status === 'evaluating'

  if (progress.isPending) return <Spinner label="Loading allocation…" />
  if (progress.isError) return <Alert tone="error">{(progress.error as ApiError).message}</Alert>
  const p = progress.data

  return (
    <div className="space-y-6">
      {!allocatable && (
        <Alert tone="info">
          Scripts can be allocated once the exam is published{exam.status === 'draft' ? ' (it is still a draft)' : ''}.
        </Alert>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-2 text-sm">
          <Badge>{p.scripts_total} scripts</Badge>
          <Badge tone={p.scripts_ready_unbundled ? 'warning' : 'success'}>
            {p.scripts_ready_unbundled} not in a bundle
          </Badge>
          <Badge tone="info">{p.bundles.length} bundles</Badge>
        </div>
        {allocatable && (
          <div className="flex gap-2">
            <Button variant="secondary" onClick={() => setDialog({ kind: 'create' })} icon={<Plus aria-hidden className="h-4 w-4" />} disabled={p.scripts_ready_unbundled === 0}>
              New bundle
            </Button>
            <Button onClick={() => setDialog({ kind: 'split' })} icon={<Split aria-hidden className="h-4 w-4" />} disabled={p.scripts_ready_unbundled === 0}>
              Auto-split
            </Button>
          </div>
        )}
      </div>

      {p.bundles.length === 0 ? (
        <EmptyState icon={<Layers aria-hidden className="h-10 w-10" />} title="No bundles yet">
          Group validated scripts into bundles and assign each bundle to a teacher.
        </EmptyState>
      ) : (
        <div className="overflow-hidden rounded-lg bg-white shadow-sm ring-1 ring-slate-200">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-left text-slate-600">
              <tr>
                <th scope="col" className="px-4 py-3 font-medium">Bundle</th>
                <th scope="col" className="px-4 py-3 font-medium">Teacher</th>
                <th scope="col" className="px-4 py-3 font-medium">Due</th>
                <th scope="col" className="w-48 px-4 py-3 font-medium">Progress</th>
                <th scope="col" className="px-4 py-3 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {p.bundles.map((b) => (
                <tr key={b.id} className="align-top">
                  <td className="px-4 py-3">
                    <p className="font-medium">{b.name}</p>
                    <p className="text-slate-500">{b.script_count} script(s)</p>
                  </td>
                  <td className="px-4 py-3">
                    {b.teacher_name ?? <span className="text-slate-500">Not assigned</span>}
                    <div className="mt-1">
                      <Badge tone={BUNDLE_TONE[b.status]}>{b.status.replace('_', ' ')}</Badge>
                    </div>
                  </td>
                  <td className="px-4 py-3">{formatDateTime(b.due_at)}</td>
                  <td className="px-4 py-3">
                    <ProgressBar label={`${b.name} progress`} total={b.progress.total || b.script_count} submitted={b.progress.submitted} inProgress={b.progress.in_progress} />
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex justify-end gap-1">
                      <Button variant="ghost" size="sm" onClick={() => setDialog({ kind: 'view', id: b.id })}>
                        Scripts
                      </Button>
                      {allocatable && b.status !== 'completed' && (
                        <Button variant="ghost" size="sm" onClick={() => setDialog({ kind: 'assign', bundle: b })}>
                          {b.status === 'open' ? 'Assign' : 'Reassign'}
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {p.teachers.length > 0 && (
        <section>
          <h2 className="mb-2 text-base font-semibold">Teacher workload</h2>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {p.teachers.map((t) => (
              <div key={t.teacher_id} className="rounded-lg bg-white p-3 shadow-sm ring-1 ring-slate-200">
                <p className="text-sm font-medium">{t.full_name}</p>
                <p className="mb-2 text-xs text-slate-500">{t.bundles} bundle(s)</p>
                <ProgressBar label={`${t.full_name} progress`} total={t.progress.total} submitted={t.progress.submitted} inProgress={t.progress.in_progress} />
              </div>
            ))}
          </div>
        </section>
      )}

      {dialog?.kind === 'create' && (
        <CreateBundleDialog
          examId={exam.id}
          onClose={() => setDialog(null)}
          onDone={(b) => {
            setDialog(null)
            refresh()
            toast.show(`${b.name} created with ${b.script_count} script(s).`)
          }}
        />
      )}
      {dialog?.kind === 'split' && (
        <AutoSplitDialog
          examId={exam.id}
          unbundled={p.scripts_ready_unbundled}
          onClose={() => setDialog(null)}
          onDone={(bs) => {
            setDialog(null)
            refresh()
            toast.show(`${bs.length} bundle(s) created.`)
          }}
        />
      )}
      {dialog?.kind === 'assign' && (
        <AssignDialog
          bundle={dialog.bundle}
          onClose={() => setDialog(null)}
          onDone={(b) => {
            setDialog(null)
            refresh()
            toast.show(`${b.name} assigned to ${b.teacher_name}.`)
          }}
        />
      )}
      {dialog?.kind === 'view' && (
        <BundleDetailDialog bundleId={dialog.id} onClose={() => setDialog(null)} onChanged={refresh} />
      )}
    </div>
  )
}
