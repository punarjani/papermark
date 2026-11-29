import { CircleAlert, CircleCheck, FileUp, LoaderCircle, Trash2 } from 'lucide-react'
import { useRef, useState, type DragEvent } from 'react'

import { submissionsApi } from '../../api/submissions'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Modal } from '../../components/ui/Modal'
import { ApiError } from '../../lib/api'
import {
  formatBytes,
  looksLikePdf,
  putToSignedUrl,
  REGISTER_NUMBER,
  registerFromFileName,
  runLimited,
} from '../../lib/upload'

const DEFAULT_MAX_BYTES = 40 * 1024 * 1024
const BATCH = 100
const CONCURRENCY = 3

type RowState = 'pending' | 'uploading' | 'validating' | 'ready' | 'rejected' | 'failed'

interface Row {
  key: string
  file: File
  register: string
  name: string
  problem: string | null
  state: RowState
  progress: number
  message: string | null
}

let rowCounter = 0

async function toRow(file: File): Promise<Row> {
  let problem: string | null = null
  if (!/\.pdf$/i.test(file.name)) problem = 'Not a PDF file.'
  else if (file.size === 0) problem = 'The file is empty.'
  else if (file.size > DEFAULT_MAX_BYTES) problem = 'Larger than 40 MB.'
  else if (!(await looksLikePdf(file))) problem = 'The file is not a PDF.'
  return {
    key: `f${rowCounter++}`,
    file,
    register: registerFromFileName(file.name),
    name: '',
    problem,
    state: 'pending',
    progress: 0,
    message: null,
  }
}

function rowError(row: Row, all: Row[]): string | null {
  if (row.problem) return row.problem
  if (!REGISTER_NUMBER.test(row.register)) return 'Enter a register number (letters, digits, / _ . -).'
  const dupes = all.filter((r) => r.register.toLowerCase() === row.register.toLowerCase())
  if (dupes.length > 1) return 'Register number used twice.'
  return null
}

function StateIcon({ row }: { row: Row }) {
  if (row.state === 'ready') return <CircleCheck aria-label="Ready" className="h-4 w-4 text-emerald-600" />
  if (row.state === 'rejected' || row.state === 'failed') {
    return <CircleAlert aria-label="Problem" className="h-4 w-4 text-red-600" />
  }
  if (row.state === 'uploading' || row.state === 'validating') {
    return <LoaderCircle aria-label="Working" className="h-4 w-4 animate-spin text-slate-500" />
  }
  return null
}

