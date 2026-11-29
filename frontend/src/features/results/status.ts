import type { ResultStatus } from '../../api/results'

export const RESULT_LABEL: Record<ResultStatus, string> = {
  pending_review: 'Under review',
  approved: 'Approved',
  withheld: 'Withheld',
}

export const RESULT_TONE = { pending_review: 'warning', approved: 'success', withheld: 'danger' } as const
