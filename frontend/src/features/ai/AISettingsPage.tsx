import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { aiApi, type AIServerStatus, type AISettings, type ProviderName } from '../../api/ai'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Badge, PageHeader, Spinner } from '../../components/ui/misc'
import { TextField } from '../../components/ui/TextField'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'

const PROVIDERS: Array<{ value: ProviderName; label: string; note: string }> = [
  { value: 'ollama', label: 'Local Ollama', note: 'Development with synthetic scripts' },
  { value: 'institution', label: 'Institution GPU server', note: 'Production default (private network)' },
  { value: 'hosted', label: 'Hosted service', note: 'External processing — requires institutional approval' },
]

/** Admin: AI server status, provider allow-list and the hosted-processing approval record. */
export function AISettingsPage() {
  const query = useQuery({ queryKey: ['ai-status'], queryFn: aiApi.status })
  if (query.isPending) return <Spinner label="Checking the AI server…" />
  if (query.isError) return <Alert tone="error">{(query.error as ApiError).message}</Alert>
  return <AISettingsForm status={query.data} />
}

function AISettingsForm({ status }: { status: AIServerStatus }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [allowed, setAllowed] = useState<ProviderName[]>(status.settings.allowed_providers)
  const initial = status.settings.hosted_approval
  const [approval, setApproval] = useState({
    approver: initial?.approver ?? '',
    approved_on: initial?.approved_on ?? '',
    reference: initial?.reference ?? '',
    provider: initial?.provider ?? '',
    no_training_no_retention: initial?.no_training_no_retention ?? false,
  })
  const hosted = allowed.includes('hosted')
  const approvalComplete =
    !!approval.approver.trim() && !!approval.approved_on && !!approval.reference.trim() && !!approval.provider.trim() && approval.no_training_no_retention
  const save = useMutation({
    mutationFn: () => {
      const body: AISettings = {
        allowed_providers: allowed,
        hosted_approval: hosted && approvalComplete ? { ...approval, no_training_no_retention: true } : null,
      }
      return aiApi.saveSettings(body)
    },
    onSuccess: () => {
      toast.show('AI settings saved', 'success')
      void qc.invalidateQueries({ queryKey: ['ai-status'] })
    },
    onError: (e) => toast.show((e as ApiError).message, 'error'),
  })

  return (
    <div className="max-w-3xl">
      <PageHeader title="AI settings" description="AI suggests marks; teachers decide. Manual evaluation never depends on AI." />
      <section className="mb-6 rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200">
        <h2 className="mb-2 text-base font-semibold">Server status</h2>
        <dl className="grid grid-cols-2 gap-2 text-sm">
          <dt className="text-slate-500">Provider</dt>
          <dd>{status.provider === 'none' ? 'Not configured (AI off)' : status.provider}</dd>
          <dt className="text-slate-500">Models</dt>
          <dd>{status.vision_model ?? '—'} / {status.text_model ?? '—'}</dd>
          <dt className="text-slate-500">Reachable</dt>
          <dd>
            {status.reachable === null ? '—' : status.reachable ? <Badge tone="success">Yes</Badge> : <Badge tone="danger">No</Badge>}
            {status.circuit_open && <Badge tone="warning">Paused after failures</Badge>}
          </dd>
          <dt className="text-slate-500">Allowed</dt>
          <dd>{status.allowed ? 'Yes' : 'No — not on the allow-list'}</dd>
          <dt className="text-slate-500">OCR</dt>
          <dd>{status.ocr ? 'PaddleOCR' : 'Not installed (question location is less precise)'}</dd>
          <dt className="text-slate-500">Jobs waiting</dt>
          <dd className="tabular-nums">{status.queued_jobs}</dd>
        </dl>
        <p className="mt-2 text-xs text-slate-500">The provider is chosen on the server (AI_PROVIDER); secrets never reach the browser.</p>
      </section>

      <section className="rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200">
        <h2 className="mb-2 text-base font-semibold">Allowed providers</h2>
        <fieldset className="space-y-2">
          <legend className="sr-only">Allowed providers</legend>
          {PROVIDERS.map((p) => (
            <label key={p.value} className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-1"
                checked={allowed.includes(p.value)}
                onChange={(e) => setAllowed(e.target.checked ? [...allowed, p.value] : allowed.filter((x) => x !== p.value))}
              />
              <span>
                {p.label}
                <span className="block text-xs text-slate-500">{p.note}</span>
              </span>
            </label>
          ))}
        </fieldset>
        {hosted && (
          <div className="mt-4 rounded border border-amber-300 bg-amber-50 p-3">
            <p className="mb-2 text-sm text-amber-900">
              Sending identifiable student scripts to an external service requires a recorded institutional approval and a
              no-training / no-retention agreement.
            </p>
            <div className="grid gap-2 sm:grid-cols-2">
              <TextField label="Approved by" value={approval.approver} onChange={(e) => setApproval({ ...approval, approver: e.target.value })} />
              <TextField label="Approval date" type="date" value={approval.approved_on} onChange={(e) => setApproval({ ...approval, approved_on: e.target.value })} />
              <TextField label="Reference" value={approval.reference} onChange={(e) => setApproval({ ...approval, reference: e.target.value })} />
              <TextField label="Service provider" value={approval.provider} onChange={(e) => setApproval({ ...approval, provider: e.target.value })} />
            </div>
            <label className="mt-2 flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={approval.no_training_no_retention}
                onChange={(e) => setApproval({ ...approval, no_training_no_retention: e.target.checked })}
              />
              The provider contract excludes training on and retention of our data
            </label>
          </div>
        )}
        <Button className="mt-4" loading={save.isPending} disabled={hosted && !approvalComplete} onClick={() => save.mutate()}>
          Save
        </Button>
      </section>
    </div>
  )
}
