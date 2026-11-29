import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../lib/api'
import { authClient } from '../../lib/auth-client'
import { makeAuth, renderRoutes } from '../../test/utils'
import { LoginPage } from './LoginPage'

vi.mock('../../lib/auth-client', () => ({
  authClient: { signIn: vi.fn() },
}))

function renderLogin(from?: string, auth = makeAuth({ status: 'signedOut', me: undefined })) {
  const routes = [
    { path: '/login', element: <LoginPage /> },
    { path: '/', element: <p>home</p> },
    { path: '/admin/teachers', element: <p>teachers</p> },
  ]
  const result = renderRoutes(routes, { auth, path: '/login' })
  if (from) void result.router.navigate('/login', { state: { from } })
  return result
}

async function fillAndSubmit() {
  await userEvent.type(screen.getByLabelText(/Email/), 'teacher@example.test')
  await userEvent.type(screen.getByLabelText(/Password/), 'correct horse 42')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
}

describe('LoginPage', () => {
  beforeEach(() => vi.mocked(authClient.signIn).mockReset())

  it('requires both fields', async () => {
    renderLogin()
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter your email and password.')
    expect(authClient.signIn).not.toHaveBeenCalled()
  })

  it('shows the sign-in error', async () => {
    vi.mocked(authClient.signIn).mockResolvedValue('Incorrect email or password.')
    renderLogin()
    await fillAndSubmit()
    expect(await screen.findByRole('alert')).toHaveTextContent('Incorrect email or password.')
  })

  it('returns to the page the user wanted', async () => {
    vi.mocked(authClient.signIn).mockResolvedValue(null)
    renderLogin('/admin/teachers')
    await fillAndSubmit()
    expect(await screen.findByText('teachers')).toBeInTheDocument()
    expect(authClient.signIn).toHaveBeenCalledWith('teacher@example.test', 'correct horse 42')
  })

  it.each(['https://evil.example/', '//evil.example/x'])(
    'ignores an external redirect target (%s)',
    async (from) => {
      vi.mocked(authClient.signIn).mockResolvedValue(null)
      const { router } = renderLogin(from)
      await fillAndSubmit()
      expect(await screen.findByText('home')).toBeInTheDocument()
      expect(router.state.location.pathname).toBe('/')
    },
  )

  it('explains when the account is not allowed in', async () => {
    const auth = makeAuth({
      me: undefined,
      meError: new ApiError(403, 'FORBIDDEN', 'This account has been deactivated', 'r'),
    })
    renderLogin(undefined, auth)
    expect(screen.getByRole('alert')).toHaveTextContent('This account has been deactivated')
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(auth.signOut).toHaveBeenCalled()
  })

  it('tells the user when the session expired', () => {
    renderLogin(undefined, makeAuth({ status: 'signedOut', me: undefined, sessionExpired: true }))
    expect(screen.getByRole('status')).toHaveTextContent('Your session has ended')
  })
})
