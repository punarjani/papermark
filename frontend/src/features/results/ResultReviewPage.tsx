import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useParams } from 'react-router'

import { examsApi } from '../../api/exams'
import { jobsApi } from '../../api/jobs'
import { evaluationApi, resultsApi, type Correction, type ResultDetail } from '../../api/results'
import type { SessionBundle } from '../../api/workspace'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/ConfirmDialog'
import { Badge, Spinner } from '../../components/ui/misc'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { formatMarks } from '../../lib/marks'
import { markError } from '../workspace/marks-preview'
import { Workspace } from '../workspace/WorkspacePage'
import { ReasonDialog } from './ReasonDialog'
import { RESULT_LABEL, RESULT_TONE } from './status'

/** Route: /admin/results/:resultId — the evaluated script (read-only) with review actions. */
export function ResultReviewPage() {
  const { resultId = '' } = useParams()
  const result = useQuery({ queryKey: ['result', resultId], queryFn: () => resultsApi.get(resultId), refetchOnWindowFocus: false })
  const examId = result.data?.exam_id
  const structure = useQuery({
    queryKey: ['structure', examId],
    queryFn: () => examsApi.structure(examId ?? ''),
    enabled: Boolean(examId),
  })
  if (result.isPending || (examId && structure.isPending)) return <Spinner label="Loading result…" />
  if (result.isError) return <Alert tone="error">{(result.error as ApiError).message}</Alert>
  if (structure.isError) return <Alert tone="error">{(structure.error as ApiError).message}</Alert>
  const r = result.data
  if (!r.session || !r.file_url || !structure.data) return <Alert tone="error">The evaluated script is not available.</Alert>

  const bundle: SessionBundle = {
    session: r.session,
    file_url: r.file_url,
    file_url_expires_in: r.file_url_expires_in,
    register_number: r.register_number,
    exam_id: r.exam_id,
    exam_title: r.exam_title,
    marks_step: r.marks_step,
    pages: r.pages,
    structure: structure.data,
    marks: { session_id: r.session.id, version: r.session.version, marks: [], totals: r.totals, unmarked_question_ids: [] },
    annotations: r.annotations,
    read_only: true,
  }
  return (
    <Workspace
      bundle={bundle}
      onReload={() => void result.refetch()}
      backTo={`/admin/exams/${r.exam_id}/results`}
      title={`Review ${r.register_number}`}
      sidebar={<ReviewPanel result={r} />}
    />
  )
}

/** Download the latest evaluated PDF (signed, audited) or queue a regeneration. */
function EvaluatedPdfActions({ submissionId, canRegenerate }: { submissionId: string; canRegenerate: boolean }) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  async function open() {
    setBusy(true)
    try {
      const { url } = await jobsApi.evaluatedPdfUrl(submissionId)
      window.open(url, '_blank', 'noopener,noreferrer')
    } catch (e) {
      toast.show((e as ApiError).message, 'error')
    } finally {
      setBusy(false)
    }
  }
  async function regenerate() {
    try {
      await jobsApi.regeneratePdf(submissionId)
      toast.show('Evaluated PDF queued for regeneration', 'success')
    } catch (e) {
      toast.show((e as ApiError).message, 'error')
    }
  }
  return (
    <div className="mt-4 flex gap-2">
      <Button size="sm" variant="secondary" loading={busy} onClick={() => void open()}>
        Evaluated PDF
      </Button>
      {canRegenerate && (
        <Button size="sm" variant="ghost" onClick={() => void regenerate()}>
          Regenerate
        </Button>
      )}
    </div>
  )
}

type Dialog = null | 'approve' | 'withhold' | 'reopen-result' | 'reopen-session'

