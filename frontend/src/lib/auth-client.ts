/**
 * Supabase Auth, used ONLY for sign-in, session refresh, sign-out and password flows
 * (docs/01 §3). It holds the publishable key; the browser never queries tables directly.
 * All application data comes from the PaperMark API.
 *
 * This is the only module that imports supabase-js, so the rest of the app (and its tests)
 * depend on the small interface below.
 */
import { GoTrueClient, type Session } from '@supabase/auth-js'

import { getEnv } from './env'

export type AuthEvent =
  | 'INITIAL_SESSION'
  | 'SIGNED_IN'
  | 'SIGNED_OUT'
  | 'TOKEN_REFRESHED'
  | 'USER_UPDATED'
  | 'PASSWORD_RECOVERY'
  | 'MFA_CHALLENGE_VERIFIED'

export type { Session }

let client: GoTrueClient | null = null

/** The Supabase Auth client alone (no PostgREST/Realtime/Storage clients in the bundle). */
function auth(): GoTrueClient {
  if (!client) {
    const env = getEnv()
    const projectRef = new URL(env.supabaseUrl).hostname.split('.')[0]
    client = new GoTrueClient({
      url: `${env.supabaseUrl}/auth/v1`,
      headers: { apikey: env.supabasePublishableKey },
      // Same storage key supabase-js uses, so sessions survive a future switch.
      storageKey: `sb-${projectRef}-auth-token`,
      persistSession: true,
      autoRefreshToken: true,
      // Invite and password-recovery links arrive with tokens in the URL.
      detectSessionInUrl: true,
      flowType: 'implicit',
    })
  }
  return client
}

/** Where invite and reset emails send the user (must be in Supabase's Redirect URLs). */
export function setPasswordUrl(): string {
  return `${window.location.origin}/auth/set-password`
}

function friendly(message: string | undefined, fallback: string): string {
  if (!message) return fallback
  if (/invalid login credentials/i.test(message)) return 'Incorrect email or password.'
  if (/email not confirmed/i.test(message)) {
    return 'Your invitation has not been accepted yet. Use the link in the invitation email.'
  }
  if (/banned/i.test(message)) return 'This account has been deactivated.'
  if (/rate limit|too many/i.test(message)) return 'Too many attempts. Please wait and try again.'
  if (/should be different/i.test(message)) {
    return 'The new password must be different from the old one.'
  }
  if (/reauthenticat|nonce/i.test(message)) {
    return 'For security, sign out and sign in again before changing your password.'
  }
  return message
}

export const authClient = {
  async getSession(): Promise<Session | null> {
    const { data } = await auth().getSession()
    return data.session
  },

  async getAccessToken(): Promise<string | null> {
    return (await authClient.getSession())?.access_token ?? null
  },

  /** Forces a refresh (after a 401). Returns the new token, or null if the session ended. */
  async refresh(): Promise<string | null> {
    const { data, error } = await auth().refreshSession()
    if (error) return null
    return data.session?.access_token ?? null
  },

  onChange(callback: (event: AuthEvent, session: Session | null) => void): () => void {
    const { data } = auth().onAuthStateChange((event, session) =>
      callback(event as AuthEvent, session),
    )
    return () => data.subscription.unsubscribe()
  },

  /** Expected failures are returned as a user-facing message (null = success). */
  async signIn(email: string, password: string): Promise<string | null> {
    const { error } = await auth().signInWithPassword({ email, password })
    return error ? friendly(error.message, 'Sign-in failed.') : null
  },

  async signOut(): Promise<void> {
    // 'local' clears this browser's session even if the server is unreachable.
    await auth().signOut({ scope: 'local' })
  },

  async requestPasswordReset(email: string): Promise<string | null> {
    const { error } = await auth().resetPasswordForEmail(email, {
      redirectTo: setPasswordUrl(),
    })
    // Do not reveal whether the address exists; only surface rate limiting.
    return error && /rate limit|too many/i.test(error.message)
      ? friendly(error.message, 'Request failed.')
      : null
  },

  async updatePassword(password: string): Promise<string | null> {
    const { error } = await auth().updateUser({ password })
    return error ? friendly(error.message, 'Could not update the password.') : null
  },
}

export type AuthClient = typeof authClient
