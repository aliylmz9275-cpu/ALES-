import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  testTimeout: 60000,
  // Backend (8000) and vite dev server (5173) are started separately.
  use: {
    baseURL: 'http://localhost:5173',
    headless: true,
    viewport: { width: 390, height: 844 },
    launchOptions: { args: ['--no-sandbox'] },
    actionTimeout: 10000,
    navigationTimeout: 20000,
    ignoreHTTPSErrors: true,
  },
})
