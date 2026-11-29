import { CircleAlert, CircleCheck, Info, TriangleAlert } from 'lucide-react'
import type { ReactNode } from 'react'

type Tone = 'error' | 'success' | 'info' | 'warning'

const TONES: Record<Tone, { box: string; icon: ReactNode }> = {
  error: {
    box: 'bg-red-50 text-red-800 ring-red-200',
    icon: <CircleAlert aria-hidden className="h-5 w-5 shrink-0" />,
  },
  success: {
    box: 'bg-emerald-50 text-emerald-800 ring-emerald-200',
    icon: <CircleCheck aria-hidden className="h-5 w-5 shrink-0" />,
  },
  info: {
    box: 'bg-sky-50 text-sky-800 ring-sky-200',
    icon: <Info aria-hidden className="h-5 w-5 shrink-0" />,
  },
  warning: {
    box: 'bg-amber-50 text-amber-900 ring-amber-200',
    icon: <TriangleAlert aria-hidden className="h-5 w-5 shrink-0" />,
  },
}

export function Alert({
  tone = 'info',
  title,
  children,
}: {
  tone?: Tone
  title?: string
  children?: ReactNode
}) {
  const { box, icon } = TONES[tone]
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={`flex gap-2 rounded-md p-3 text-sm ring-1 ring-inset ${box}`}
    >
      {icon}
      <div>
        {title && <p className="font-medium">{title}</p>}
        {children && <div className={title ? 'mt-0.5' : ''}>{children}</div>}
      </div>
    </div>
  )
}
