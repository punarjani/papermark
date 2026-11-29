/// <reference types="vitest/config" />
import { appendFileSync, existsSync } from 'node:fs'
import { join } from 'node:path'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv, type Plugin } from 'vite'

import { buildCsp } from './src/lib/csp.ts'

/** Adds the environment's Content-Security-Policy to dist/_headers (Cloudflare Pages). */
function cspHeaders(csp: string): Plugin {
  let outDir = 'dist'
  return {
    name: 'papermark-csp-headers',
    apply: 'build',
    configResolved(config) {
      outDir = config.build.outDir
    },
    closeBundle() {
      const file = join(outDir, '_headers')
      if (!existsSync(file)) return
      appendFileSync(file, `\n# Generated at build time from VITE_API_BASE_URL and VITE_SUPABASE_URL.\n/*\n  Content-Security-Policy: ${csp}\n`)
    },
  }
}

export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, process.cwd(), 'VITE_'), ...process.env }
  const csp = buildCsp(env.VITE_API_BASE_URL, env.VITE_SUPABASE_URL)
  return {
    plugins: [react(), tailwindcss(), cspHeaders(csp)],
    server: { port: 5173, strictPort: true },
    // `vite preview` serves the same policy, so browser tests run under the real CSP.
    preview: { headers: { 'Content-Security-Policy': csp } },
    build: { sourcemap: false },
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/test/setup.ts'],
      include: ['src/**/*.test.{ts,tsx}'],
      css: false,
    },
  }
})
