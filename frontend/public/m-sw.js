/*
 * Service worker of the phone app (MOBILE-P1b B2, #760), scope /m.
 *
 * It keeps the app shell available offline: the /m document and the hashed
 * /_next/static files. It never answers for another origin (so no API call is
 * ever cached or altered) and never for anything but a GET.
 *
 * Bump the version in CACHE_NAME when the caching rules change.
 */
const CACHE_PREFIX = 'bamendjou:m-shell:';
const CACHE_NAME = `${CACHE_PREFIX}v2`;
const DOCUMENT_URL = '/m';
/* How long a cached document waits for the network: with the VPN down a request
 * can hang for minutes, and the app (offline unlock included) with it. */
const DOCUMENT_TIMEOUT_MS = 5000;
const MATCH = { ignoreVary: true };

/* The hashed files a document names. A quote must come right before the path,
 * so the same path on another host is not picked up. */
function staticFiles(html) {
  return [...new Set(html.match(/(?<=["'])\/_next\/static\/[^"'\\\s<>]+/g) || [])];
}

/* The document is stored only after every file it names is cached, so the
 * cached document can always be loaded. */
async function storeShell(response) {
  const html = await response.clone().text();
  const cache = await caches.open(CACHE_NAME);
  await Promise.all(staticFiles(html).map(async (path) => {
    if (!(await cache.match(path, MATCH))) await cache.add(path);
  }));
  await cache.put(DOCUMENT_URL, response);
}

const isDocument = (response) => response.ok && !response.redirected;

async function precache() {
  const response = await fetch(DOCUMENT_URL, { cache: 'no-store' });
  if (!isDocument(response)) throw new Error(`${DOCUMENT_URL} answered ${response.status}`);
  await storeShell(response);
}

async function cacheFirst(event, request) {
  const cache = await caches.open(CACHE_NAME);
  const cached = await cache.match(request, MATCH);
  if (cached) return cached;
  const response = await fetch(request);
  if (response.ok) event.waitUntil(cache.put(request, response.clone()).catch(() => {}));
  return response;
}

async function networkFirstDocument(event, request) {
  const network = fetch(request);
  // Registered before any wait, so a good answer is stored even when it comes
  // after the cached document has been served.
  event.waitUntil(network
    .then((response) => (isDocument(response) ? storeShell(response.clone()) : undefined))
    .catch(() => {}));
  const cache = await caches.open(CACHE_NAME);
  const cached = await cache.match(DOCUMENT_URL, MATCH);
  if (!cached) return network;
  let timer;
  const timeout = new Promise((resolve) => { timer = setTimeout(resolve, DOCUMENT_TIMEOUT_MS); });
  try {
    const response = await Promise.race([network, timeout]);
    return !response || response.status >= 500 ? cached : response;
  } catch {
    return cached;
  } finally {
    clearTimeout(timer);
  }
}

self.addEventListener('install', (event) => {
  event.waitUntil(precache().then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names
      .filter((name) => name.startsWith(CACHE_PREFIX) && name !== CACHE_NAME)
      .map((name) => caches.delete(name)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/_next/static/')) {
    event.respondWith(cacheFirst(event, request));
  } else if (request.mode === 'navigate' && (url.pathname === '/m' || url.pathname === '/m/')) {
    event.respondWith(networkFirstDocument(event, request));
  }
});

/* The only links a notification may open: a phone job's result page
 * (#/scan/<32 hex>) or a scheduled run's (#/scan/scheduled/<lowercase uuid>,
 * MOBILE-SCHEDULED-RESULTS). Anything else (another host, another hash, extra
 * characters) opens the app's front page. */
const SCAN_HASH = /^#\/scan\/(?:[0-9a-f]{32}|scheduled\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/;
const FALLBACK_TITLE = 'Scan finished';

function readPayload(event) {
  try {
    const payload = event.data ? event.data.json() : null;
    return payload && typeof payload === 'object' && !Array.isArray(payload) ? payload : {};
  } catch {
    return {};
  }
}

self.addEventListener('push', (event) => {
  const payload = readPayload(event);
  const title = typeof payload.title === 'string' && payload.title ? payload.title : FALLBACK_TITLE;
  const body = typeof payload.body === 'string' ? payload.body : '';
  const url = typeof payload.url === 'string' && SCAN_HASH.test(payload.url) ? payload.url : null;
  event.waitUntil(self.registration.showNotification(title, { body, data: { url } }));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const data = event.notification.data;
  const hash = data && typeof data.url === 'string' && SCAN_HASH.test(data.url) ? data.url : '';
  const target = DOCUMENT_URL + hash;
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    const app = windows.find((client) => {
      try {
        const url = new URL(client.url);
        return url.origin === self.location.origin && (url.pathname === '/m' || url.pathname === '/m/');
      } catch {
        return false;
      }
    });
    if (!app) return self.clients.openWindow(target);
    if (hash) await app.navigate(target).catch(() => {});
    return app.focus();
  })());
});
