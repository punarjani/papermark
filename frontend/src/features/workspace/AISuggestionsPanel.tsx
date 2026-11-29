import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Sparkles } from 'lucide-react'
import { useState } from 'react'

import { aiApi, type AIRegion, type AISuggestion } from '../../api/ai'
import type { Structure } from '../../api/exams'
import { Button } from '../../components/ui/Button'
import { Badge } from '../../components/ui/misc'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatMarks } from '../../lib/marks'
import { allLeaves, markError } from './marks-preview'
import type { WorkspaceModel } from './useWorkspace'

const FLAG_LABEL: Record<string, string> = {
  illegible: 'Hard to read',
  uncertain_mapping: 'Answer location uncertain',
  alternative_method: 'Alternative method',
  low_confidence: 'Low confidence',
  off_topic: 'Off topic',
}

export interface AISuggestionsPanelProps {
  submissionId: string
  structure: Structure
  step: string
  canRequest: boolean
  readOnly: boolean
  model: WorkspaceModel
  onHighlight(regions: AIRegion[]): void
}

/**
 * AI suggestions for this script (docs/01 §5.4). Suggestions are advice: nothing changes the
 * marks until the teacher accepts, modifies or rejects one, and the backend writes the mark as
 * the teacher with the AI source recorded.
 */
export function AISuggestionsPanel(p: AISuggestionsPanelProps) {
  const qc = useQueryClient()
  const toast = useToast()
  const key = ['ai', p.submissionId]
  const query = useQuery({
    queryKey: key,
    queryFn: () => aiApi.list(p.submissionId),
    refetchInterval: (q) =>
      (q.state.data ?? []).some((s) => s.status === 'queued' || s.status === 'running') ? 5000 : false,
  })
  const request = useMutation({
    mutationFn: () => aiApi.request(p.submissionId),
    onSuccess: (r) => {
      toast.show(r.queued ? 'AI suggestions requested. They appear here when ready.' : 'Already requested.', 'info')
      setTimeout(() => void qc.invalidateQueries({ queryKey: key }), 3000)
    },
    onError: (e) => toast.show((e as ApiError).message, 'error'),
  })
  const numbers = new Map(allLeaves(p.structure).map((q) => [q.id, q]))
  const items = (query.data ?? []).slice().sort((a, b) =>
    (numbers.get(a.exam_question_id)?.number ?? '').localeCompare(numbers.get(b.exam_question_id)?.number ?? '', undefined, { numeric: true }),
  )

  return (
    <section aria-label="AI suggestions" className="border-t border-slate-200 p-3 text-sm">
      <div className="mb-2 flex items-center gap-2">
        <Sparkles aria-hidden className="h-4 w-4 text-indigo-600" />
        <h2 className="font-semibold">AI suggestions</h2>
        {p.canRequest && !p.readOnly && (
          <Button size="sm" variant="secondary" className="ml-auto" loading={request.isPending} onClick={() => request.mutate()}>
            Request
          </Button>
        )}
      </div>
      <p className="mb-2 text-xs text-slate-500">Suggestions only — you decide every mark.</p>
      {query.isError && <p className="text-xs text-red-700">AI suggestions unavailable.</p>}
      {items.length === 0 && !query.isPending && <p className="text-xs text-slate-500">No suggestions yet.</p>}
      <ul className="space-y-2">
        {items.map((s) => (
          <SuggestionCard
            key={s.id}
            s={s}
            number={numbers.get(s.exam_question_id)?.number ?? '?'}
            step={p.step}
            readOnly={p.readOnly}
            model={p.model}
            onHighlight={p.onHighlight}
            onDecided={() => void qc.invalidateQueries({ queryKey: key })}
          />
        ))}
      </ul>
    </section>
  )
}

