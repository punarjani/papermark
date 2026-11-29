/** Client-side password policy. Supabase enforces its own minimum as well. */
export const MIN_PASSWORD_LENGTH = 10

export function passwordProblem(password: string, confirmation: string): string | null {
  if (password.length < MIN_PASSWORD_LENGTH) {
    return `Use at least ${MIN_PASSWORD_LENGTH} characters.`
  }
  if (!/[A-Za-z]/.test(password) || !/\d/.test(password)) {
    return 'Use both letters and numbers.'
  }
  if (password !== confirmation) return 'The passwords do not match.'
  return null
}
