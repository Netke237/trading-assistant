/** @jest-environment node */
import { readFileSync } from 'fs';
import { join } from 'path';

const ORIGIN = 'https://app.example';
const SOURCE = () => readFileSync(join(__dirname, '../../../public/m-sw.js'), 'utf8');

const DOCUMENT = [
  '<html><head>',
  '<link rel="preload" href="/_next/static/media/font-abc.woff2" as="font"/>',
  '<link rel="stylesheet" href="/_next/static/css/1a2b.css"/>',
  '</head><body>',
  '<script src="/_next/static/chunks/app/(mobile)/m/page-9f.js" async=""></script>',
  '<script>self.__next_f.push([1,"{\\"apiBase\\":\\"https://api.example\\"}:HL[\\"/_next/static/css/1a2b.css\\"]"])</script>',
  '<a href="https://cdn.example/_next/static/foreign.js">x</a>',
  '</body></html>',
].join('');

const ASSETS = [
  `${ORIGIN}/_next/static/chunks/app/(mobile)/m/page-9f.js`,
  `${ORIGIN}/_next/static/css/1a2b.css`,
  `${ORIGIN}/_next/static/media/font-abc.woff2`,
];

type Req = { url: string; method: string; mode?: string };

function load() {
  const listeners: Record<string, (event: unknown) => void> = {};
  const store = new Map<string, Map<string, Response>>();
  const href = (r: string | Req) => new URL(typeof r === 'string' ? r : r.url, ORIGIN).href;
  const served = new Map<string, () => Response | Promise<Response>>();
  served.set(`${ORIGIN}/m`, () => new Response(DOCUMENT));
  for (const asset of ASSETS) served.set(asset, () => new Response('asset'));
  const network = { offline: false };
  const fetch = jest.fn(async (input: string | Req) => {
    if (network.offline) throw new TypeError('Failed to fetch');
    return served.get(href(input))?.() ?? new Response('missing', { status: 404 });
  });
  const caches = {
    async open(name: string) {
      if (!store.has(name)) store.set(name, new Map());
      const entries = store.get(name)!;
      return {
        async match(r: string | Req) { return entries.get(href(r))?.clone(); },
        async put(r: string | Req, response: Response) { entries.set(href(r), response); },
        async add(r: string) {
          const response = await fetch(r);
          if (!response.ok) throw new TypeError('bad status');
          entries.set(href(r), response);
        },
      };
    },
    async keys() { return [...store.keys()]; },
    async delete(name: string) { return store.delete(name); },
  };
  const self = {
    location: new URL(`${ORIGIN}/m-sw.js`),
    addEventListener: (type: string, fn: (event: unknown) => void) => { listeners[type] = fn; },
    skipWaiting: jest.fn(() => Promise.resolve()),
    clients: {
      claim: jest.fn(() => Promise.resolve()),
      matchAll: jest.fn(async () => [] as unknown[]),
      openWindow: jest.fn(async (_url: string) => null),
    },
    registration: { showNotification: jest.fn(async (_title: string, _options?: unknown) => {}) },
  };
  new Function('self', 'caches', 'fetch', SOURCE())(self, caches, fetch);

  async function lifecycle(type: 'install' | 'activate') {
    const waits: Promise<unknown>[] = [];
    listeners[type]({ waitUntil: (p: Promise<unknown>) => waits.push(p) });
    await Promise.all(waits);
  }

  /** Returns the response the worker answered with, or undefined if it did not intercept. */
  async function request(url: string, init: Partial<Req> = {}) {
    let answer: Promise<Response> | undefined;
    const waits: Promise<unknown>[] = [];
    listeners.fetch({
      request: { url: new URL(url, ORIGIN).href, method: 'GET', mode: 'cors', ...init },
      respondWith: (p: Promise<Response>) => { answer = p; },
      waitUntil: (p: Promise<unknown>) => waits.push(p),
    });
    if (!answer) return undefined;
    const response = await answer;
    await Promise.all(waits);
    return response;
  }

  /** Like `request`, but hands back the answer before the worker's extra work ends. */
  function start(url: string) {
    let answer!: Promise<Response>;
    const waits: Promise<unknown>[] = [];
    listeners.fetch({
      request: { url: new URL(url, ORIGIN).href, method: 'GET', mode: 'navigate' },
      respondWith: (p: Promise<Response>) => { answer = p; },
      waitUntil: (p: Promise<unknown>) => waits.push(p),
    });
    return { answer, done: () => Promise.all(waits) };
  }

  /** Fires `push` with a payload (a string, or `null` for none) and waits for what it asked to wait for. */
  async function push(payload: string | null) {
    const waits: Promise<unknown>[] = [];
    listeners.push({
      data: payload === null ? null : { json: () => JSON.parse(payload), text: () => payload },
      waitUntil: (p: Promise<unknown>) => waits.push(p),
    });
    await Promise.all(waits);
  }

  async function click(data: unknown) {
    const waits: Promise<unknown>[] = [];
    const notification = { close: jest.fn(), data };
    listeners.notificationclick({ notification, waitUntil: (p: Promise<unknown>) => waits.push(p) });
    await Promise.all(waits);
    return notification;
  }

  const shell = () => [...store.entries()].find(([name]) => name.startsWith('bamendjou:m-shell:'))?.[1];
  return { store, served, network, fetch, self, lifecycle, request, start, shell, push, click };
}

