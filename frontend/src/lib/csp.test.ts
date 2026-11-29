import { describe, expect, it } from 'vitest'

import { buildCsp, origin } from './csp'

describe('content security policy', () => {
  it('allows only this deployment API and Supabase origins', () => {
    const csp = buildCsp('https://papermark-api-dev.onrender.com/api/v1', 'https://abc.supabase.co')
    expect(csp).toContain("connect-src 'self' https://papermark-api-dev.onrender.com https://abc.supabase.co")
    expect(csp).toContain("script-src 'self'")
    expect(csp).not.toContain("script-src 'self' 'unsafe")
    expect(csp).toContain("frame-ancestors 'none'")
    expect(csp).toContain("object-src 'none'")
  })

  it('ignores missing or non-http origins', () => {
    expect(origin(undefined)).toBeNull()
    expect(origin('javascript:alert(1)')).toBeNull()
    expect(buildCsp(undefined, 'not a url')).toContain("connect-src 'self';")
  })
})
