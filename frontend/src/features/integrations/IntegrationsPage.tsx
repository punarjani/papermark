import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router'

import { integrationsApi, type GoogleConnection, type GoogleProduct } from '../../api/integrations'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/ConfirmDialog'
import { Badge, PageHeader, Spinner } from '../../components/ui/misc'
import { useToast } from '../../components/ui/toast-context'
import type { ApiError } from '../../lib/api'
import { formatDateTime } from '../../lib/format'

const PRODUCT: Record<GoogleProduct, string> = { google_classroom: 'Google Classroom', google_forms: 'Google Forms' }
const OUTCOME: Record<string, { tone: 'success' | 'error' | 'info'; text: string }> = {
  connected: { tone: 'success', text: 'Google account connected.' },
  denied: { tone: 'info', text: 'Connection cancelled at Google.' },
  expired: { tone: 'error', text: 'The connection request expired or was already used. Start again.' },
  scopes: { tone: 'error', text: 'Google did not grant all the read permissions PaperMark needs. Start again and allow them.' },
  'no-offline-access': { tone: 'error', text: 'Google did not grant offline access. Remove PaperMark from the account and connect again.' },
  error: { tone: 'error', text: 'Google sign-in failed. Try again.' },
}

/** Admin: connect Google accounts (read-only access) for importing answer scripts. */
export function IntegrationsPage() {
  const qc = useQueryClient()
  const toast = useToast()
  const [params] = useSearchParams()
  const outcome = OUTCOME[params.get('google') ?? '']
  const [revoking, setRevoking] = useState<GoogleConnection | null>(null)
  const list = useQuery({ queryKey: ['google-integrations'], queryFn: integrationsApi.list })
  const start = useMutation({
    mutationFn: (p: GoogleProduct) => integrationsApi.start(p),
    onSuccess: ({ url }) => window.location.assign(url),
    onError: (e) => toast.show((e as ApiError).message, 'error'),
  })
  const revoke = useMutation({
    mutationFn: (id: string) => integrationsApi.disconnect(id),
    onSuccess: () => {
      setRevoking(null)
      toast.show('Google access revoked', 'success')
      void qc.invalidateQueries({ queryKey: ['google-integrations'] })
    },
    onError: (e) => toast.show((e as ApiError).message, 'error'),
  })

  return (
    <div className="max-w-3xl">
      <PageHeader
        title="Integrations"
        description="Import answer scripts from Google Classroom or Google Forms. Manual upload always works without them."
      />
      {outcome && (
        <div className="mb-4">
          <Alert tone={outcome.tone === 'success' ? 'success' : outcome.tone === 'info' ? 'info' : 'error'}>{outcome.text}</Alert>
        </div>
      )}
      <div className="mb-6 flex flex-wrap gap-2">
        {(Object.keys(PRODUCT) as GoogleProduct[]).map((p) => (
          <Button key={p} variant="secondary" loading={start.isPending && start.variables === p} onClick={() => start.mutate(p)}>
            Connect {PRODUCT[p]}
          </Button>
        ))}
      </div>
      <p className="mb-4 text-xs text-slate-500">
        PaperMark asks only for read access (courses and submissions, or form responses, and the submitted files). Tokens are stored
        encrypted on the server and can be revoked here at any time. Use your institution's Google Workspace account.
      </p>
      {list.isPending ? (
        <Spinner />
      ) : list.isError ? (
        <Alert tone="error">{(list.error as ApiError).message}</Alert>
      ) : list.data.length === 0 ? (
        <p className="text-sm text-slate-500">No Google account connected.</p>
      ) : (
        <ul className="divide-y divide-slate-100 rounded-lg bg-white shadow-sm ring-1 ring-slate-200">
          {list.data.map((c) => (
            <li key={c.id} className="flex items-center gap-3 p-3 text-sm">
              <div className="min-w-0 flex-1">
                <p className="font-medium">
                  {PRODUCT[c.provider]} · {c.google_account_email}
                </p>
                <p className="text-xs text-slate-500">
                  Connected {formatDateTime(c.connected_at)}
                  {c.last_synced_at && ` · last import ${formatDateTime(c.last_synced_at)}`}
                </p>
                {c.last_error && <p className="text-xs text-red-700">{c.last_error}</p>}
              </div>
              <Badge tone={c.status === 'active' ? 'success' : c.status === 'error' ? 'danger' : 'neutral'}>{c.status}</Badge>
              {c.status !== 'revoked' && (
                <Button size="sm" variant="ghost" onClick={() => setRevoking(c)}>
                  Disconnect
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      <ConfirmDialog
        open={revoking !== null}
        title="Disconnect this Google account?"
        confirmLabel="Disconnect"
        tone="danger"
        busy={revoke.isPending}
        onConfirm={() => revoking && revoke.mutate(revoking.id)}
        onCancel={() => setRevoking(null)}
      >
        PaperMark revokes its access at Google and deletes the stored token. Imported scripts stay.
      </ConfirmDialog>
    </div>
  )
}
