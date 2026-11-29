import axios, { AxiosError, type AxiosInstance, type InternalAxiosRequestConfig } from 'axios'

import { getEnv } from './env'

/** Error envelope returned by the PaperMark API (docs/03-api-specification.md §1). */
export interface ApiErrorBody {
  error: {
    code: string
    message: string
    details: Array<Record<string, unknown>>
    request_id: string | null
  }
}

export interface ApiErrorDetail {
  field?: string
  issue?: string
  message?: string
}

export class ApiError extends Error {
  readonly status: number | null
  readonly code: string
  readonly requestId: string | null
  readonly details: ApiErrorDetail[]

  constructor(
    status: number | null,
    code: string,
    message: string,
    requestId: string | null,
    details: ApiErrorDetail[] = [],
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.requestId = requestId
    this.details = details
  }
}

export function toApiError(err: unknown): ApiError {
  if (err instanceof ApiError) return err
  if (err instanceof AxiosError) {
    const body = err.response?.data as Partial<ApiErrorBody> | undefined
    if (body?.error) {
      return new ApiError(
        err.response?.status ?? null,
        body.error.code,
        body.error.message,
        body.error.request_id,
        (body.error.details ?? []) as ApiErrorDetail[],
      )
    }
    if (err.code === AxiosError.ECONNABORTED || err.code === AxiosError.ETIMEDOUT) {
      return new ApiError(null, 'TIMEOUT', TIMEOUT_MESSAGE, null)
    }
    if (!err.response) {
      return new ApiError(null, 'NETWORK_ERROR', 'Cannot reach the PaperMark server.', null)
    }
    // A 502/503/504 without our error envelope comes from the hosting proxy, typically while
    // a sleeping free-tier instance is starting.
    if ([502, 503, 504].includes(err.response.status)) {
      return new ApiError(err.response.status, 'SERVICE_UNAVAILABLE', UNAVAILABLE_MESSAGE, null)
    }
    return new ApiError(err.response.status, 'HTTP_ERROR', err.message, null)
  }
  return new ApiError(null, 'UNKNOWN', 'Unexpected error.', null)
}

const TIMEOUT_MESSAGE =
  'The server took too long to respond. It may be starting up after being idle. Please try again.'
const UNAVAILABLE_MESSAGE =
  'The server is starting up or temporarily unavailable. Please try again in a minute.'

/** True for errors that usually clear on their own once a sleeping server has started. */
export function isTransientError(err: ApiError): boolean {
  return ['TIMEOUT', 'NETWORK_ERROR', 'SERVICE_UNAVAILABLE'].includes(err.code)
}

/**
 * Request timeout. Render Free instances sleep when idle and can take up to about a minute
 * to start, so the first request must be allowed to wait that long.
 */
export const API_TIMEOUT_MS = 90_000

/** How the API client obtains and renews the user's access token (see lib/auth-client.ts). */
export interface TokenSource {
  getToken(): Promise<string | null>
  /** Returns a fresh token after a 401, or null when the session cannot be renewed. */
  refresh(): Promise<string | null>
  /** Called when the API still rejects the session after a refresh. */
  onUnauthenticated(): void
}

type RetriableConfig = InternalAxiosRequestConfig & { _authRetried?: boolean }

export function createApiClient(baseURL: string, tokens?: TokenSource): AxiosInstance {
  const instance = axios.create({
    baseURL,
    timeout: API_TIMEOUT_MS,
    headers: { Accept: 'application/json' },
  })
  if (!tokens) return instance

  instance.interceptors.request.use(async (config) => {
    const token = await tokens.getToken()
    if (token) config.headers.set('Authorization', `Bearer ${token}`)
    return config
  })

  // A 401 usually means the access token expired between refreshes: renew once and retry.
  instance.interceptors.response.use(undefined, async (error: unknown) => {
    if (!(error instanceof AxiosError) || error.response?.status !== 401 || !error.config) {
      throw error
    }
    const config = error.config as RetriableConfig
    if (!config._authRetried) {
      config._authRetried = true
      const fresh = await tokens.refresh()
      if (fresh) {
        config.headers.set('Authorization', `Bearer ${fresh}`)
        return instance.request(config)
      }
    }
    tokens.onUnauthenticated()
    throw error
  })
  return instance
}

let client: AxiosInstance | null = null
let tokenSource: TokenSource | undefined

/** Installed once by the AuthProvider before any authenticated request is made. */
export function configureApiAuth(source: TokenSource): void {
  tokenSource = source
  client = null
}

export function api(): AxiosInstance {
  client ??= createApiClient(getEnv().apiBaseUrl, tokenSource)
  return client
}
