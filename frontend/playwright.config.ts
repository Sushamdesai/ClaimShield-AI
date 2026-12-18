import { defineConfig } from '@playwright/test'
export default defineConfig({
  testDir: './e2e',
  timeout: 240_000,
  workers: 1,
  expect: { timeout: 30_000 },
  use: {
    actionTimeout: 20_000,
    navigationTimeout: 35_000,
    baseURL: process.env.PLAYWRIGHT_BASE_URL || 'http://localhost:8180',
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined,
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
})
