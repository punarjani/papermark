import { useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { useState, type ReactNode } from 'react'

import { saveBlob } from '../../api/jobs'
import { reportsApi } from '../../api/reports'
import { BarChart } from '../../components/charts/BarChart'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Spinner } from '../../components/ui/misc'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatMarks } from '../../lib/marks'
import { useExam } from '../exams/exam-context'

function Tile({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200">
      <p className="text-xs uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
      {hint && <p className="text-xs text-slate-500">{hint}</p>}
    </div>
  )
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200">
      <h2 className="mb-3 text-base font-semibold">{title}</h2>
      {children}
    </section>
  )
}

const pct = (v: string | null) => (v === null ? '—' : `${formatMarks(v)} %`)

/** Exam tab: results summary, distributions, question analysis, teachers, AI agreement, exports. */
export function ReportsTab() {
  const exam = useExam()
  const toast = useToast()
  const [approvedOnly, setApprovedOnly] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const summary = useQuery({ queryKey: ['report', exam.id, 'summary', approvedOnly], queryFn: () => reportsApi.summary(exam.id, approvedOnly) })
  const questions = useQuery({ queryKey: ['report', exam.id, 'q', approvedOnly], queryFn: () => reportsApi.questions(exam.id, approvedOnly) })
  const teachers = useQuery({ queryKey: ['report', exam.id, 'teachers'], queryFn: () => reportsApi.teachers(exam.id) })
  const ai = useQuery({ queryKey: ['report', exam.id, 'ai'], queryFn: () => reportsApi.ai(exam.id) })

  async function download(format: 'csv' | 'xlsx') {
    setBusy(format)
    try {
      const blob = await reportsApi.marksFile(exam.id, format, approvedOnly)
      saveBlob(blob, `${exam.code}-marks.${format}`)
    } catch (e) {
      toast.show((e as ApiError).message, 'error')
    } finally {
      setBusy(null)
    }
  }

  if (summary.isPending) return <Spinner label="Loading reports…" />
  if (summary.isError) return <Alert tone="error">{(summary.error as ApiError).message}</Alert>
  const s = summary.data
  const max = Number(s.max_marks)

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={approvedOnly} onChange={(e) => setApprovedOnly(e.target.checked)} />
          Approved results only
        </label>
        <div className="ml-auto flex gap-2">
          <Button variant="secondary" size="sm" loading={busy === 'csv'} icon={<Download aria-hidden className="h-4 w-4" />} onClick={() => void download('csv')}>
            Marks (CSV)
          </Button>
          <Button variant="secondary" size="sm" loading={busy === 'xlsx'} icon={<Download aria-hidden className="h-4 w-4" />} onClick={() => void download('xlsx')}>
            Marks (Excel)
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Tile label="Results" value={s.count} hint={`${s.approved} of ${s.results} approved`} />
        <Tile label="Mean" value={s.mean ? formatMarks(s.mean) : '—'} hint={`of ${formatMarks(s.max_marks)}`} />
        <Tile label="Median" value={s.median ? formatMarks(s.median) : '—'} />
        <Tile label="Range" value={s.lowest ? `${formatMarks(s.lowest)}–${formatMarks(s.highest)}` : '—'} />
        <Tile label="Pass rate" value={pct(s.pass_rate)} hint={s.pass_marks ? `pass mark ${formatMarks(s.pass_marks)}` : 'no pass mark set'} />
      </div>

      <Card title="Score distribution">
        <BarChart
          title={`Students per score band (maximum ${formatMarks(s.max_marks)})`}
          valueLabel="Students"
          data={s.distribution.map((n, i) => {
            const lo = (max * i) / 10
            const hi = (max * (i + 1)) / 10
            const label = `${Math.round(i * 10)}–${i === 9 ? 100 : Math.round((i + 1) * 10)}%`
            return { label, value: n, detail: `${n} student(s) scored ${formatMarks(String(lo))}–${formatMarks(String(hi))}` }
          })}
        />
      </Card>

      <Card title="Question analysis">
        {questions.isPending ? (
          <Spinner />
        ) : questions.isError ? (
          <Alert tone="error">{(questions.error as ApiError).message}</Alert>
        ) : (
          <>
            <BarChart
              title="Average score per question (% of its maximum)"
              valueLabel="Average %"
              format={(v) => `${Math.round(v)}%`}
              data={questions.data.map((q) => ({
                label: `Q${q.number}`,
                value: q.mean_percent ? Number(q.mean_percent) : 0,
                detail: `Q${q.number}: average ${q.mean ? formatMarks(q.mean) : '—'} of ${formatMarks(q.max_marks)} (${q.answered} answered)`,
              }))}
            />
            <div className="mt-4 overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead className="text-left text-xs text-slate-500">
                  <tr>
                    {['Question', 'Max', 'Answered', 'Not attempted', 'Mean', 'Median', 'Std dev', 'Full marks', 'Zero'].map((h) => (
                      <th key={h} scope="col" className="px-2 py-1 font-medium">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="tabular-nums">
                  {questions.data.map((q) => (
                    <tr key={q.question_id} className="border-t border-slate-100">
                      <td className="px-2 py-1 font-medium">Q{q.number}</td>
                      <td className="px-2 py-1">{formatMarks(q.max_marks)}</td>
                      <td className="px-2 py-1">{q.answered}</td>
                      <td className="px-2 py-1">{q.not_attempted}</td>
                      <td className="px-2 py-1">{q.mean ? formatMarks(q.mean) : '—'}</td>
                      <td className="px-2 py-1">{q.median ? formatMarks(q.median) : '—'}</td>
                      <td className="px-2 py-1">{q.stdev ? formatMarks(q.stdev) : '—'}</td>
                      <td className="px-2 py-1">{q.full_marks}</td>
                      <td className="px-2 py-1">{q.zero_marks}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </Card>

      <Card title="Teacher summary">
        {teachers.isPending ? (
          <Spinner />
        ) : teachers.isError ? (
          <Alert tone="error">{(teachers.error as ApiError).message}</Alert>
        ) : teachers.data.length === 0 ? (
          <p className="text-sm text-slate-500">No assignments yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="text-left text-xs text-slate-500">
                <tr>
                  {['Teacher', 'Assigned', 'In progress', 'Submitted', 'Avg minutes / script', 'Avg total given', 'Scripts corrected', 'AI accepted / modified / rejected'].map((h) => (
                    <th key={h} scope="col" className="px-2 py-1 font-medium">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="tabular-nums">
                {teachers.data.map((t) => (
                  <tr key={t.teacher_id} className="border-t border-slate-100">
                    <td className="px-2 py-1 font-medium">{t.teacher_name}</td>
                    <td className="px-2 py-1">{t.assigned}</td>
                    <td className="px-2 py-1">{t.in_progress}</td>
                    <td className="px-2 py-1">{t.submitted}</td>
                    <td className="px-2 py-1">{t.mean_minutes ? formatMarks(t.mean_minutes) : '—'}</td>
                    <td className="px-2 py-1">{t.mean_total ? formatMarks(t.mean_total) : '—'}</td>
                    <td className="px-2 py-1">
                      {t.corrected_scripts} ({t.corrections} marks)
                    </td>
                    <td className="px-2 py-1">
                      {t.ai_accepted} / {t.ai_modified} / {t.ai_rejected}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="AI agreement">
        {ai.isPending ? (
          <Spinner />
        ) : ai.isError ? (
          <Alert tone="error">{(ai.error as ApiError).message}</Alert>
        ) : ai.data.suggestions === 0 ? (
          <p className="text-sm text-slate-500">No AI suggestions for this exam.</p>
        ) : (
          <>
            <div className="mb-3 grid grid-cols-2 gap-3 md:grid-cols-4">
              <Tile label="Suggestions" value={ai.data.suggestions} hint={`${ai.data.failed} failed`} />
              <Tile label="Accepted as-is" value={pct(ai.data.accept_rate)} hint={`${ai.data.accepted} accepted · ${ai.data.modified} modified · ${ai.data.rejected} rejected`} />
              <Tile label="Mean difference" value={ai.data.mean_abs_diff ? formatMarks(ai.data.mean_abs_diff) : '—'} hint={`AI vs final marks, ${ai.data.compared} compared`} />
              <Tile label="Exact / within a step" value={`${pct(ai.data.exact_rate)} / ${pct(ai.data.within_step_rate)}`} />
            </div>
            <table className="min-w-full text-sm">
              <thead className="text-left text-xs text-slate-500">
                <tr>
                  {['Question', 'Suggestions', 'Accepted', 'Modified', 'Rejected', 'Pending', 'Mean difference', 'Exact'].map((h) => (
                    <th key={h} scope="col" className="px-2 py-1 font-medium">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="tabular-nums">
                {ai.data.questions.map((q) => (
                  <tr key={q.question_id} className="border-t border-slate-100">
                    <td className="px-2 py-1 font-medium">Q{q.number}</td>
                    <td className="px-2 py-1">{q.suggestions}</td>
                    <td className="px-2 py-1">{q.accepted}</td>
                    <td className="px-2 py-1">{q.modified}</td>
                    <td className="px-2 py-1">{q.rejected}</td>
                    <td className="px-2 py-1">{q.pending}</td>
                    <td className="px-2 py-1">{q.mean_abs_diff ? formatMarks(q.mean_abs_diff) : '—'}</td>
                    <td className="px-2 py-1">{pct(q.exact_rate)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </Card>
    </div>
  )
}
