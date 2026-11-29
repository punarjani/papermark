import { defineConfig } from '@playwright/test'

/**
 * Browser tests against the built app. The API and Supabase Auth are mocked at the network
 * layer (e2e/fixtures.ts), so no backend, credentials or real data are involved.
 *
 * Locally the installed Microsoft Edge is used (ADR 0005 §8). In CI set PW_CHANNEL=chromium
 * after `npx playwright install chromium`.
 */
const channel = process.env.PW_CHANNEL ?? 'msedge'

export default defineConfig({
  testDir: 'e2e',
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? 'github' : 'list',
  use: {
    baseURL: 'http://localhost:4173',
    ...(channel === 'chromium' ? {} : { channel }),
    viewport: { width: 1400, height: 900 },
    trace: 'retain-on-failure',
  },
  webServer: {
    command: 'npx vite build && npx vite preview --port 4173 --strictPort',
    url: 'http://localhost:4173',
    reuseExistingServer: !process.env.CI,
    timeout: 180_000,
    env: {
      VITE_API_BASE_URL: 'http://api.e2e.test/api/v1',
      VITE_SUPABASE_URL: 'https://e2eproject.supabase.co',
      VITE_SUPABASE_PUBLISHABLE_KEY: 'playwright-placeholder-publishable-key',
    },
  },
})
