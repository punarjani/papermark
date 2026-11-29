import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { jobsApi, saveBlob } from '../../api/jobs'
import { resultsApi, type ResultStatus } from '../../api/results'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/ConfirmDialog'
import { Badge, EmptyState, Spinner } from '../../components/ui/misc'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { formatMarks } from '../../lib/marks'
import { useExam } from '../exams/exam-context'
import { RESULT_LABEL, RESULT_TONE } from './status'

const FILTERS: Array<{ value: ResultStatus | 'all'; label: string }> = [
  { value: 'all', label: 'All' },
  { value: 'pending_review', label: 'Under review' },
  { value: 'approved', label: 'Approved' },
  { value: 'withheld', label: 'Withheld' },
]

/** Exam tab: submitted valuations awaiting review, corrections and final approval. */
export function ResultsTab() {
  const exam = useExam()
  const qc = useQueryClient()
  const toast = useToast()
  const [filter, setFilter] = useState<ResultStatus | 'all'>('all')
  const [confirmBulk, setConfirmBulk] = useState(false)
  const [exporting, setExporting] = useState(false)
  const query = useQuery({
    queryKey: ['results', exam.id, filter],
    queryFn: () => resultsApi.list(exam.id, filter === 'all' ? undefined : filter),
  })
  const bulk = useMutation({
    mutationFn: () => resultsApi.approveBulk(exam.id),
    onSuccess: (r) => {
      setConfirmBulk(false)
      toast.show(`${r.approved} approved · ${r.skipped} left for individual review`, 'success')
      void qc.invalidateQueries({ queryKey: ['results', exam.id] })
    },
    onError: (e) => {
      setConfirmBulk(false)
      toast.show((e as ApiError).message, 'error')
    },
  })

  async function exportZip() {
    setExporting(true)
    try {
      saveBlob(await jobsApi.exportZip(exam.id, true), `${exam.code ?? 'exam'}-evaluated.zip`)
    } catch (e) {
      toast.show((e as ApiError).message, 'error')
    } finally {
      setExporting(false)
    }
  }

  if (query.isPending) return <Spinner label="Loading results…" />
  if (query.isError) return <Alert tone="error">{(query.error as ApiError).message}</Alert>
  const { items, counts } = query.data
  const pending = counts.pending_review ?? 0
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        {FILTERS.map((f) => (
          <button
            key={f.value}
            type="button"
            aria-pressed={filter === f.value}
            onClick={() => setFilter(f.value)}
            className={`rounded-full px-3 py-1 text-sm ${filter === f.value ? 'bg-indigo-600 text-white' : 'bg-white text-slate-700 ring-1 ring-slate-300'}`}
          >
            {f.label}
            {f.value !== 'all' && ` (${counts[f.value] ?? 0})`}
          </button>
        ))}
        <Button
          className="ml-auto"
          variant="secondary"
          loading={exporting}
          disabled={(counts.approved ?? 0) === 0}
          onClick={() => void exportZip()}
        >
          Download approved PDFs (ZIP)
        </Button>
        <Button disabled={pending === 0} onClick={() => setConfirmBulk(true)}>
          Approve all without corrections
        </Button>
      </div>
      {items.length === 0 ? (
        <EmptyState title="No results yet">Results appear here when teachers submit their evaluations.</EmptyState>
      ) : (
        <div className="overflow-hidden rounded-lg bg-white shadow-sm ring-1 ring-slate-200">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-left text-slate-600">
              <tr>
                <th scope="col" className="px-4 py-3 font-medium">Register number</th>
                <th scope="col" className="px-4 py-3 font-medium">Teacher</th>
                <th scope="col" className="px-4 py-3 text-right font-medium">Total</th>
                <th scope="col" className="px-4 py-3 font-medium">Status</th>
                <th scope="col" className="px-4 py-3 font-medium">Submitted</th>
                <th scope="col" className="px-4 py-3">
                  <span className="sr-only">Open</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {items.map((r) => (
                <tr key={r.id}>
                  <td className="px-4 py-3 font-medium">{r.register_number}</td>
                  <td className="px-4 py-3">{r.teacher_name ?? '—'}</td>
                  <td className="px-4 py-3 text-right tabular-nums">
                    {formatMarks(r.total)} / {formatMarks(r.max)}
                    {r.corrected && <span className="ml-1 text-xs text-indigo-700">corrected</span>}
                  </td>
                  <td className="px-4 py-3">
                    <Badge tone={RESULT_TONE[r.status]}>{RESULT_LABEL[r.status]}</Badge>
                    {r.session_status === 'reopened' && <span className="ml-1 text-xs text-amber-700">with teacher</span>}
                  </td>
                  <td className="px-4 py-3 text-slate-600">{r.submitted_at ? formatDateTime(r.submitted_at) : '—'}</td>
                  <td className="px-4 py-3 text-right">
                    <Link
                      to={`/admin/results/${r.id}`}
                      className="font-medium text-indigo-700 hover:text-indigo-900"
                      aria-label={`Review ${r.register_number}`}
                    >
                      Review
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <ConfirmDialog
        open={confirmBulk}
        title="Approve results without corrections?"
        confirmLabel="Approve"
        busy={bulk.isPending}
        onConfirm={() => bulk.mutate()}
        onCancel={() => setConfirmBulk(false)}
      >
        {pending} result(s) are under review. Results with corrections, or whose valuation was returned to the teacher,
        are left for individual review.
      </ConfirmDialog>
    </div>
  )
}
