/** @jest-environment node */
import { setApiBase } from '@/lib/apiBase';
import { installMobileFetch } from '../mobileFetch';

const BASE = 'https://api.example';

type Win = Window & typeof globalThis;

function makeTarget() {
  const original = jest.fn<Promise<string>, unknown[]>(() => Promise.resolve('response'));
  const target = { fetch: original, location: new URL('https://app.example/m') } as unknown as Win;
  installMobileFetch(target);
  return { original, target };
}

describe('mobileFetch', () => {
  beforeEach(() => setApiBase(BASE));
  afterEach(() => setApiBase(null));

  it.each([`${BASE}/health`, BASE, `${BASE}/api/watchlist?x=1`])('sends cookies to %s', async (url) => {
    const { original, target } = makeTarget();
    await target.fetch(url);
    expect(original).toHaveBeenCalledWith(url, { credentials: 'include' });
  });

  it('keeps the rest of init and overrides an explicit credentials mode', async () => {
    const { original, target } = makeTarget();
    const init: RequestInit = { method: 'POST', body: '{}', credentials: 'omit' };
    await target.fetch(`${BASE}/api/mobile-auth/logout`, init);
    expect(original).toHaveBeenCalledWith(`${BASE}/api/mobile-auth/logout`, {
      method: 'POST', body: '{}', credentials: 'include',
    });
    expect(init.credentials).toBe('omit');
  });

  it('handles URL and Request inputs', async () => {
    const { original, target } = makeTarget();
    const url = new URL(`${BASE}/health`);
    const request = new Request(`${BASE}/health`);
    await target.fetch(url);
    await target.fetch(request);
    expect(original.mock.calls[0]).toEqual([url, { credentials: 'include' }]);
    expect(original.mock.calls[1][0]).toBe(request);
    expect(original.mock.calls[1][1]).toEqual({ credentials: 'include' });
  });

  it.each([
    'https://api.example.evil.test/health',
    'https://api.example@evil.test/health',
    'http://api.example/health',
    'https://api.example:8443/health',
    'https://app.example/m',
    '/_next/static/chunks/a.js',
  ])('passes %s through with the same arguments', async (url) => {
    const { original, target } = makeTarget();
    await target.fetch(url);
    const init = { method: 'GET' };
    await target.fetch(url, init);
    expect(original.mock.calls[0]).toHaveLength(1);
    expect(original.mock.calls[0][0]).toBe(url);
    expect(original.mock.calls[1][1]).toBe(init);
    expect(init).toEqual({ method: 'GET' });
  });

  it('passes foreign URL and Request objects through untouched', async () => {
    const { original, target } = makeTarget();
    const url = new URL('https://other.example/x');
    const request = new Request('https://api.example.evil.test/x');
    await target.fetch(url);
    await target.fetch(request);
    expect(original.mock.calls[0]).toHaveLength(1);
    expect(original.mock.calls[0][0]).toBe(url);
    expect(original.mock.calls[1]).toHaveLength(1);
    expect(original.mock.calls[1][0]).toBe(request);
  });

  it('matches a base with a path only on a path boundary', async () => {
    setApiBase('https://host.example/api');
    const { original, target } = makeTarget();
    await target.fetch('https://host.example/api/health');
    await target.fetch('https://host.example/apix');
    await target.fetch('https://host.example/health');
    expect(original.mock.calls[0]).toHaveLength(2);
    expect(original.mock.calls[1]).toHaveLength(1);
    expect(original.mock.calls[2]).toHaveLength(1);
  });

  it('reads the runtime address at call time', async () => {
    const { original, target } = makeTarget();
    setApiBase('https://second.example');
    await target.fetch(`${BASE}/health`);
    await target.fetch('https://second.example/health');
    expect(original.mock.calls[0]).toHaveLength(1);
    expect(original.mock.calls[1]).toHaveLength(2);
  });

  it('does not wrap twice', async () => {
    const { original, target } = makeTarget();
    const wrapped = target.fetch;
    installMobileFetch(target);
    expect(target.fetch).toBe(wrapped);
    await target.fetch(`${BASE}/health`);
    expect(original).toHaveBeenCalledTimes(1);
  });

  it('calls the original with the window as this', async () => {
    const receivers: unknown[] = [];
    const target = {
      location: new URL('https://app.example/m'),
      fetch(this: unknown) { receivers.push(this); return Promise.resolve(); },
    } as unknown as Win;
    installMobileFetch(target);
    await target.fetch(`${BASE}/health`);
    await target.fetch('https://other.example/');
    expect(receivers[0]).toBe(target);
    expect(receivers[1]).toBe(target);
  });
});