export function ReviewPanel({ result: r }: { result: ResultDetail }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [edits, setEdits] = useState<Record<string, { value: string; na: boolean; reason: string }>>({})
  const [dialog, setDialog] = useState<Dialog>(null)
  const [error, setError] = useState<string | null>(null)
  const editable = r.status === 'pending_review' && r.session?.status === 'submitted'
  const ai = new Map((r.ai_suggestions ?? []).filter((a) => a.status === 'completed').map((a) => [a.exam_question_id, a]))
  const refresh = () => qc.invalidateQueries({ queryKey: ['result', r.id] })

  const changed: Correction[] = Object.entries(edits).flatMap(([qid, e]) => {
    const m = r.marks.find((x) => x.exam_question_id === qid)
    if (!m) return []
    const value = e.na ? null : e.value.trim() === '' ? null : e.value.trim()
    const same = e.na === m.not_attempted && (value === null ? m.awarded_marks === null : formatMarks(value) === formatMarks(m.awarded_marks))
    return same ? [] : [{ exam_question_id: qid, awarded_marks: value, not_attempted: e.na, correction_reason: e.reason.trim() }]
  })
  const invalid = changed.some((c) => {
    const m = r.marks.find((x) => x.exam_question_id === c.exam_question_id)!
    return !c.correction_reason || (c.awarded_marks !== null && markError(c.awarded_marks, m.max_marks, r.marks_step) !== null)
  })

  const save = useMutation({
    mutationFn: () => resultsApi.correct(r.id, r.version, changed),
    onSuccess: (out) => {
      qc.setQueryData(['result', r.id], out)
      setEdits({})
      toast.show(`Corrections saved · total ${formatMarks(out.total)}`, 'success')
    },
    onError: (e) => setError((e as ApiError).message),
  })
  const action = useMutation({
    mutationFn: async ({ kind, reason }: { kind: Exclude<Dialog, null>; reason?: string }) => {
      if (kind === 'approve') return resultsApi.approve(r.id, r.version)
      if (kind === 'withhold') return resultsApi.withhold(r.id, reason ?? '')
      if (kind === 'reopen-result') return resultsApi.reopen(r.id, reason ?? '')
      await evaluationApi.reopenSession(r.session?.id ?? '', reason ?? '')
    },
    onSuccess: (_, v) => {
      setDialog(null)
      toast.show(
        { approve: 'Result approved', withhold: 'Result withheld', 'reopen-result': 'Result reopened for review', 'reopen-session': 'Valuation returned to the teacher' }[v.kind],
        'success',
      )
      void refresh()
    },
    onError: (e) => {
      setDialog(null)
      setError((e as ApiError).message)
    },
  })

  return (
    <section aria-label="Review" className="p-3 text-sm">
      <div className="flex items-center justify-between">
        <Badge tone={RESULT_TONE[r.status]}>{RESULT_LABEL[r.status]}</Badge>
        <span className="text-lg font-semibold tabular-nums" data-testid="result-total">
          {formatMarks(r.total)} / {formatMarks(r.totals.max)}
        </span>
      </div>
      <dl className="mt-2 grid grid-cols-2 gap-x-2 text-xs text-slate-600">
        <dt>Student</dt>
        <dd>{r.student_name ?? '—'}</dd>
        <dt>Teacher</dt>
        <dd>{r.teacher_name ?? '—'}</dd>
        <dt>Valuation</dt>
        <dd>{r.session?.status === 'submitted' ? 'Submitted' : 'Returned to teacher'}</dd>
        {r.approved_at && (
          <>
            <dt>Approved</dt>
            <dd>{formatDateTime(r.approved_at)}</dd>
          </>
        )}
        {r.withheld_reason && (
          <>
            <dt>Withheld</dt>
            <dd>{r.withheld_reason}</dd>
          </>
        )}
      </dl>
      {error && (
        <div className="mt-2">
          <Alert tone="error">{error}</Alert>
        </div>
      )}
      <table className="mt-3 w-full text-left">
        <thead className="text-xs text-slate-500">
          <tr>
            <th className="py-1">Q</th>
            <th className="py-1 text-right">Teacher</th>
            <th className="py-1 text-right">Final</th>
          </tr>
        </thead>
        <tbody>
          {r.marks.map((m) => {
            const e = edits[m.exam_question_id]
            const value = e ? e.value : m.not_attempted ? '' : formatMarks(m.awarded_marks).replace('—', '')
            const err = e && !e.na ? markError(e.value, m.max_marks, r.marks_step) : null
            return (
              <tr key={m.exam_question_id} className="border-t border-slate-100 align-top">
                <td className="py-1 font-medium">
                  {m.number}
                  <span className="block text-xs font-normal text-slate-500">/ {formatMarks(m.max_marks)}</span>
                </td>
                <td className="py-1 text-right tabular-nums">
                  {m.teacher_not_attempted ? 'NA' : formatMarks(m.teacher_awarded)}
                  {ai.get(m.exam_question_id) && (
                    <span className="block text-xs text-indigo-700" title="AI suggestion and the teacher's decision">
                      AI {formatMarks(ai.get(m.exam_question_id)?.suggested_marks ?? null)} · {ai.get(m.exam_question_id)?.decision}
                    </span>
                  )}
                  {m.teacher_comment && <span className="block text-xs text-slate-500">{m.teacher_comment}</span>}
                </td>
                <td className="py-1 text-right">
                  <input
                    aria-label={`Final marks for ${m.number}`}
                    disabled={!editable || e?.na}
                    value={e?.na ? '' : value}
                    inputMode="decimal"
                    onChange={(ev) => setEdits({ ...edits, [m.exam_question_id]: { value: ev.target.value, na: false, reason: e?.reason ?? '' } })}
                    className={`w-16 rounded border px-1 py-0.5 text-right tabular-nums ${err ? 'border-red-500' : m.source === 'admin_correction' ? 'border-indigo-400 bg-indigo-50' : 'border-slate-300'}`}
                  />
                  {m.source === 'admin_correction' && !e && (
                    <span className="block text-xs text-indigo-700" title={m.correction_reason ?? ''}>
                      corrected
                    </span>
                  )}
                  {err && <span className="block text-xs text-red-600">{err}</span>}
                  {e && (
                    <input
                      aria-label={`Reason for correcting ${m.number}`}
                      placeholder="Reason (required)"
                      maxLength={1000}
                      value={e.reason}
                      onChange={(ev) => setEdits({ ...edits, [m.exam_question_id]: { ...e, reason: ev.target.value } })}
                      className="mt-1 w-full rounded border border-slate-300 px-1 py-0.5 text-xs"
                    />
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      {editable && (
        <Button
          className="mt-3 w-full"
          variant="secondary"
          disabled={changed.length === 0 || invalid}
          loading={save.isPending}
          onClick={() => {
            setError(null)
            save.mutate()
          }}
        >
          Save corrections{changed.length ? ` (${changed.length})` : ''}
        </Button>
      )}
      <div className="mt-3 grid gap-2">
        {r.status !== 'approved' && (
          <Button disabled={r.session?.status !== 'submitted' || changed.length > 0} onClick={() => setDialog('approve')}>
            Approve final marks
          </Button>
        )}
        {r.status === 'pending_review' && (
          <Button variant="secondary" onClick={() => setDialog('withhold')}>
            Withhold
          </Button>
        )}
        {r.status !== 'pending_review' && (
          <Button variant="secondary" onClick={() => setDialog('reopen-result')}>
            Reopen result
          </Button>
        )}
        {r.status !== 'approved' && r.session?.status === 'submitted' && (
          <Button variant="ghost" onClick={() => setDialog('reopen-session')}>
            Return valuation to teacher
          </Button>
        )}
      </div>
      <EvaluatedPdfActions submissionId={r.submission_id} canRegenerate={r.session?.status === 'submitted'} />
      {r.history.length > 0 && (
        <details className="mt-4">
          <summary className="cursor-pointer text-xs font-medium text-slate-700">History ({r.history.length})</summary>
          <ol className="mt-1 space-y-1 text-xs text-slate-600">
            {r.history.map((h) => (
              <li key={h.id}>
                {formatDateTime(h.changed_at)} · Q{r.marks.find((m) => m.exam_question_id === h.exam_question_id)?.number ?? '?'}:{' '}
                {h.old_not_attempted ? 'NA' : formatMarks(h.old_awarded)} → {h.new_not_attempted ? 'NA' : formatMarks(h.new_awarded)} ({h.source.replace('_', ' ')})
                {h.reason ? ` — ${h.reason}` : ''}
              </li>
            ))}
          </ol>
        </details>
      )}
      <ConfirmDialog
        open={dialog === 'approve'}
        title="Approve final marks?"
        confirmLabel="Approve"
        busy={action.isPending}
        onConfirm={() => action.mutate({ kind: 'approve' })}
        onCancel={() => setDialog(null)}
      >
        Final total {formatMarks(r.total)} / {formatMarks(r.totals.max)}. Approved results are read-only until reopened.
      </ConfirmDialog>
      {(['withhold', 'reopen-result', 'reopen-session'] as const).map((kind) => (
        <ReasonDialog
          key={kind}
          open={dialog === kind}
          title={{ withhold: 'Withhold this result?', 'reopen-result': 'Reopen this result?', 'reopen-session': 'Return the valuation to the teacher?' }[kind]}
          description={
            {
              withhold: 'The result stays unpublished until it is reopened or approved.',
              'reopen-result': 'The result returns to review and can be corrected again.',
              'reopen-session': 'The teacher can change marks and annotations and must submit again. Their resubmission replaces corrections made here.',
            }[kind]
          }
          confirmLabel={{ withhold: 'Withhold', 'reopen-result': 'Reopen result', 'reopen-session': 'Return to teacher' }[kind]}
          tone={kind === 'withhold' ? 'danger' : 'primary'}
          busy={action.isPending}
          onConfirm={(reason) => action.mutate({ kind, reason })}
          onCancel={() => setDialog(null)}
        />
      ))}
    </section>
  )
}
