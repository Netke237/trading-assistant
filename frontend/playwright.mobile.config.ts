/*
 * The phone app's shell check (MOBILE-P1b B7, #765). Apart from the default
 * config because the service worker registers only in a production build:
 * this one builds, and the spec runs `next start` itself so that it can stop it.
 *
 *   npx playwright test --config=playwright.mobile.config.ts
 *
 * No backend is needed. Port 3417 (MOBILE_E2E_PORT), never the live app's 3001.
 * It writes frontend/.next, so do not run it beside a `next dev` of this folder.
 */
import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: './e2e/mobile',
  outputDir: './test-results/mobile',
  globalSetup: './e2e/mobile/global-setup.ts',
  workers: 1,
  forbidOnly: !!process.env.CI,
  reporter: [['list']],
  timeout: 120_000,
  expect: { timeout: 20_000 },
  projects: [{ name: 'chromium', use: { ...devices['Pixel 7'] } }],
});
