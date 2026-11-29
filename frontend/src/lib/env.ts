/**
 * Build-time configuration. Every VITE_* value is embedded in the public JavaScript bundle,
 * so only public values belong here. Never put the Supabase secret/service-role key in a
 * VITE_* variable.
 */

export interface AppEnv {
  apiBaseUrl: string
  supabaseUrl: string
  supabasePublishableKey: string
}

const LOCAL_HOST = /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?(\/|$)/

function absoluteUrl(name: string, value: string | undefined, hint: string): string {
  const url = value?.trim().replace(/\/+$/, '')
  if (!url) throw new Error(`${name} is not set. ${hint}`)
  if (!/^https:\/\//.test(url) && !LOCAL_HOST.test(url)) {
    throw new Error(`${name} must be an absolute https:// URL (http only for localhost).`)
  }
  return url
}

export function parseEnv(raw: Record<string, string | undefined>): AppEnv {
  const hint = 'Copy frontend/.env.example to .env.local.'
  const apiBaseUrl = raw.VITE_API_BASE_URL?.trim().replace(/\/+$/, '')
  if (!apiBaseUrl) throw new Error(`VITE_API_BASE_URL is not set. ${hint}`)
  if (!/^https?:\/\//.test(apiBaseUrl)) {
    throw new Error('VITE_API_BASE_URL must be an absolute http(s) URL.')
  }

  const supabaseKey = raw.VITE_SUPABASE_PUBLISHABLE_KEY?.trim()
  // Checked before "missing" so a pasted secret key is always reported as such.
  if (supabaseKey && /service_role|sb_secret_/.test(supabaseKey + atobSafe(supabaseKey))) {
    throw new Error('A Supabase SECRET key was supplied to the frontend. Use the publishable key.')
  }
  if (!supabaseKey) throw new Error(`VITE_SUPABASE_PUBLISHABLE_KEY is not set. ${hint}`)

  return {
    apiBaseUrl,
    supabaseUrl: absoluteUrl('VITE_SUPABASE_URL', raw.VITE_SUPABASE_URL, hint),
    supabasePublishableKey: supabaseKey,
  }
}

/** Decode the payload of a legacy JWT-style key so a service_role key can be detected. */
function atobSafe(key: string): string {
  try {
    const payload = key.split('.')[1]
    return payload ? atob(payload.replace(/-/g, '+').replace(/_/g, '/')) : ''
  } catch {
    return ''
  }
}

let cached: AppEnv | null = null

export function getEnv(): AppEnv {
  cached ??= parseEnv(import.meta.env as Record<string, string | undefined>)
  return cached
}
