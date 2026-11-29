import type { Page, Route } from '@playwright/test'

export const API = 'http://api.e2e.test/api/v1'
const PROJECT = 'e2eproject'

/** A tiny valid PDF with `pages` A4 pages, each with a line of text (synthetic content). */
export function syntheticPdf(pages = 2): Buffer {
  const objs: string[] = []
  const kids = Array.from({ length: pages }, (_, i) => `${3 + i * 2} 0 R`).join(' ')
  objs.push('<< /Type /Catalog /Pages 2 0 R >>')
  objs.push(`<< /Type /Pages /Kids [${kids}] /Count ${pages} >>`)
  for (let i = 0; i < pages; i++) {
    const content = `BT /F1 18 Tf 72 760 Td (Synthetic answer script page ${i + 1}) Tj ET`
    objs.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents ${4 + i * 2} 0 R ` +
        `/Resources << /Font << /F1 ${3 + pages * 2} 0 R >> >> >>`,
    )
    objs.push(`<< /Length ${content.length} >>\nstream\n${content}\nendstream`)
  }
  objs.push('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>')
  let out = '%PDF-1.4\n'
  const offsets: number[] = []
  objs.forEach((o, i) => {
    offsets.push(out.length)
    out += `${i + 1} 0 obj\n${o}\nendobj\n`
  })
  const xref = out.length
  out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n`
  for (const off of offsets) out += `${String(off).padStart(10, '0')} 00000 n \n`
  out += `trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`
  return Buffer.from(out, 'latin1')
}

function fakeJwt(sub: string): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString('base64url')
  const exp = Math.floor(Date.now() / 1000) + 3600
  return `${b64({ alg: 'HS256', typ: 'JWT' })}.${b64({ sub, exp, aud: 'authenticated', role: 'authenticated' })}.sig`
}

export interface FakeUser {
  id: string
  email: string
  full_name: string
  role: 'admin' | 'teacher'
}

/** Seed a signed-in Supabase session and answer the auth endpoints (no real project). */
export async function signIn(page: Page, user: FakeUser): Promise<void> {
  const token = fakeJwt(user.id)
  const session = {
    access_token: token,
    refresh_token: 'e2e-refresh',
    token_type: 'bearer',
    expires_in: 3600,
    expires_at: Math.floor(Date.now() / 1000) + 3600,
    user: { id: user.id, email: user.email, aud: 'authenticated', role: 'authenticated', app_metadata: {}, user_metadata: {} },
  }
  await page.addInitScript(
    ([key, value]) => window.localStorage.setItem(key, value),
    [`sb-${PROJECT}-auth-token`, JSON.stringify(session)] as const,
  )
  await page.route(`https://${PROJECT}.supabase.co/auth/v1/**`, (route) =>
    route.fulfill({ json: route.request().url().includes('/user') ? session.user : session }),
  )
  await page.route(`${API}/me`, (route) =>
    route.fulfill({
      json: {
        ...user, employee_code: null, department: null, phone: null, is_active: true, last_login_at: null,
        created_at: '2026-11-29T00:00:00Z', permissions: [],
      },
    }),
  )
}

export function json(route: Route, body: unknown, status = 200) {
  return route.fulfill({ status, json: body })
}

/** Collect Content-Security-Policy violations reported by the browser. */
export function cspViolations(page: Page): string[] {
  const found: string[] = []
  page.on('console', (m) => {
    if (/Content Security Policy|Refused to/i.test(m.text())) found.push(m.text())
  })
  void page.addInitScript(() => {
    document.addEventListener('securitypolicyviolation', (e) => {
      console.error(`Refused to load (CSP ${e.violatedDirective}): ${e.blockedURI}`)
    })
  })
  return found
}
