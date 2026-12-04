/*
 * The phone app's shell (MOBILE-P1b B7, #765): /m serves a valid manifest,
 * registers its service worker, is controlled by it, and opens with the server
 * stopped and the network off. No backend runs: the API address cannot be
 * resolved, so the app shows its lock screen, which only its scripts can draw.
 */
import { spawn, type ChildProcess } from 'node:child_process';
import path from 'node:path';
import { expect, test, type Page } from '@playwright/test';

const PORT = Number(process.env.MOBILE_E2E_PORT ?? 3417);
const ORIGIN = `http://localhost:${PORT}`;
const API = 'http://api.mobile.invalid';

let server: ChildProcess | null = null;

const answers = () => fetch(`${ORIGIN}/m`).then((response) => response.ok, () => false);

async function startServer() {
  if ([3000, 3001, 8000].includes(PORT)) throw new Error(`port ${PORT} belongs to the live app`);
  // Otherwise the check could pass against somebody else's server.
  if (await answers()) throw new Error(`something already answers on port ${PORT}`);
  // node itself, no shell: killing this process stops the server.
  server = spawn(process.execPath, [require.resolve('next/dist/bin/next'), 'start', '-p', String(PORT)], {
    cwd: path.resolve(__dirname, '../..'),
    env: { ...process.env, NODE_ENV: 'production', MOBILE_API_BASE_URL: API },
    stdio: 'ignore',
  });
  await expect.poll(answers, { timeout: 60_000 }).toBe(true);
}

async function stopServer() {
  const running = server;
  server = null;
  if (!running || running.exitCode !== null) return;
  const exited = new Promise((resolve) => running.once('exit', resolve));
  running.kill();
  await exited;
}

/** No server, no network, and nothing left in the HTTP cache. */
async function goDark(page: Page) {
  await stopServer();
  await expect.poll(answers).toBe(false);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('Network.clearBrowserCache');
  await page.context().setOffline(true);
}

async function expectShell(page: Page) {
  await expect(page.getByRole('heading', { name: 'Locked' })).toBeVisible();
  await expect(page.getByText('Cannot reach the server.')).toBeVisible();
}

test.use({ baseURL: ORIGIN });
test.beforeEach(startServer);
test.afterEach(stopServer);

test('/m has its manifest and service worker, and opens offline', async ({ page, context }) => {
  const methods = new Set<string>();
  context.on('request', (request) => methods.add(request.method()));
  await page.goto('/m');
  await expectShell(page);

  await test.step('manifest', async () => {
    const href = await page.locator('link[rel="manifest"]').getAttribute('href');
    expect(href).toBe('/m/manifest.webmanifest');
    const response = await page.request.get(href!);
    expect(response.ok()).toBe(true);
    const manifest = await response.json();
    expect(manifest).toMatchObject({ name: 'Bamendjou', start_url: '/m', scope: '/m', display: 'standalone' });
    const icons: Array<{ src: string; sizes: string }> = manifest.icons;
    expect(icons.map((icon) => icon.sizes)).toEqual(expect.arrayContaining(['192x192', '512x512']));
    for (const icon of icons) {
      const image = await page.request.get(icon.src);
      expect(image.headers()['content-type']).toBe('image/png');
      // The PNG header holds the width: it is the size the manifest claims.
      expect(`${(await image.body()).readUInt32BE(16)}`).toBe(icon.sizes.split('x')[0]);
    }
    // And as Chrome reads it.
    const cdp = await context.newCDPSession(page);
    const parsed = await cdp.send('Page.getAppManifest');
    expect(parsed.url).toBe(`${ORIGIN}/m/manifest.webmanifest`);
    expect(parsed.errors).toEqual([]);
  });

  await test.step('service worker registered and in control', async () => {
    await page.waitForFunction(() => navigator.serviceWorker.controller !== null);
    expect(await page.evaluate(async () => {
      const registration = await navigator.serviceWorker.getRegistration('/m');
      return {
        scope: registration?.scope,
        active: registration?.active?.scriptURL,
        controller: navigator.serviceWorker.controller?.scriptURL,
      };
    })).toEqual({ scope: `${ORIGIN}/m`, active: `${ORIGIN}/m-sw.js`, controller: `${ORIGIN}/m-sw.js` });
  });

  // Scripts and stylesheets only: the worker keeps what the document names, and
  // a font named by a stylesheet alone is not in it (offline: a system font).
  await test.step('every script and stylesheet the page loaded is kept', async () => {
    const { loaded, kept } = await page.evaluate(async () => {
      const keys = await Promise.all((await caches.keys()).map(async (name) => (await caches.open(name)).keys()));
      return {
        loaded: performance.getEntriesByType('resource')
          .map((entry) => new URL(entry.name).pathname)
          .filter((pathname) => pathname.startsWith('/_next/static/')),
        kept: keys.flat().map((request) => new URL(request.url).pathname),
      };
    });
    const needed = loaded.filter((file) => file.endsWith('.js') || file.endsWith('.css'));
    expect(needed.some((file) => file.endsWith('.js'))).toBe(true);
    expect(needed.some((file) => file.endsWith('.css'))).toBe(true);
    expect(kept).toContain('/m');
    expect(needed.filter((file) => !kept.includes(file))).toEqual([]);
  });

  await test.step('only the phone writes to this browser', async () => {
    const stored = await page.evaluate(async () => ({
      keys: [...Object.keys(localStorage), ...Object.keys(sessionStorage)],
      databases: (await indexedDB.databases()).map((database) => database.name),
    }));
    expect(stored.keys.filter((key) => !key.startsWith('bamendjou:mobile-'))).toEqual([]);
    expect(stored.databases.filter((name) => name !== 'bamendjou:mobile')).toEqual([]);
  });

  await test.step('offline', async () => {
    await goDark(page);
    await page.reload();
    await expectShell(page);
    // And opened anew, as from the home screen.
    const again = await context.newPage();
    await again.goto('/m#/portfolio');
    await expectShell(again);
  });

  expect([...methods]).toEqual(['GET']);
});

// The control for the test above: without the worker the same steps must fail.
test.describe('without the service worker', () => {
  test.use({ serviceWorkers: 'block' });

  test('/m does not open offline', async ({ page }) => {
    await page.goto('/m');
    await expectShell(page);
    await goDark(page);
    await expect(page.reload()).rejects.toThrow(/net::ERR_/);
  });
});
