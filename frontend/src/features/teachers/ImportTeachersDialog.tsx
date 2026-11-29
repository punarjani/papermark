import { useMutation } from '@tanstack/react-query'
import { FileUp } from 'lucide-react'
import { useState, type ChangeEvent } from 'react'

import { teachersApi, type ImportResult } from '../../api/teachers'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Badge } from '../../components/ui/misc'
import { Modal } from '../../components/ui/Modal'
import type { ApiError } from '../../lib/api'

export const CSV_TEMPLATE = 'email,full_name,employee_code,department,phone\n'
const MAX_BYTES = 1_000_000

const STATUS_TONE = {
  created: 'success',
  valid: 'success',
  skipped: 'warning',
  error: 'danger',
} as const

function ResultTable({ result }: { result: ImportResult }) {
  return (
    <div className="mt-4">
      <p className="text-sm text-slate-700">
        {result.dry_run
          ? `${result.valid} of ${result.total_rows} rows are ready to import.`
          : `${result.created} teacher(s) invited.`}{' '}
        {result.skipped > 0 && `${result.skipped} skipped (already exist). `}
        {result.errors > 0 && `${result.errors} with errors.`}
      </p>
      <div className="mt-2 max-h-64 overflow-auto rounded-md ring-1 ring-slate-200">
        <table className="min-w-full text-sm">
          <thead className="sticky top-0 bg-slate-50 text-left text-slate-600">
            <tr>
              <th className="px-3 py-2 font-medium">Row</th>
              <th className="px-3 py-2 font-medium">Email</th>
              <th className="px-3 py-2 font-medium">Result</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {result.rows.map((r) => (
              <tr key={r.row}>
                <td className="px-3 py-2 tabular-nums">{r.row}</td>
                <td className="px-3 py-2">{r.email ?? '—'}</td>
                <td className="px-3 py-2">
                  <Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge>
                  {r.message && <span className="ml-2 text-slate-600">{r.message}</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export function ImportTeachersDialog({
  open,
  onClose,
  onImported,
}: {
  open: boolean
  onClose: () => void
  onImported: (result: ImportResult) => void
}) {
  const [fileName, setFileName] = useState<string | null>(null)
  const [csv, setCsv] = useState<string | null>(null)
  const [preview, setPreview] = useState<ImportResult | null>(null)
  const [final, setFinal] = useState<ImportResult | null>(null)
  const [error, setError] = useState<string | null>(null)

  const validate = useMutation({
    mutationFn: (text: string) => teachersApi.importCsv(text, true),
    onSuccess: setPreview,
    onError: (err: ApiError) => setError(err.message),
  })
  const run = useMutation({
    mutationFn: (text: string) => teachersApi.importCsv(text, false),
    onSuccess: (result) => {
      setFinal(result)
      onImported(result)
    },
    onError: (err: ApiError) => setError(err.message),
  })

  async function onFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    setPreview(null)
    setFinal(null)
    setError(null)
    if (!file) return
    if (file.size > MAX_BYTES) {
      setError('The file is larger than 1 MB.')
      return
    }
    setFileName(file.name)
    const text = await file.text()
    setCsv(text)
    validate.mutate(text)
  }

  const busy = validate.isPending || run.isPending
  const templateHref = `data:text/csv;charset=utf-8,${encodeURIComponent(CSV_TEMPLATE)}`

  return (
    <Modal
      open={open}
      onClose={onClose}
      busy={busy}
      size="lg"
      title="Import teachers from CSV"
      description="The file is checked first; nobody is invited until you confirm."
      footer={
        final ? (
          <Button onClick={onClose}>Done</Button>
        ) : (
          <>
            <Button variant="secondary" onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Button
              onClick={() => csv && run.mutate(csv)}
              disabled={!preview || preview.valid === 0}
              loading={run.isPending}
            >
              {preview ? `Invite ${preview.valid} teacher(s)` : 'Invite teachers'}
            </Button>
          </>
        )
      }
    >
      <div className="space-y-3 text-sm text-slate-700">
        <p>
          Columns: <code>email</code>, <code>full_name</code> (required), and optionally{' '}
          <code>employee_code</code>, <code>department</code>, <code>phone</code>. Up to 500 rows.{' '}
          <a href={templateHref} download="teachers-template.csv" className="text-indigo-600 hover:underline">
            Download template
          </a>
        </p>
        {!final && (
          <label className="flex cursor-pointer items-center gap-2 rounded-md border border-dashed border-slate-300 px-4 py-3 hover:bg-slate-50">
            <FileUp aria-hidden className="h-5 w-5 text-slate-500" />
            <span>{fileName ?? 'Choose a CSV file'}</span>
            <input
              type="file"
              accept=".csv,text/csv"
              className="sr-only"
              onChange={(e) => void onFile(e)}
              disabled={busy}
              aria-label="CSV file"
            />
          </label>
        )}
        {validate.isPending && <p role="status">Checking the file…</p>}
        {error && <Alert tone="error">{error}</Alert>}
        {final ? <ResultTable result={final} /> : preview && <ResultTable result={preview} />}
      </div>
    </Modal>
  )
}