const navigate = { mode: 'navigate' };

describe('m-sw.js', () => {
  it('precaches the /m document and the hashed files it names', async () => {
    const sw = load();
    await sw.lifecycle('install');
    expect([...sw.shell()!.keys()].sort()).toEqual([...ASSETS, `${ORIGIN}/m`].sort());
    expect(sw.self.skipWaiting).toHaveBeenCalled();
  });

  it.each([
    ['the document', `${ORIGIN}/m`],
    ['a file', ASSETS[1]],
  ])('fails the install when %s cannot be fetched, leaving no cached document', async (_n, url) => {
    const sw = load();
    sw.served.set(url, () => new Response('down', { status: 502 }));
    await expect(sw.lifecycle('install')).rejects.toBeTruthy();
    expect(sw.shell()?.has(`${ORIGIN}/m`) ?? false).toBe(false);
  });

  it('deletes only its own old caches on activate', async () => {
    const sw = load();
    await sw.lifecycle('install');
    const current = [...sw.store.keys()][0];
    sw.store.set('bamendjou:m-shell:v0', new Map());
    sw.store.set('someone-else', new Map());
    await sw.lifecycle('activate');
    expect([...sw.store.keys()].sort()).toEqual([current, 'someone-else'].sort());
    expect(sw.self.clients.claim).toHaveBeenCalled();
  });

  it.each([
    ['https://api.example/api/portfolio', {}],
    ['https://api.example/m', navigate],
    ['https://api.example/_next/static/chunks/a.js', {}],
    ['http://app.example/m', navigate],
    ['https://app.example:8443/_next/static/chunks/a.js', {}],
  ])('never intercepts the foreign origin %s', async (url, init) => {
    const sw = load();
    await sw.lifecycle('install');
    sw.fetch.mockClear();
    expect(await sw.request(url, init)).toBeUndefined();
    expect(sw.fetch).not.toHaveBeenCalled();
  });

  it.each(['POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'])('never intercepts %s', async (method) => {
    const sw = load();
    expect(await sw.request('/m', { method, mode: 'navigate' })).toBeUndefined();
    expect(await sw.request('/_next/static/chunks/a.js', { method })).toBeUndefined();
  });

  it.each([
    ['/dashboard', navigate], ['/mx', navigate], ['/m/unknown', navigate],
    ['/m', {}], ['/m/manifest.webmanifest', {}], ['/api/anything', {}],
  ])('leaves %s to the browser', async (url, init) => {
    const sw = load();
    expect(await sw.request(url, init)).toBeUndefined();
  });

  it('serves a hashed file from the cache without the network', async () => {
    const sw = load();
    await sw.lifecycle('install');
    sw.fetch.mockClear();
    expect(await (await sw.request(ASSETS[1]))!.text()).toBe('asset');
    expect(sw.fetch).not.toHaveBeenCalled();
  });

  it('caches a hashed file on first use, but not a failed one', async () => {
    const sw = load();
    const lazy = `${ORIGIN}/_next/static/chunks/lazy-1.js`;
    expect((await sw.request(lazy))!.status).toBe(404);
    sw.served.set(lazy, () => new Response('lazy'));
    expect(await (await sw.request(lazy))!.text()).toBe('lazy');
    sw.network.offline = true;
    expect(await (await sw.request(lazy))!.text()).toBe('lazy');
  });

  it('prefers the network for the document and keeps the newest one, with its files', async () => {
    const sw = load();
    await sw.lifecycle('install');
    const next = DOCUMENT.replace('page-9f.js', 'page-a0.js').replace('api.example', 'api2.example');
    const nextAsset = ASSETS[0].replace('page-9f', 'page-a0');
    sw.served.set(`${ORIGIN}/m`, () => new Response(next));
    sw.served.set(nextAsset, () => new Response('asset'));
    expect(await (await sw.request('/m', navigate))!.text()).toBe(next);
    sw.network.offline = true;
    expect(await (await sw.request('/m', navigate))!.text()).toBe(next);
    expect(sw.shell()!.has(nextAsset)).toBe(true);
  });

  it("keeps the previous document when a newer one's files cannot all be fetched", async () => {
    const sw = load();
    await sw.lifecycle('install');
    const next = DOCUMENT.replace('page-9f.js', 'page-gone.js');
    sw.served.set(`${ORIGIN}/m`, () => new Response(next));
    expect(await (await sw.request('/m', navigate))!.text()).toBe(next);
    sw.network.offline = true;
    expect(await (await sw.request('/m', navigate))!.text()).toBe(DOCUMENT);
  });

  it('loads the cached document offline, API address included', async () => {
    const sw = load();
    await sw.lifecycle('install');
    sw.network.offline = true;
    const html = await (await sw.request('/m', navigate))!.text();
    expect(html).toBe(DOCUMENT);
    expect(html).toContain('https://api.example');
  });

  it('falls back to the cached document on a server error and never stores the error', async () => {
    const sw = load();
    await sw.lifecycle('install');
    sw.served.set(`${ORIGIN}/m`, () => new Response('bad gateway', { status: 502 }));
    expect(await (await sw.request('/m', navigate))!.text()).toBe(DOCUMENT);
    sw.network.offline = true;
    expect(await (await sw.request('/m', navigate))!.text()).toBe(DOCUMENT);
  });

  it('passes a non-server-error answer on without caching it', async () => {
    const sw = load();
    await sw.lifecycle('install');
    sw.served.set(`${ORIGIN}/m`, () => new Response('forbidden', { status: 403 }));
    expect((await sw.request('/m', navigate))!.status).toBe(403);
    sw.network.offline = true;
    expect(await (await sw.request('/m', navigate))!.text()).toBe(DOCUMENT);
  });

  it('fails like the network when offline with nothing cached', async () => {
    const sw = load();
    sw.network.offline = true;
    await expect(sw.request('/m', navigate)).rejects.toThrow('Failed to fetch');
  });

  describe('when the network does not answer (a dead VPN)', () => {
    afterEach(() => jest.useRealTimers());

    async function hanging() {
      const sw = load();
      await sw.lifecycle('install');
      let arrive!: (response: Response) => void;
      const late = new Promise<Response>((resolve) => { arrive = resolve; });
      sw.served.set(`${ORIGIN}/m`, () => late);
      return { sw, arrive };
    }

    /** What the promise has resolved to by now, if anything. */
    function peek(answer: Promise<Response>) {
      const seen: { response?: Response } = {};
      void answer.then((response) => { seen.response = response; });
      return seen;
    }

    it('serves the cached document after 5 s', async () => {
      const { sw } = await hanging();
      jest.useFakeTimers();
      const seen = peek(sw.start('/m').answer);
      await jest.advanceTimersByTimeAsync(4_999);
      expect(seen.response).toBeUndefined();
      await jest.advanceTimersByTimeAsync(1);
      expect(await seen.response?.text()).toBe(DOCUMENT);
    });

    it('still stores a late successful answer', async () => {
      const { sw, arrive } = await hanging();
      jest.useFakeTimers();
      const { answer, done } = sw.start('/m');
      await jest.advanceTimersByTimeAsync(5_000);
      await answer;
      const next = DOCUMENT.replace('api.example', 'api2.example');
      arrive(new Response(next));
      await done();
      sw.network.offline = true;
      sw.served.delete(`${ORIGIN}/m`);
      expect(await (await sw.request('/m', navigate))!.text()).toBe(next);
    });

    it('does not store a late error', async () => {
      const { sw, arrive } = await hanging();
      jest.useFakeTimers();
      const { answer, done } = sw.start('/m');
      await jest.advanceTimersByTimeAsync(5_000);
      await answer;
      arrive(new Response('bad gateway', { status: 502 }));
      await done();
      sw.network.offline = true;
      expect(await (await sw.request('/m', navigate))!.text()).toBe(DOCUMENT);
    });

    it('keeps waiting when nothing is cached', async () => {
      const sw = load();
      let arrive!: (response: Response) => void;
      sw.served.set(`${ORIGIN}/m`, () => new Promise<Response>((resolve) => { arrive = resolve; }));
      for (const asset of ASSETS) sw.served.set(asset, () => new Response('asset'));
      jest.useFakeTimers();
      const { answer, done } = sw.start('/m');
      const seen = peek(answer);
      await jest.advanceTimersByTimeAsync(60_000);
      expect(seen.response).toBeUndefined();
      arrive(new Response(DOCUMENT));
      expect(await (await answer).text()).toBe(DOCUMENT);
      await done();
    });
  });
});

