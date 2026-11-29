import { useState } from 'react'

import { evaluationApi, type SubmitProblem } from '../../api/results'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/ConfirmDialog'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatMarks } from '../../lib/marks'
import type { WorkspaceModel } from './useWorkspace'

/**
 * Submit a valuation: save everything, ask the API to validate (it is authoritative), confirm,
 * then submit with the current version. After submitting the session is read-only.
 */
export function SubmitPanel({ sessionId, model, onSubmitted }: { sessionId: string; model: WorkspaceModel; onSubmitted(): void }) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const [problems, setProblems] = useState<SubmitProblem[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<{ total: string; max: string } | null>(null)

  async function check() {
    setBusy(true)
    setError(null)
    setProblems(null)
    try {
      await model.flush()
      if (model.hasUnsaved()) {
        setError('Some changes are not saved yet. Check your connection and try again.')
        return
      }
      const v = await evaluationApi.validate(sessionId)
      if (!v.ok) setProblems(v.problems)
      else setConfirm({ total: v.totals.overall, max: v.totals.max })
    } catch (e) {
      setError((e as ApiError).message)
    } finally {
      setBusy(false)
    }
  }

  async function submit() {
    setBusy(true)
    try {
      const out = await evaluationApi.submit(sessionId, model.version())
      toast.show(`Evaluation submitted · total ${formatMarks(out.totals.overall)}`, 'success')
      setConfirm(null)
      onSubmitted()
    } catch (e) {
      const err = e as ApiError
      setConfirm(null)
      if (err.code === 'SUBMIT_INCOMPLETE') {
        setProblems(err.details.map((d) => ({ question_id: d.field ?? '', number: '', issue: d.issue ?? '', message: d.message ?? '' })))
      } else setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="border-t border-slate-200 p-3">
      {error && <Alert tone="error">{error}</Alert>}
      {problems && problems.length > 0 && (
        <div role="alert" className="mb-2 rounded border border-amber-300 bg-amber-50 p-2 text-sm">
          <p className="font-medium text-amber-900">Before submitting:</p>
          <ul className="mt-1 list-disc pl-5 text-amber-900">
            {problems.map((p) => (
              <li key={p.question_id + p.issue}>
                <button
                  type="button"
                  className="text-left underline"
                  onClick={() => document.getElementById(`mark-${p.question_id}`)?.focus()}
                >
                  {p.message}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <Button className="w-full" onClick={() => void check()} loading={busy} disabled={model.saveState === 'conflict'}>
        Check and submit
      </Button>
      <ConfirmDialog
        open={confirm !== null}
        title="Submit this evaluation?"
        confirmLabel="Submit evaluation"
        busy={busy}
        onConfirm={() => void submit()}
        onCancel={() => setConfirm(null)}
      >
        <p>
          Total: <strong>{confirm ? `${formatMarks(confirm.total)} / ${formatMarks(confirm.max)}` : ''}</strong>
        </p>
        <p className="mt-2">After submitting you cannot change marks or annotations. An administrator reviews the result.</p>
      </ConfirmDialog>
    </div>
  )
}