export function UploadDialog({
  examId,
  onClose,
  onFinished,
}: {
  examId: string
  onClose: () => void
  onFinished: (ready: number) => void
}) {
  const [rows, setRows] = useState<Row[]>([])
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [dragging, setDragging] = useState(false)
  const input = useRef<HTMLInputElement>(null)

  const patch = (key: string, change: Partial<Row>) =>
    setRows((current) => current.map((r) => (r.key === key ? { ...r, ...change } : r)))

  async function addFiles(files: FileList | File[]) {
    const added = await Promise.all(Array.from(files).map(toRow))
    setRows((current) => [...current, ...added])
    setDone(false)
  }

  function onDrop(e: DragEvent) {
    e.preventDefault()
    setDragging(false)
    if (!busy) void addFiles(e.dataTransfer.files)
  }

  const valid = rows.filter((r) => r.state !== 'ready' && !rowError(r, rows))
  const invalidCount = rows.filter((r) => r.state !== 'ready' && rowError(r, rows)).length

  async function start() {
    setBusy(true)
    setError(null)
    let readyCount = 0
    try {
      for (let i = 0; i < valid.length; i += BATCH) {
        const batch = valid.slice(i, i + BATCH)
        const slots = await submissionsApi.requestUploads(
          examId,
          batch.map((r) => ({
            register_number: r.register.trim(),
            student_name: r.name.trim() || null,
            file_name: r.file.name,
            size_bytes: r.file.size,
          })),
        )
        const tasks = batch.map((row, index) => async () => {
          const slot = slots.items[index]!
          if (slot.error || !slot.upload_url || !slot.submission_id) {
            patch(row.key, { state: 'failed', message: slot.error ?? 'Could not start the upload.' })
            return
          }
          try {
            patch(row.key, { state: 'uploading', message: null })
            await putToSignedUrl(slot.upload_url, row.file, (p) => patch(row.key, { progress: p }))
            patch(row.key, { state: 'validating', progress: 1 })
            const result = await submissionsApi.finalize(slot.submission_id)
            if (result.status === 'ready') {
              readyCount++
              patch(row.key, {
                state: 'ready',
                message: `${result.page_count} page(s)${result.duplicate_of.length ? ' · identical file already uploaded' : ''}`,
              })
            } else {
              patch(row.key, { state: 'rejected', message: result.rejection_reason })
            }
          } catch (err) {
            patch(row.key, {
              state: 'failed',
              message: err instanceof Error ? err.message : 'Upload failed.',
            })
          }
        })
        await runLimited(tasks, CONCURRENCY)
      }
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : 'Upload failed.')
    } finally {
      setBusy(false)
      setDone(true)
      onFinished(readyCount)
    }
  }

  const cell =
    'w-full rounded-md border-0 px-2 py-1 text-sm ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-indigo-600 disabled:bg-slate-50'

  return (
    <Modal
      open
      size="lg"
      busy={busy}
      onClose={onClose}
      title="Upload answer scripts"
      description="One PDF per student. The register number is taken from the file name; check it before uploading. Files go straight to private storage and are validated by the server."
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            {done ? 'Close' : 'Cancel'}
          </Button>
          <Button onClick={() => void start()} loading={busy} disabled={valid.length === 0}>
            Upload {valid.length} file(s)
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        {error && <Alert tone="error">{error}</Alert>}
        <div
          onDragOver={(e) => {
            e.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={`flex flex-col items-center rounded-lg border-2 border-dashed px-4 py-6 text-center text-sm ${
            dragging ? 'border-indigo-400 bg-indigo-50' : 'border-slate-300'
          }`}
        >
          <FileUp aria-hidden className="h-8 w-8 text-slate-400" />
          <p className="mt-2 text-slate-700">Drag PDF files here, or</p>
          <Button variant="secondary" size="sm" className="mt-2" disabled={busy} onClick={() => input.current?.click()}>
            Choose files
          </Button>
          <input
            ref={input}
            type="file"
            accept="application/pdf,.pdf"
            multiple
            className="sr-only"
            aria-label="Answer script files"
            onChange={(e) => {
              if (e.target.files) void addFiles(e.target.files)
              e.target.value = ''
            }}
          />
          <p className="mt-2 text-xs text-slate-500">PDF only, up to 40 MB each.</p>
        </div>
        {rows.length > 0 && (
          <>
            <p className="text-sm text-slate-600">
              {rows.length} file(s) · {valid.length} ready to upload
              {invalidCount > 0 && ` · ${invalidCount} need attention`}
            </p>
            <div className="max-h-80 overflow-auto rounded-md ring-1 ring-slate-200">
              <table className="min-w-full text-sm">
                <thead className="sticky top-0 bg-slate-50 text-left text-slate-600">
                  <tr>
                    <th className="px-3 py-2 font-medium">File</th>
                    <th className="px-3 py-2 font-medium">Register number</th>
                    <th className="px-3 py-2 font-medium">Student name</th>
                    <th className="px-3 py-2 font-medium">Result</th>
                    <th className="px-3 py-2" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {rows.map((row) => {
                    const problem = row.state === 'pending' ? rowError(row, rows) : null
                    const locked = busy || row.state === 'ready'
                    return (
                      <tr key={row.key} className="align-top">
                        <td className="px-3 py-2">
                          <p className="max-w-48 truncate" title={row.file.name}>{row.file.name}</p>
                          <p className="text-xs text-slate-500">{formatBytes(row.file.size)}</p>
                        </td>
                        <td className="px-3 py-2">
                          <input
                            aria-label={`Register number for ${row.file.name}`}
                            className={cell}
                            value={row.register}
                            maxLength={50}
                            disabled={locked}
                            onChange={(e) => patch(row.key, { register: e.target.value, state: 'pending', message: null })}
                          />
                        </td>
                        <td className="px-3 py-2">
                          <input
                            aria-label={`Student name for ${row.file.name}`}
                            className={cell}
                            value={row.name}
                            maxLength={200}
                            disabled={locked}
                            onChange={(e) => patch(row.key, { name: e.target.value })}
                          />
                        </td>
                        <td className="px-3 py-2">
                          <div className="flex items-start gap-1.5">
                            <StateIcon row={row} />
                            <span className={problem || row.state === 'rejected' || row.state === 'failed' ? 'text-red-700' : 'text-slate-600'}>
                              {problem ??
                                (row.state === 'uploading'
                                  ? `Uploading ${Math.round(row.progress * 100)}%`
                                  : row.state === 'validating'
                                    ? 'Checking…'
                                    : row.message ?? (row.state === 'pending' ? 'Ready to upload' : ''))}
                            </span>
                          </div>
                        </td>
                        <td className="px-3 py-2">
                          {!locked && (
                            <button
                              type="button"
                              aria-label={`Remove ${row.file.name}`}
                              className="rounded p-1 text-slate-500 hover:bg-slate-100"
                              onClick={() => setRows(rows.filter((r) => r.key !== row.key))}
                            >
                              <Trash2 aria-hidden className="h-4 w-4" />
                            </button>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </Modal>
  )
}
