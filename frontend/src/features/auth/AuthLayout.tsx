import { FileCheck2 } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

/** Centered card used by the sign-in and password pages. */
export function AuthLayout({
  title,
  subtitle,
  children,
  footer,
}: {
  title: string
  subtitle?: string
  children: ReactNode
  footer?: ReactNode
}) {
  return (
    <div className="flex min-h-full flex-col items-center justify-center px-4 py-12">
      <div className="mb-6 flex items-center gap-2">
        <FileCheck2 aria-hidden className="h-8 w-8 text-indigo-600" />
        <span className="text-2xl font-semibold tracking-tight">PaperMark</span>
      </div>
      <main className="w-full max-w-sm rounded-lg bg-white p-6 shadow-sm ring-1 ring-slate-200">
        <h1 className="text-lg font-semibold text-slate-900">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-600">{subtitle}</p>}
        <div className="mt-5">{children}</div>
      </main>
      <div className="mt-4 text-sm text-slate-600">{footer}</div>
      <Link to="/status" className="mt-8 text-xs text-slate-500 hover:text-slate-700">
        System status
      </Link>
    </div>
  )
}
