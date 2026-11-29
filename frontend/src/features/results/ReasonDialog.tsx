import { useState } from 'react'

import { Button } from '../../components/ui/Button'
import { Modal } from '../../components/ui/Modal'
import { TextArea } from '../../components/ui/TextArea'

/** A confirmation that requires a written reason (recorded in the audit log). */
export function ReasonDialog(props: {
  open: boolean
  title: string
  description: string
  confirmLabel: string
  tone?: 'primary' | 'danger'
  busy?: boolean
  onConfirm(reason: string): void
  onCancel(): void
}) {
  const [reason, setReason] = useState('')
  const empty = reason.trim().length === 0
  return (
    <Modal open={props.open} title={props.title} onClose={props.onCancel}>
      <p className="text-sm text-slate-600">{props.description}</p>
      <TextArea
        label="Reason (required)"
        value={reason}
        maxLength={500}
        rows={3}
        onChange={(e) => setReason(e.target.value)}
        className="mt-3"
      />
      <div className="mt-4 flex justify-end gap-2">
        <Button variant="secondary" onClick={props.onCancel}>
          Cancel
        </Button>
        <Button
          variant={props.tone === 'danger' ? 'danger' : 'primary'}
          disabled={empty}
          loading={props.busy}
          onClick={() => props.onConfirm(reason.trim())}
        >
          {props.confirmLabel}
        </Button>
      </div>
    </Modal>
  )
}
