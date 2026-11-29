/** Error returned by Supabase in the URL fragment, e.g. an expired invite link. */
export function linkError(hash: string): string | null {
  const params = new URLSearchParams(hash.replace(/^#/, ''))
  const description = params.get('error_description')
  if (!params.get('error') && !description) return null
  if (params.get('error_code') === 'otp_expired') {
    return 'This link is invalid or has expired. Ask your administrator for a new invitation, or request a new password reset.'
  }
  return description?.replace(/\+/g, ' ') ?? 'This link could not be used.'
}
