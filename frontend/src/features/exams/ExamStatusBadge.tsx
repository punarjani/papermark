import type { ExamStatus } from '../../api/exams'
import { Badge } from '../../components/ui/misc'

const STYLE: Record<ExamStatus, { label: string; tone: 'neutral' | 'success' | 'warning' | 'danger' | 'info' }> = {
  draft: { label: 'Draft', tone: 'neutral' },
  published: { label: 'Published', tone: 'info' },
  evaluating: { label: 'Evaluating', tone: 'warning' },
  under_review: { label: 'Under review', tone: 'warning' },
  completed: { label: 'Completed', tone: 'success' },
  archived: { label: 'Archived', tone: 'neutral' },
}

export function ExamStatusBadge({ status }: { status: ExamStatus }) {
  const { label, tone } = STYLE[status]
  return <Badge tone={tone}>{label}</Badge>
}
