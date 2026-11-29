import { createContext, useContext } from 'react'

import type { Me } from '../../api/types'
import type { ApiError } from '../../lib/api'
import type { Session } from '../../lib/auth-client'

export type AuthStatus = 'loading' | 'signedOut' | 'signedIn'

export interface AuthState {
  status: AuthStatus
  session: Session | null
  /** Profile from the PaperMark API. The role shown and enforced comes from here. */
  me: Me | undefined
  meError: ApiError | null
  meLoading: boolean
  /** True after the user arrived through a password-recovery or invite link. */
  passwordSetupPending: boolean
  /** Set when the API rejected the session even after a refresh. */
  sessionExpired: boolean
  signOut(): Promise<void>
  reloadMe(): void
}

export const AuthContext = createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>')
  return ctx
}
