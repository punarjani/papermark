import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'

import { getMe } from '../../api/me'
import { configureApiAuth, isTransientError, type ApiError } from '../../lib/api'
import { authClient, type Session } from '../../lib/auth-client'
import { AuthContext, type AuthState, type AuthStatus } from './AuthContext'

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [status, setStatus] = useState<AuthStatus>('loading')
  const [session, setSession] = useState<Session | null>(null)
  const [passwordSetupPending, setPasswordSetupPending] = useState(false)
  const [sessionExpired, setSessionExpired] = useState(false)

  const signOut = useCallback(async () => {
    await authClient.signOut()
    queryClient.clear()
    setSession(null)
    setStatus('signedOut')
  }, [queryClient])

  // The API client asks the auth client for tokens; on an unrecoverable 401 we sign out.
  useEffect(() => {
    configureApiAuth({
      getToken: () => authClient.getAccessToken(),
      refresh: () => authClient.refresh(),
      onUnauthenticated: () => {
        setSessionExpired(true)
        void signOut()
      },
    })
  }, [signOut])

  useEffect(() => {
    let active = true
    void authClient.getSession().then((s) => {
      if (!active) return
      setSession(s)
      setStatus(s ? 'signedIn' : 'signedOut')
    })
    const unsubscribe = authClient.onChange((event, s) => {
      if (event === 'PASSWORD_RECOVERY') setPasswordSetupPending(true)
      if (event === 'SIGNED_IN') setSessionExpired(false)
      setSession(s)
      setStatus(s ? 'signedIn' : 'signedOut')
      if (!s) queryClient.clear()
    })
    return () => {
      active = false
      unsubscribe()
    }
  }, [queryClient])

  const userId = session?.user.id
  const meQuery = useQuery({
    queryKey: ['me', userId],
    queryFn: getMe,
    enabled: Boolean(userId),
    retry: (count, err) => count < 2 && isTransientError(err as ApiError),
    staleTime: 60_000,
  })

  const value = useMemo<AuthState>(
    () => ({
      status,
      session,
      me: meQuery.data,
      meError: (meQuery.error as ApiError | null) ?? null,
      meLoading: Boolean(userId) && meQuery.isPending,
      passwordSetupPending,
      sessionExpired,
      signOut,
      reloadMe: () => void meQuery.refetch(),
    }),
    [status, session, meQuery, userId, passwordSetupPending, sessionExpired, signOut],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
