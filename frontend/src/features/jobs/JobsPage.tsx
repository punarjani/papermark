import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { jobsApi, type JobStatus } from '../../api/jobs'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Badge, EmptyState, PageHeader, Spinner } from '../../components/ui/misc'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatDateTime } from '../../lib/format'

const TONE = { queued: 'neutral', running: 'info', succeeded: 'success', failed: 'danger', cancelled: 'warning' } as const
const TYPE_LABEL: Record<string, string> = {
  generate_evaluated_pdf: 'Evaluated PDF',
  ai_evaluate_submission: 'AI suggestions',
  ocr_submission: 'OCR',
  google_import: 'Google import',
  report_export: 'Report export',
}

/** Admin: background jobs (evaluated PDFs, AI, imports) with retry and cancel. */
export function JobsPage() {
  const qc = useQueryClient()
  const toast = useToast()
  const [status, setStatus] = useState<JobStatus | ''>('')
  const query = useQuery({
    queryKey: ['jobs', status],
    queryFn: () => jobsApi.list(status ? { status } : {}),
    refetchInterval: 10_000,
  })
  const act = useMutation({
    mutationFn: ({ id, kind }: { id: string; kind: 'retry' | 'cancel' }) =>
      kind === 'retry' ? jobsApi.retry(id) : jobsApi.cancel(id),
    onSuccess: (_, v) => {
      toast.show(v.kind === 'retry' ? 'Job queued again' : 'Job cancelled', 'success')
      void qc.invalidateQueries({ queryKey: ['jobs'] })
    },
    onError: (e) => toast.show((e as ApiError).message, 'error'),
  })

  return (
    <div>
      <PageHeader title="Background jobs" />
      <label className="mb-4 flex items-center gap-2 text-sm">
        Status
        <select
          value={status}
          onChange={(e) => setStatus(e.target.value as JobStatus | '')}
          className="rounded border border-slate-300 px-2 py-1"
        >
          <option value="">All</option>
          {(['queued', 'running', 'succeeded', 'failed', 'cancelled'] as const).map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
      </label>
      {query.isPending ? (
        <Spinner label="Loading jobs…" />
      ) : query.isError ? (
        <Alert tone="error">{(query.error as ApiError).message}</Alert>
      ) : query.data.length === 0 ? (
        <EmptyState title="No jobs">Jobs appear when scripts are submitted, approved or imported.</EmptyState>
      ) : (
        <div className="overflow-hidden rounded-lg bg-white shadow-sm ring-1 ring-slate-200">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-left text-slate-600">
              <tr>
                <th scope="col" className="px-4 py-3 font-medium">Job</th>
                <th scope="col" className="px-4 py-3 font-medium">Status</th>
                <th scope="col" className="px-4 py-3 font-medium">Attempts</th>
                <th scope="col" className="px-4 py-3 font-medium">Created</th>
                <th scope="col" className="px-4 py-3 font-medium">Error</th>
                <th scope="col" className="px-4 py-3">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {query.data.map((j) => (
                <tr key={j.id}>
                  <td className="px-4 py-3">{TYPE_LABEL[j.type] ?? j.type}</td>
                  <td className="px-4 py-3">
                    <Badge tone={TONE[j.status]}>{j.status}</Badge>
                  </td>
                  <td className="px-4 py-3 tabular-nums">
                    {j.attempts} / {j.max_attempts}
                  </td>
                  <td className="px-4 py-3 text-slate-600">{formatDateTime(j.created_at)}</td>
                  <td className="max-w-xs truncate px-4 py-3 text-xs text-red-700" title={j.last_error ?? ''}>
                    {j.last_error ?? ''}
                  </td>
                  <td className="px-4 py-3 text-right">
                    {(j.status === 'failed' || j.status === 'cancelled') && (
                      <Button size="sm" variant="secondary" onClick={() => act.mutate({ id: j.id, kind: 'retry' })}>
                        Retry
                      </Button>
                    )}
                    {j.status === 'queued' && (
                      <Button size="sm" variant="ghost" onClick={() => act.mutate({ id: j.id, kind: 'cancel' })}>
                        Cancel
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
