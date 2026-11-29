import { useInfiniteQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { useState } from 'react'

import { adminApi, type AuditEntry, type AuditQuery } from '../../api/admin'
import { saveBlob } from '../../api/jobs'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { EmptyState, PageHeader, Spinner } from '../../components/ui/misc'
import { TextField } from '../../components/ui/TextField'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatDateTime } from '../../lib/format'

/** Values are rendered as text only (never HTML). */
function Change({ e }: { e: AuditEntry }) {
  const data = e.after ?? e.before
  if (!data) return null
  const text = JSON.stringify(data)
  return (
    <span className="block max-w-md truncate text-xs text-slate-500" title={text}>
      {text}
    </span>
  )
}

/** Admin: the append-only audit trail with filters and CSV export. */
export function AuditLogPage() {
  const toast = useToast()
  const [draft, setDraft] = useState<AuditQuery>({})
  const [query, setQuery] = useState<AuditQuery>({})
  const [exporting, setExporting] = useState(false)
  const pages = useInfiniteQuery({
    queryKey: ['audit', query],
    queryFn: ({ pageParam }) => adminApi.audit(query, pageParam ?? undefined),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_before,
  })
  const items = pages.data?.pages.flatMap((p) => p.items) ?? []

  async function exportCsv() {
    setExporting(true)
    try {
      saveBlob(await adminApi.auditCsv(query), 'papermark-audit.csv')
    } catch (e) {
      toast.show((e as ApiError).message, 'error')
    } finally {
      setExporting(false)
    }
  }

  return (
    <div>
      <PageHeader title="Audit log" description="Every significant action, who did it and when. Entries cannot be changed or deleted." />
      <form
        className="mb-4 grid gap-2 sm:grid-cols-5"
        onSubmit={(e) => {
          e.preventDefault()
          setQuery({ ...draft, since: draft.since ? new Date(draft.since).toISOString() : undefined, until: draft.until ? new Date(draft.until).toISOString() : undefined })
        }}
      >
        <TextField label="Action starts with" placeholder="result." value={draft.action ?? ''} onChange={(e) => setDraft({ ...draft, action: e.target.value.trim() || undefined })} />
        <TextField label="Entity type" placeholder="submission" value={draft.entity_type ?? ''} onChange={(e) => setDraft({ ...draft, entity_type: e.target.value.trim() || undefined })} />
        <TextField label="From" type="datetime-local" value={draft.since ?? ''} onChange={(e) => setDraft({ ...draft, since: e.target.value || undefined })} />
        <TextField label="To" type="datetime-local" value={draft.until ?? ''} onChange={(e) => setDraft({ ...draft, until: e.target.value || undefined })} />
        <div className="flex items-end gap-2">
          <Button type="submit">Filter</Button>
          <Button variant="secondary" loading={exporting} icon={<Download aria-hidden className="h-4 w-4" />} onClick={() => void exportCsv()}>
            CSV
          </Button>
        </div>
      </form>
      {pages.isPending ? (
        <Spinner label="Loading audit log…" />
      ) : pages.isError ? (
        <Alert tone="error">{(pages.error as ApiError).message}</Alert>
      ) : items.length === 0 ? (
        <EmptyState title="No entries">Nothing matches these filters.</EmptyState>
      ) : (
        <div className="overflow-x-auto rounded-lg bg-white shadow-sm ring-1 ring-slate-200">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-left text-slate-600">
              <tr>
                {['When', 'Who', 'Action', 'Entity', 'Details'].map((h) => (
                  <th key={h} scope="col" className="px-3 py-2 font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {items.map((e) => (
                <tr key={e.id} className="align-top">
                  <td className="whitespace-nowrap px-3 py-2 text-slate-600">{formatDateTime(e.occurred_at)}</td>
                  <td className="px-3 py-2">
                    {e.actor_name ?? (e.actor_id ? e.actor_id.slice(0, 8) : 'System')}
                    {e.actor_role && <span className="block text-xs text-slate-500">{e.actor_role}</span>}
                  </td>
                  <td className="px-3 py-2 font-mono text-xs">{e.action}</td>
                  <td className="px-3 py-2 text-xs">
                    {e.entity_type}
                    {e.entity_id && <span className="block text-slate-500">{e.entity_id.slice(0, 8)}</span>}
                  </td>
                  <td className="px-3 py-2">
                    <Change e={e} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {pages.hasNextPage && (
        <Button className="mt-3" variant="secondary" loading={pages.isFetchingNextPage} onClick={() => void pages.fetchNextPage()}>
          Older entries
        </Button>
      )}
    </div>
  )
}
