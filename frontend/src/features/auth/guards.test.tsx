import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { ApiError } from '../../lib/api'
import { makeAuth, makeMe, renderRoutes } from '../../test/utils'
import { HomeRedirect, RequireAuth, RequireRole } from './guards'

const routes = [
  { path: '/', element: <HomeRedirect /> },
  { path: '/login', element: <p>login page</p> },
  {
    element: <RequireAuth />,
    children: [
      {
        path: '/admin',
        element: <RequireRole role="admin" />,
        children: [{ index: true, element: <p>admin area</p> }],
      },
      {
        path: '/teacher',
        element: <RequireRole role="teacher" />,
        children: [{ index: true, element: <p>teacher area</p> }],
      },
    ],
  },
]

describe('route guards', () => {
  it('sends signed-out users to the login page', async () => {
    const { router } = renderRoutes(routes, {
      auth: makeAuth({ status: 'signedOut', me: undefined }),
      path: '/admin',
    })
    expect(await screen.findByText('login page')).toBeInTheDocument()
    expect(router.state.location.state).toEqual({ from: '/admin' })
  })

  it('waits while the session or profile is loading', () => {
    renderRoutes(routes, { auth: makeAuth({ meLoading: true, me: undefined }), path: '/admin' })
    expect(screen.getByRole('status')).toHaveTextContent('Checking your session')
    expect(screen.queryByText('admin area')).not.toBeInTheDocument()
  })

  it('shows a teacher only the teacher area', async () => {
    renderRoutes(routes, { auth: makeAuth({ me: makeMe({ role: 'teacher' }) }), path: '/admin' })
    expect(await screen.findByText('This area is not available to you')).toBeInTheDocument()
    expect(screen.queryByText('admin area')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to your dashboard' })).toHaveAttribute(
      'href',
      '/teacher',
    )
  })

  it('lets an admin into the admin area', async () => {
    renderRoutes(routes, { auth: makeAuth({ me: makeMe({ role: 'admin' }) }), path: '/admin' })
    expect(await screen.findByText('admin area')).toBeInTheDocument()
  })

  it.each([
    ['admin', 'admin area'],
    ['teacher', 'teacher area'],
  ] as const)('redirects / to the %s home', async (role, text) => {
    renderRoutes(routes, { auth: makeAuth({ me: makeMe({ role }) }), path: '/' })
    expect(await screen.findByText(text)).toBeInTheDocument()
  })

  it('refuses a login without a PaperMark account and offers sign-out', async () => {
    const auth = makeAuth({
      me: undefined,
      meError: new ApiError(403, 'FORBIDDEN', 'No PaperMark account is linked to this login', 'r1'),
    })
    renderRoutes(routes, { auth, path: '/teacher' })
    expect(await screen.findByText('No PaperMark account is linked to this login')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(auth.signOut).toHaveBeenCalled()
  })

  it('offers a retry when the server is starting up', async () => {
    const auth = makeAuth({
      me: undefined,
      meError: new ApiError(null, 'TIMEOUT', 'The server took too long to respond.', null),
    })
    renderRoutes(routes, { auth, path: '/teacher' })
    await userEvent.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(auth.reloadMe).toHaveBeenCalled()
  })
})
