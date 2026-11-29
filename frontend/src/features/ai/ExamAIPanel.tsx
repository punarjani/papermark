import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Sparkles } from 'lucide-react'

import { aiApi } from '../../api/ai'
import { examsApi, type Exam } from '../../api/exams'
import { Button } from '../../components/ui/Button'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'

/** Per-exam AI switches and a bulk request for every script (admin). */
export function ExamAIPanel({ exam }: { exam: Exam }) {
  const qc = useQueryClient()
  const toast = useToast()
  const update = useMutation({
    mutationFn: (body: { ai_enabled?: boolean; teacher_can_trigger_ai?: boolean }) => examsApi.update(exam.id, body),
    onSuccess: (e) => qc.setQueryData(['exam', exam.id], e),
    onError: (e) => toast.show((e as ApiError).message, 'error'),
  })
  const bulk = useMutation({
    mutationFn: () => aiApi.requestBulk(exam.id),
    onSuccess: (r) => toast.show(`AI requested for ${r.queued} script(s)`, 'success'),
    onError: (e) => toast.show((e as ApiError).message, 'error'),
  })
  const editable = exam.status !== 'archived' && exam.status !== 'completed'
  return (
    <section aria-label="AI suggestions" className="mt-6 rounded-lg bg-white p-5 shadow-sm ring-1 ring-slate-200">
      <h2 className="mb-2 flex items-center gap-2 text-base font-semibold">
        <Sparkles aria-hidden className="h-4 w-4 text-indigo-600" />
        AI suggestions
      </h2>
      <p className="mb-3 text-sm text-slate-600">
        AI reads answers and suggests marks against the active marking schemes. Teachers accept, modify or reject each
        suggestion; AI never records or submits marks.
      </p>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          disabled={!editable || update.isPending}
          checked={exam.ai_enabled}
          onChange={(e) => update.mutate({ ai_enabled: e.target.checked })}
        />
        Enable AI suggestions for this exam
      </label>
      <label className="mt-2 flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          disabled={!editable || !exam.ai_enabled || update.isPending}
          checked={exam.teacher_can_trigger_ai}
          onChange={(e) => update.mutate({ teacher_can_trigger_ai: e.target.checked })}
        />
        Teachers may request suggestions for their scripts
      </label>
      <Button className="mt-3" variant="secondary" size="sm" disabled={!exam.ai_enabled} loading={bulk.isPending} onClick={() => bulk.mutate()}>
        Request AI for all scripts
      </Button>
    </section>
  )
}
