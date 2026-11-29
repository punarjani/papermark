/**
 * Content-Security-Policy for the SPA (docs/06; security finding S-0-1). Built from the
 * deployment's own origins at build time, so each environment allows exactly its API and
 * Supabase project (Auth + Storage signed URLs) and nothing else.
 *
 * Kept free of browser APIs: vite.config.ts imports it.
 */
export function origin(url: string | undefined): string | null {
  if (!url) return null
  try {
    const u = new URL(url)
    return u.protocol === 'https:' || u.protocol === 'http:' ? u.origin : null
  } catch {
    return null
  }
}

export function buildCsp(apiBaseUrl: string | undefined, supabaseUrl: string | undefined): string {
  const connect = ["'self'", origin(apiBaseUrl), origin(supabaseUrl)].filter(Boolean).join(' ')
  return [
    "default-src 'self'",
    "script-src 'self'",
    // Inline style attributes are used for page/annotation geometry; no inline scripts.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    `connect-src ${connect}`,
    // PDF.js worker is served from our own origin.
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join('; ')
}
