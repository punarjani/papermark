import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { createMemoryRouter, RouterProvider, type RouteObject } from 'react-router'
import { vi } from 'vitest'

import type { Me } from '../api/types'
import { ToastProvider } from '../components/ui/Toast'
import { AuthContext, type AuthState } from '../features/auth/AuthContext'

export function makeMe(overrides: Partial<Me> = {}): Me {
  return {
    id: '00000000-0000-4000-8000-000000000001',
    email: 'synthetic.user@example.test',
    full_name: 'Synthetic User',
    role: 'teacher',
    employee_code: null,
    department: null,
    phone: null,
    is_active: true,
    last_login_at: null,
    created_at: '2026-11-29T00:00:00Z',
    permissions: [],
    ...overrides,
  }
}

export function makeAuth(overrides: Partial<AuthState> = {}): AuthState {
  return {
    status: 'signedIn',
    session: null,
    me: makeMe(),
    meError: null,
    meLoading: false,
    passwordSetupPending: false,
    sessionExpired: false,
    signOut: vi.fn(async () => {}),
    reloadMe: vi.fn(),
    ...overrides,
  }
}

/** Render routes in memory with a fixed auth state (no Supabase, no network). */
export function renderRoutes(
  routes: RouteObject[],
  { auth = makeAuth(), path = '/' }: { auth?: AuthState; path?: string } = {},
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  const utils = render(
    <QueryClientProvider client={queryClient}>
      <AuthContext.Provider value={auth}>
        <ToastProvider>
          <RouterProvider router={router} />
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  )
  return { ...utils, router, queryClient }
}

export function renderPage(element: ReactElement, options?: { auth?: AuthState; path?: string }) {
  return renderRoutes([{ path: '*', element }], options)
}