const ID = 'a'.repeat(32);

describe('m-sw.js cache name', () => {
  it('is bumped to v2 so the old shell cache is dropped on activate', async () => {
    const sw = load();
    sw.store.set('bamendjou:m-shell:v1', new Map());
    await sw.lifecycle('install');
    await sw.lifecycle('activate');
    expect([...sw.store.keys()]).toEqual(['bamendjou:m-shell:v2']);
  });
});

describe('m-sw.js push', () => {
  it('shows the title and body exactly as received', async () => {
    const sw = load();
    await sw.push(JSON.stringify({ title: 'Swing done', body: '3 PASS <b>x</b>', url: `#/scan/${ID}` }));
    expect(sw.self.registration.showNotification).toHaveBeenCalledTimes(1);
    expect(sw.self.registration.showNotification).toHaveBeenCalledWith('Swing done', {
      body: '3 PASS <b>x</b>', data: { url: `#/scan/${ID}` },
    });
  });

  it.each([
    ['a url that is not a scan hash', 'https://evil.example/m'],
    ['an upper-case id', `#/scan/${'A'.repeat(32)}`],
    ['a short id', `#/scan/${'a'.repeat(31)}`],
    ['a path after the id', `#/scan/${ID}/x`],
    ['a javascript url', 'javascript:alert(1)'],
    ['a number', 7],
  ])('keeps no url for %s', async (_n, url) => {
    const sw = load();
    await sw.push(JSON.stringify({ title: 'T', body: 'B', url }));
    expect(sw.self.registration.showNotification).toHaveBeenCalledWith('T', { body: 'B', data: { url: null } });
  });

  it('shows a fixed title for a payload that is empty, not JSON or has no text fields', async () => {
    for (const payload of [null, 'not json', JSON.stringify({ title: 3, body: {} }), JSON.stringify([1])]) {
      const sw = load();
      await sw.push(payload);
      expect(sw.self.registration.showNotification).toHaveBeenCalledWith('Scan finished', { body: '', data: { url: null } });
    }
  });
});

