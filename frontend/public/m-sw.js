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
const CACHE_NAME = `${CACHE_PREFIX}v1`;
const DOCUMENT_URL = '/m';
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
  const cache = await caches.open(CACHE_NAME);
  let response;
  try {
    response = await fetch(request);
  } catch (error) {
    const cached = await cache.match(DOCUMENT_URL, MATCH);
    if (cached) return cached;
    throw error;
  }
  if (isDocument(response)) {
    event.waitUntil(storeShell(response.clone()).catch(() => {}));
  } else if (response.status >= 500) {
    return (await cache.match(DOCUMENT_URL, MATCH)) || response;
  }
  return response;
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
