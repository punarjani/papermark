import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { integrationsApi, parseMappingTable, type ExternalSource, type SourceInput } from '../../api/integrations'
import { Button } from '../../components/ui/Button'
import { TextArea } from '../../components/ui/TextArea'
import { TextField } from '../../components/ui/TextField'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatDateTime } from '../../lib/format'

/** Exam scripts tab: link Google Classroom coursework or a Google Form and import its PDFs. */
export function GoogleImportPanel({ examId, canUpload }: { examId: string; canUpload: boolean }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [adding, setAdding] = useState(false)
  const sources = useQuery({ queryKey: ['external-sources', examId], queryFn: () => integrationsApi.sources(examId) })
  const run = useMutation({
    mutationFn: (s: ExternalSource) => integrationsApi.runImport(examId, s.id),
    onSuccess: (r) => {
      toast.show(r.queued ? 'Import started. Scripts appear as they are validated.' : 'An import is already queued.', 'info')
      setTimeout(() => {
        void qc.invalidateQueries({ queryKey: ['external-sources', examId] })
        void qc.invalidateQueries({ queryKey: ['submissions'] })
      }, 4000)
    },
    onError: (e) => toast.show((e as ApiError).message, 'error'),
  })

  return (
    <section aria-label="Import from Google" className="mt-6 rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200">
      <div className="mb-2 flex items-center">
        <h2 className="text-base font-semibold">Import from Google</h2>
        {canUpload && !adding && (
          <Button size="sm" variant="secondary" className="ml-auto" onClick={() => setAdding(true)}>
            Add source
          </Button>
        )}
      </div>
      <p className="mb-3 text-xs text-slate-500">
        Imported PDFs are checked exactly like uploaded ones. Running an import again only adds new scripts.
      </p>
      {adding && <SourceForm examId={examId} onDone={() => setAdding(false)} />}
      {(sources.data ?? []).length === 0 ? (
        !adding && <p className="text-sm text-slate-500">No Google source linked to this exam.</p>
      ) : (
        <ul className="divide-y divide-slate-100 text-sm">
          {(sources.data ?? []).map((s) => (
            <li key={s.id} className="py-2">
              <div className="flex items-center gap-2">
                <span className="font-medium">{s.provider === 'google_classroom' ? 'Classroom' : 'Form'}:</span>
                <span className="truncate">{s.title ?? s.form_id ?? s.coursework_id}</span>
                <Button size="sm" className="ml-auto" disabled={!canUpload} loading={run.isPending && run.variables?.id === s.id} onClick={() => run.mutate(s)}>
                  Import now
                </Button>
              </div>
              {s.last_result && (
                <p className="mt-1 text-xs text-slate-600" data-testid={`import-result-${s.id}`}>
                  {s.last_imported_at && `${formatDateTime(s.last_imported_at)}: `}
                  {s.last_result.imported} imported · {s.last_result.existing} already here · {s.last_result.rejected} rejected ·{' '}
                  {s.last_result.unmapped} without register number · {s.last_result.conflicts} conflicts
                </p>
              )}
              {s.last_result && s.last_result.messages.length > 0 && (
                <details className="text-xs text-slate-600">
                  <summary className="cursor-pointer">Details</summary>
                  <ul className="list-disc pl-4">
                    {s.last_result.messages.map((m) => (
                      <li key={m}>{m}</li>
                    ))}
                  </ul>
                </details>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function SourceForm({ examId, onDone }: { examId: string; onDone(): void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const connections = useQuery({ queryKey: ['google-integrations'], queryFn: integrationsApi.list })
  const active = (connections.data ?? []).filter((c) => c.status === 'active')
  const [integrationId, setIntegrationId] = useState('')
  const conn = active.find((c) => c.id === integrationId)
  const [courseId, setCourseId] = useState('')
  const [courseworkId, setCourseworkId] = useState('')
  const [mode, setMode] = useState<'email_local_part' | 'table'>('email_local_part')
  const [table, setTable] = useState('')
  const [formId, setFormId] = useState('')
  const [formLoaded, setFormLoaded] = useState<string | null>(null)
  const [regQ, setRegQ] = useState('')
  const [fileQ, setFileQ] = useState('')
  const courses = useQuery({
    queryKey: ['g-courses', integrationId],
    queryFn: () => integrationsApi.courses(integrationId),
    enabled: conn?.provider === 'google_classroom',
  })
  const work = useQuery({
    queryKey: ['g-work', integrationId, courseId],
    queryFn: () => integrationsApi.coursework(integrationId, courseId),
    enabled: conn?.provider === 'google_classroom' && !!courseId,
  })
  const form = useQuery({
    queryKey: ['g-form', integrationId, formLoaded],
    queryFn: () => integrationsApi.form(integrationId, formLoaded ?? ''),
    enabled: conn?.provider === 'google_forms' && !!formLoaded,
  })
  const parsed = parseMappingTable(table)
  const create = useMutation({
    mutationFn: (body: SourceInput) => integrationsApi.createSource(examId, body),
    onSuccess: () => {
      toast.show('Google source linked', 'success')
      void qc.invalidateQueries({ queryKey: ['external-sources', examId] })
      onDone()
    },
    onError: (e) => toast.show((e as ApiError).message, 'error'),
  })

  if (connections.isSuccess && active.length === 0) {
    return (
      <p className="mb-3 text-sm">
        No active Google connection. <Link to="/admin/integrations" className="text-indigo-700 underline">Connect an account</Link> first.{' '}
        <button type="button" className="text-slate-500 underline" onClick={onDone}>
          Cancel
        </button>
      </p>
    )
  }
  const classroomReady = conn?.provider === 'google_classroom' && courseId && courseworkId && (mode === 'email_local_part' || (Object.keys(parsed.entries).length > 0 && parsed.invalid.length === 0))
  const formsReady = conn?.provider === 'google_forms' && form.data && regQ && fileQ
  const select = 'mt-1 w-full rounded border border-slate-300 px-2 py-1.5 text-sm'

  return (
    <div className="mb-4 space-y-3 rounded border border-slate-200 p-3">
      <label className="block text-sm">
        Google connection
        <select aria-label="Google connection" className={select} value={integrationId} onChange={(e) => setIntegrationId(e.target.value)}>
          <option value="">Choose…</option>
          {active.map((c) => (
            <option key={c.id} value={c.id}>
              {c.provider === 'google_classroom' ? 'Classroom' : 'Forms'} · {c.google_account_email}
            </option>
          ))}
        </select>
      </label>
      {conn?.provider === 'google_classroom' && (
        <>
          <label className="block text-sm">
            Course
            <select aria-label="Course" className={select} value={courseId} onChange={(e) => { setCourseId(e.target.value); setCourseworkId('') }}>
              <option value="">{courses.isPending ? 'Loading…' : 'Choose…'}</option>
              {(courses.data ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                  {c.section ? ` (${c.section})` : ''}
                </option>
              ))}
            </select>
          </label>
          {courseId && (
            <label className="block text-sm">
              Coursework
              <select aria-label="Coursework" className={select} value={courseworkId} onChange={(e) => setCourseworkId(e.target.value)}>
                <option value="">{work.isPending ? 'Loading…' : 'Choose…'}</option>
                {(work.data ?? []).map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.title}
                  </option>
                ))}
              </select>
            </label>
          )}
          <fieldset className="text-sm">
            <legend>Register numbers</legend>
            <label className="mt-1 flex items-center gap-2">
              <input type="radio" checked={mode === 'email_local_part'} onChange={() => setMode('email_local_part')} />
              The part of each student&apos;s email before @
            </label>
            <label className="flex items-center gap-2">
              <input type="radio" checked={mode === 'table'} onChange={() => setMode('table')} />
              From a table (email, register number per line)
            </label>
          </fieldset>
          {mode === 'table' && (
            <TextArea
              label="Email, register number"
              rows={4}
              value={table}
              onChange={(e) => setTable(e.target.value)}
              error={parsed.invalid.length ? `Check: ${parsed.invalid.slice(0, 2).join('; ')}` : undefined}
              hint={`${Object.keys(parsed.entries).length} students`}
            />
          )}
        </>
      )}
      {conn?.provider === 'google_forms' && (
        <>
          <div className="flex items-end gap-2">
            <TextField label="Form ID (from the form's edit URL)" value={formId} onChange={(e) => setFormId(e.target.value.trim())} />
            <Button size="sm" variant="secondary" disabled={!/^[A-Za-z0-9_-]+$/.test(formId)} onClick={() => setFormLoaded(formId)}>
              Load form
            </Button>
          </div>
          {form.isError && <p className="text-xs text-red-700">{(form.error as ApiError).message}</p>}
          {form.data && (
            <>
              <p className="text-sm font-medium">{form.data.title}</p>
              <label className="block text-sm">
                Question with the register number
                <select aria-label="Register number question" className={select} value={regQ} onChange={(e) => setRegQ(e.target.value)}>
                  <option value="">Choose…</option>
                  {form.data.questions.filter((q) => q.kind === 'text').map((q) => (
                    <option key={q.question_id} value={q.question_id}>
                      {q.title}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block text-sm">
                File-upload question with the answer script
                <select aria-label="Answer script question" className={select} value={fileQ} onChange={(e) => setFileQ(e.target.value)}>
                  <option value="">Choose…</option>
                  {form.data.questions.filter((q) => q.kind === 'file').map((q) => (
                    <option key={q.question_id} value={q.question_id}>
                      {q.title}
                    </option>
                  ))}
                </select>
              </label>
            </>
          )}
        </>
      )}
      <div className="flex gap-2">
        <Button
          size="sm"
          disabled={!classroomReady && !formsReady}
          loading={create.isPending}
          onClick={() =>
            create.mutate(
              conn?.provider === 'google_classroom'
                ? { integration_id: integrationId, course_id: courseId, coursework_id: courseworkId, register_mapping: { mode, entries: mode === 'table' ? parsed.entries : {} } }
                : { integration_id: integrationId, form_id: formLoaded ?? '', register_number_field: regQ, file_question_id: fileQ },
            )
          }
        >
          Link source
        </Button>
        <Button size="sm" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </div>
  )
}
