import { ClipboardList } from 'lucide-react'

import { EmptyState, PageHeader } from '../../components/ui/misc'
import { useAuth } from '../auth/AuthContext'

export function TeacherHomePage() {
  const { me } = useAuth()
  return (
    <div>
      <PageHeader
        title={`Welcome, ${me?.full_name ?? ''}`}
        description="Answer scripts assigned to you for evaluation appear here."
      />
      <EmptyState
        icon={<ClipboardList aria-hidden className="h-10 w-10" />}
        title="No scripts assigned to you"
      >
        When an administrator assigns a bundle of answer scripts to you, it will be listed here
        with its due date and progress.
      </EmptyState>
    </div>
  )
}