describe('m-sw.js notificationclick', () => {
  it('closes the notification and opens /m#/scan/<id> when no window is open', async () => {
    const sw = load();
    const notification = await sw.click({ url: `#/scan/${ID}` });
    expect(notification.close).toHaveBeenCalled();
    expect(sw.self.clients.openWindow).toHaveBeenCalledWith(`/m#/scan/${ID}`);
  });

  it('opens plain /m when the stored url is not a scan hash', async () => {
    for (const data of [null, {}, { url: 'https://evil.example' }, { url: `#/scan/${ID}x` }, { url: '#/more' }]) {
      const sw = load();
      await sw.click(data);
      expect(sw.self.clients.openWindow).toHaveBeenCalledWith('/m');
    }
  });

  it('focuses and points an open phone-app window at the scan instead of opening another', async () => {
    const sw = load();
    const app: { url: string; focus: jest.Mock; navigate: jest.Mock } = { url: `${ORIGIN}/m#/home`, focus: jest.fn(async () => app), navigate: jest.fn(async () => app) };
    const other = { url: `${ORIGIN}/elsewhere`, focus: jest.fn(), navigate: jest.fn() };
    sw.self.clients.matchAll.mockResolvedValue([other, app]);
    await sw.click({ url: `#/scan/${ID}` });
    expect(sw.self.clients.matchAll).toHaveBeenCalledWith({ type: 'window', includeUncontrolled: true });
    expect(app.navigate).toHaveBeenCalledWith(`/m#/scan/${ID}`);
    expect(app.focus).toHaveBeenCalled();
    expect(other.focus).not.toHaveBeenCalled();
    expect(sw.self.clients.openWindow).not.toHaveBeenCalled();
  });
});

