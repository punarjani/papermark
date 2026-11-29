import { describe, expect, it } from 'vitest'

import { linkError } from './link-error'
import { passwordProblem } from './password'

describe('passwordProblem', () => {
  it.each([
    ['short1', 'short1', /at least 10/],
    ['onlyletterslong', 'onlyletterslong', /letters and numbers/],
    ['1234567890123', '1234567890123', /letters and numbers/],
    ['goodpassword1', 'goodpassword2', /do not match/],
  ])('rejects %s', (password, confirmation, message) => {
    expect(passwordProblem(password, confirmation)).toMatch(message)
  })

  it('accepts a long password with letters and numbers', () => {
    expect(passwordProblem('synthetic pass 2026', 'synthetic pass 2026')).toBeNull()
  })
})

describe('linkError', () => {
  it('is null for a normal invite link', () => {
    expect(linkError('#access_token=x&type=invite')).toBeNull()
  })

  it('explains an expired link', () => {
    expect(
      linkError('#error=access_denied&error_code=otp_expired&error_description=Email+link+is+invalid'),
    ).toMatch(/invalid or has expired/)
  })

  it('shows other errors as plain text', () => {
    expect(linkError('#error=server_error&error_description=Something+went+wrong')).toBe(
      'Something went wrong',
    )
  })
})
