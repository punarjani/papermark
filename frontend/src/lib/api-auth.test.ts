import { AxiosError, AxiosHeaders, type AxiosAdapter, type InternalAxiosRequestConfig } from 'axios'
import { describe, expect, it, vi } from 'vitest'

import { createApiClient, type TokenSource } from './api'

/** Adapter that answers each request with the next status and records the auth header. */
function scriptedAdapter(statuses: number[]) {
  const seen: Array<string | undefined> = []
  const adapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
    seen.push(config.headers.get('Authorization') as string | undefined)
    const status = statuses.shift() ?? 200
    const response = { status, statusText: '', data: {}, headers: {}, config }
    if (status >= 400) {
      throw new AxiosError('failed', 'ERR_BAD_REQUEST', config, undefined, response)
    }
    return response
  }
  return { adapter, seen }
}

function tokens(overrides: Partial<TokenSource> = {}): TokenSource {
  return {
    getToken: vi.fn(async () => 'token-1'),
    refresh: vi.fn(async () => 'token-2'),
    onUnauthenticated: vi.fn(),
    ...overrides,
  }
}

describe('API client authentication', () => {
  it('attaches the current access token', async () => {
    const { adapter, seen } = scriptedAdapter([200])
    const client = createApiClient('https://api.example.test', tokens())
    await client.get('/me', { adapter })
    expect(seen).toEqual(['Bearer token-1'])
  })

  it('sends no Authorization header when signed out', async () => {
    const { adapter, seen } = scriptedAdapter([200])
    const client = createApiClient('https://api.example.test', tokens({ getToken: async () => null }))
    await client.get('/health', { adapter, headers: new AxiosHeaders() })
    expect(seen).toEqual([undefined])
  })

  it('refreshes once on 401 and retries with the new token', async () => {
    const { adapter, seen } = scriptedAdapter([401, 200])
    const source = tokens({ getToken: vi.fn().mockResolvedValueOnce('old').mockResolvedValue('token-2') })
    const client = createApiClient('https://api.example.test', source)
    const response = await client.get('/me', { adapter })
    expect(response.status).toBe(200)
    expect(source.refresh).toHaveBeenCalledTimes(1)
    expect(seen).toEqual(['Bearer old', 'Bearer token-2'])
    expect(source.onUnauthenticated).not.toHaveBeenCalled()
  })

  it('signs out when the refreshed session is still rejected', async () => {
    const { adapter } = scriptedAdapter([401, 401])
    const source = tokens()
    const client = createApiClient('https://api.example.test', source)
    await expect(client.get('/me', { adapter })).rejects.toBeInstanceOf(AxiosError)
    expect(source.refresh).toHaveBeenCalledTimes(1)
    expect(source.onUnauthenticated).toHaveBeenCalledTimes(1)
  })

  it('signs out without retrying when the session cannot be refreshed', async () => {
    const { adapter, seen } = scriptedAdapter([401])
    const source = tokens({ refresh: vi.fn(async () => null) })
    const client = createApiClient('https://api.example.test', source)
    await expect(client.get('/me', { adapter })).rejects.toBeInstanceOf(AxiosError)
    expect(seen).toHaveLength(1)
    expect(source.onUnauthenticated).toHaveBeenCalledTimes(1)
  })

  it('does not refresh on 403 (role failure is not a session problem)', async () => {
    const { adapter } = scriptedAdapter([403])
    const source = tokens()
    const client = createApiClient('https://api.example.test', source)
    await expect(client.get('/teachers', { adapter })).rejects.toBeInstanceOf(AxiosError)
    expect(source.refresh).not.toHaveBeenCalled()
    expect(source.onUnauthenticated).not.toHaveBeenCalled()
  })
})