/** A scheduled run's id: canonical lowercase uuid text (MOBILE-SCHEDULED-RESULTS). */
const RUN = '0f1e2d3c-4b5a-4697-8a8b-9c0d1e2f3a4b';
const RUN_HASH = `#/scan/scheduled/${RUN}`;
const BAD_RUN_HASHES = [
  ['an upper-case run id', `#/scan/scheduled/${RUN.toUpperCase()}`],
  ['a short run id', `#/scan/scheduled/${RUN.slice(1)}`],
  ['a long run id', `#/scan/scheduled/${RUN}0`],
  ['a run id without dashes', `#/scan/scheduled/${RUN.replace(/-/g, '')}`],
  ['a job id under scheduled', `#/scan/scheduled/${ID}`],
  ['a path after the run id', `#/scan/scheduled/${RUN}/x`],
  ['a query after the run id', `${RUN_HASH}?x=1`],
  ['a run id without the scheduled segment', `#/scan/${RUN}`],
  ['a run hash on another host', `https://evil.example/m${RUN_HASH}`],
  ['an empty scheduled hash', '#/scan/scheduled/'],
] as const;

describe('m-sw.js scheduled runs', () => {
  it('keeps the link of a scheduled run in a push', async () => {
    const sw = load();
    await sw.push(JSON.stringify({ title: 'Scheduled scan done', body: 'B', url: RUN_HASH }));
    expect(sw.self.registration.showNotification).toHaveBeenCalledWith('Scheduled scan done', {
      body: 'B', data: { url: RUN_HASH },
    });
  });

  it.each(BAD_RUN_HASHES)('keeps no url in a push for %s', async (_n, url) => {
    const sw = load();
    await sw.push(JSON.stringify({ title: 'T', body: 'B', url }));
    expect(sw.self.registration.showNotification).toHaveBeenCalledWith('T', { body: 'B', data: { url: null } });
  });

  it('opens /m at the scheduled run on a click, or points an open window at it', async () => {
    const sw = load();
    await sw.click({ url: RUN_HASH });
    expect(sw.self.clients.openWindow).toHaveBeenCalledWith(`/m${RUN_HASH}`);

    const again = load();
    const app: { url: string; focus: jest.Mock; navigate: jest.Mock } = { url: `${ORIGIN}/m#/home`, focus: jest.fn(async () => app), navigate: jest.fn(async () => app) };
    again.self.clients.matchAll.mockResolvedValue([app]);
    await again.click({ url: RUN_HASH });
    expect(app.navigate).toHaveBeenCalledWith(`/m${RUN_HASH}`);
    expect(app.focus).toHaveBeenCalled();
    expect(again.self.clients.openWindow).not.toHaveBeenCalled();
  });

  it.each(BAD_RUN_HASHES)('opens plain /m on a click for %s', async (_n, url) => {
    const sw = load();
    await sw.click({ url });
    expect(sw.self.clients.openWindow).toHaveBeenCalledWith('/m');
  });
});
