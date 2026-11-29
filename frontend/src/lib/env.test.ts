import { describe, expect, it } from 'vitest'

import { parseEnv } from './env'

// Synthetic, low-entropy fake keys assembled at runtime. They only have the shape of real
// keys, and no key-like literal is committed (keeps secret scanners free of false positives).
const fakeKey = (prefix: string) => `${prefix}_${'x'.repeat(12)}`

const base = {
  VITE_API_BASE_URL: 'http://localhost:8000/api/v1',
  VITE_SUPABASE_URL: 'https://example-project.supabase.co',
  VITE_SUPABASE_PUBLISHABLE_KEY: fakeKey('sb_publishable'),
}

describe('parseEnv', () => {
  it('requires VITE_API_BASE_URL', () => {
    expect(() => parseEnv({ ...base, VITE_API_BASE_URL: undefined })).toThrow(
      /VITE_API_BASE_URL is not set/,
    )
  })

  it('rejects relative API URLs', () => {
    expect(() => parseEnv({ ...base, VITE_API_BASE_URL: '/api' })).toThrow(/absolute/)
  })

  it('strips trailing slashes', () => {
    const env = parseEnv({
      ...base,
      VITE_API_BASE_URL: 'http://localhost:8000/api/v1/',
      VITE_SUPABASE_URL: 'https://example-project.supabase.co/',
    })
    expect(env.apiBaseUrl).toBe('http://localhost:8000/api/v1')
    expect(env.supabaseUrl).toBe('https://example-project.supabase.co')
  })

  it('requires the Supabase URL and publishable key (Phase 1 sign-in)', () => {
    expect(() => parseEnv({ ...base, VITE_SUPABASE_URL: undefined })).toThrow(
      /VITE_SUPABASE_URL is not set/,
    )
    expect(() => parseEnv({ ...base, VITE_SUPABASE_PUBLISHABLE_KEY: ' ' })).toThrow(
      /VITE_SUPABASE_PUBLISHABLE_KEY is not set/,
    )
  })

  it('rejects a plain-http Supabase URL outside localhost', () => {
    expect(() => parseEnv({ ...base, VITE_SUPABASE_URL: 'http://example.supabase.co' })).toThrow(
      /https/,
    )
  })

  it('refuses a new-style Supabase secret key', () => {
    expect(() => parseEnv({ ...base, VITE_SUPABASE_PUBLISHABLE_KEY: fakeKey('sb_secret') })).toThrow(
      /SECRET key/,
    )
  })

  it('refuses a legacy service_role JWT key', () => {
    const payload = btoa(JSON.stringify({ role: 'service_role' }))
    expect(() =>
      parseEnv({
        ...base,
        VITE_SUPABASE_PUBLISHABLE_KEY: `${btoa(JSON.stringify({ alg: 'none' }))}.${payload}.sig`,
      }),
    ).toThrow(/SECRET key/)
  })

  it('accepts a publishable key', () => {
    expect(parseEnv(base).supabasePublishableKey).toBe(fakeKey('sb_publishable'))
  })
})
