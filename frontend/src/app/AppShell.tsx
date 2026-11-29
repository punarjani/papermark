import { BookOpenCheck, Cog, FileCheck2, History, LayoutDashboard, Link2, LogOut, Menu, Settings, Sparkles, UserRound, Users, X } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, NavLink, Outlet } from 'react-router'

import type { UserRole } from '../api/types'
import { Badge } from '../components/ui/misc'
import { useAuth } from '../features/auth/AuthContext'
import { homePath } from '../features/auth/paths'

interface NavItem {
  to: string
  label: string
  icon: ReactNode
  end?: boolean
}

const icon = 'h-4 w-4'
const NAV: Record<UserRole, NavItem[]> = {
  admin: [
    { to: '/admin', label: 'Dashboard', icon: <LayoutDashboard aria-hidden className={icon} />, end: true },
    { to: '/admin/exams', label: 'Exams', icon: <BookOpenCheck aria-hidden className={icon} /> },
    { to: '/admin/teachers', label: 'Teachers', icon: <Users aria-hidden className={icon} /> },
    { to: '/admin/integrations', label: 'Integrations', icon: <Link2 aria-hidden className={icon} /> },
    { to: '/admin/ai', label: 'AI settings', icon: <Sparkles aria-hidden className={icon} /> },
    { to: '/admin/jobs', label: 'Background jobs', icon: <Cog aria-hidden className={icon} /> },
    { to: '/admin/audit', label: 'Audit log', icon: <History aria-hidden className={icon} /> },
    { to: '/admin/settings', label: 'Settings', icon: <Settings aria-hidden className={icon} /> },
  ],
  teacher: [
    { to: '/teacher', label: 'Dashboard', icon: <LayoutDashboard aria-hidden className={icon} />, end: true },
  ],
}

function NavItems({ items, onNavigate }: { items: NavItem[]; onNavigate?: () => void }) {
  return (
    <ul className="space-y-1">
      {items.map((item) => (
        <li key={item.to}>
          <NavLink
            to={item.to}
            end={item.end}
            onClick={onNavigate}
            className={({ isActive }) =>
              `flex items-center gap-2 rounded-md px-3 py-2 text-sm font-medium ${
                isActive ? 'bg-indigo-50 text-indigo-700' : 'text-slate-700 hover:bg-slate-100'
              }`
            }
          >
            {item.icon}
            {item.label}
          </NavLink>
        </li>
      ))}
    </ul>
  )
}

/** Layout for signed-in users. Menus depend on the role from the API, not the token. */
export function AppShell() {
  const { me, signOut } = useAuth()
  const [menuOpen, setMenuOpen] = useState(false)
  if (!me) return null
  const items = [
    ...NAV[me.role],
    { to: '/account', label: 'My account', icon: <UserRound aria-hidden className={icon} /> },
  ]

  return (
    <div className="flex min-h-full flex-col">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white">
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-3 px-4">
          <button
            type="button"
            className="rounded p-1.5 text-slate-600 hover:bg-slate-100 md:hidden"
            onClick={() => setMenuOpen((v) => !v)}
            aria-label={menuOpen ? 'Close menu' : 'Open menu'}
            aria-expanded={menuOpen}
          >
            {menuOpen ? <X aria-hidden className="h-5 w-5" /> : <Menu aria-hidden className="h-5 w-5" />}
          </button>
          <Link to={homePath(me.role)} className="flex items-center gap-2">
            <FileCheck2 aria-hidden className="h-6 w-6 text-indigo-600" />
            <span className="text-lg font-semibold tracking-tight">PaperMark</span>
          </Link>
          <div className="ml-auto flex items-center gap-3">
            <div className="hidden text-right sm:block">
              <p className="text-sm font-medium text-slate-900">{me.full_name}</p>
              <p className="text-xs text-slate-500">{me.email}</p>
            </div>
            <Badge tone={me.role === 'admin' ? 'info' : 'neutral'}>
              {me.role === 'admin' ? 'Administrator' : 'Teacher'}
            </Badge>
            <button
              type="button"
              onClick={() => void signOut()}
              className="flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-sm text-slate-700 hover:bg-slate-100"
            >
              <LogOut aria-hidden className="h-4 w-4" />
              <span className="hidden sm:inline">Sign out</span>
            </button>
          </div>
        </div>
      </header>

      <div className="mx-auto flex w-full max-w-7xl flex-1">
        <nav aria-label="Main" className="hidden w-56 shrink-0 border-r border-slate-200 px-3 py-6 md:block">
          <NavItems items={items} />
        </nav>
        {menuOpen && (
          <nav aria-label="Main" className="fixed inset-x-0 top-14 z-20 border-b border-slate-200 bg-white p-3 shadow md:hidden">
            <NavItems items={items} onNavigate={() => setMenuOpen(false)} />
          </nav>
        )}
        <main className="min-w-0 flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