function SuggestionCard({
  s,
  number,
  step,
  readOnly,
  model,
  onHighlight,
  onDecided,
}: {
  s: AISuggestion
  number: string
  step: string
  readOnly: boolean
  model: WorkspaceModel
  onHighlight(regions: AIRegion[]): void
  onDecided(): void
}) {
  const toast = useToast()
  const [modifying, setModifying] = useState(false)
  const [value, setValue] = useState(s.suggested_marks ? formatMarks(s.suggested_marks) : '')
  const [busy, setBusy] = useState(false)
  const pending = s.status === 'completed' && s.decision === 'pending' && !readOnly
  const error = modifying ? markError(value, s.max_marks, step) : null

  async function decide(kind: 'accept' | 'modify' | 'reject') {
    setBusy(true)
    try {
      if (kind === 'reject') {
        await aiApi.reject(s.id)
        toast.show(`Suggestion for Q${number} rejected`, 'info')
      } else {
        // Save pending edits first so the decision is based on the current version.
        await model.flush()
        if (model.hasUnsaved()) throw new Error('Some changes are not saved yet; try again.')
        const batch = crypto.randomUUID()
        const out =
          kind === 'accept'
            ? await aiApi.accept(s.id, model.version(), batch)
            : await aiApi.modify(s.id, model.version(), batch, value.trim())
        if (!model.adoptServerMarks(out)) {
          toast.show('Marks changed meanwhile; reload the script to see the latest.', 'error')
        } else {
          toast.show(`Q${number}: ${formatMarks(kind === 'accept' ? s.suggested_marks : value)} recorded`, 'success')
        }
      }
      onDecided()
    } catch (e) {
      toast.show(e instanceof Error ? e.message : (e as ApiError).message, 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <li className="rounded border border-slate-200 p-2" data-testid={`ai-${number}`}>
      <div className="flex items-center gap-2">
        <span className="font-medium">Q{number}</span>
        {s.status === 'completed' ? (
          <span className="tabular-nums">
            {formatMarks(s.suggested_marks)} / {formatMarks(s.max_marks)}
          </span>
        ) : s.status === 'failed' ? (
          <Badge tone="danger">No suggestion</Badge>
        ) : (
          <Badge tone="info">Working…</Badge>
        )}
        {s.confidence && <span className="text-xs text-slate-500">{Math.round(Number(s.confidence) * 100)}% sure</span>}
        {s.decision !== 'pending' && <Badge tone="neutral">{s.decision}</Badge>}
      </div>
      {s.flags.length > 0 && (
        <div className="mt-1 flex flex-wrap gap-1">
          {s.flags.map((f) => (
            <Badge key={f} tone="warning">
              {FLAG_LABEL[f] ?? f}
            </Badge>
          ))}
        </div>
      )}
      {s.status === 'failed' && s.error && <p className="mt-1 text-xs text-slate-500">{s.error}</p>}
      {s.explanation && <p className="mt-1 whitespace-pre-wrap text-xs text-slate-700">{s.explanation}</p>}
      {(s.step_analysis?.length || s.transcription) && (
        <details className="mt-1 text-xs">
          <summary className="cursor-pointer text-slate-600">Details</summary>
          {s.step_analysis && (
            <ul className="mt-1 list-disc pl-4">
              {s.step_analysis.map((st) => (
                <li key={st.rubric_id}>
                  {st.rubric_id}: {formatMarks(String(st.awarded))} — {st.reason}
                </li>
              ))}
            </ul>
          )}
          {s.transcription && <pre className="mt-1 whitespace-pre-wrap rounded bg-slate-50 p-1 font-sans">{s.transcription}</pre>}
        </details>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-1">
        {s.regions && s.regions.length > 0 && (
          <Button size="sm" variant="ghost" onClick={() => onHighlight(s.regions ?? [])}>
            Show on script
          </Button>
        )}
        {pending && !modifying && (
          <>
            <Button size="sm" loading={busy} onClick={() => void decide('accept')}>
              Accept
            </Button>
            <Button size="sm" variant="secondary" onClick={() => setModifying(true)}>
              Modify
            </Button>
            <Button size="sm" variant="ghost" onClick={() => void decide('reject')}>
              Reject
            </Button>
          </>
        )}
        {pending && modifying && (
          <>
            <input
              aria-label={`Your marks for Q${number}`}
              value={value}
              inputMode="decimal"
              onChange={(e) => setValue(e.target.value)}
              className={`w-16 rounded border px-1 py-0.5 text-right ${error ? 'border-red-500' : 'border-slate-300'}`}
            />
            <Button size="sm" loading={busy} disabled={!value.trim() || error !== null} onClick={() => void decide('modify')}>
              Save
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setModifying(false)}>
              Cancel
            </Button>
            {error && <span className="w-full text-xs text-red-600">{error}</span>}
          </>
        )}
      </div>
    </li>
  )
}
