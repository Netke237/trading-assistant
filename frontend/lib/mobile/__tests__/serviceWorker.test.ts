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
    clients: { claim: jest.fn(() => Promise.resolve()) },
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

  const shell = () => [...store.entries()].find(([name]) => name.startsWith('bamendjou:m-shell:'))?.[1];
  return { store, served, network, fetch, self, lifecycle, request, start, shell };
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
