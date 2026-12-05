/**
 * Sends the session cookie with requests to the runtime API address
 * (MOBILE-P1b B2, #760). The phone app and the API are different origins, and
 * a cross-origin fetch carries no cookie unless it asks for `include`.
 * Every other request is passed through with its own arguments.
 */
import { getApiBase } from '@/lib/apiBase';

type Win = Window & typeof globalThis;
type MarkedFetch = typeof fetch & { bamendjouMobile?: true };

/** Same origin, and at or below the base path: never a string prefix. */
function goesToApi(input: RequestInfo | URL, pageUrl: string): boolean {
  try {
    const base = new URL(getApiBase(), pageUrl);
    const raw = typeof input === 'string' ? input : 'href' in input ? input.href : input.url;
    const url = new URL(raw, pageUrl);
    const root = base.pathname.replace(/\/+$/, '');
    return url.origin === base.origin && (url.pathname === root || url.pathname.startsWith(`${root}/`));
  } catch {
    return false;
  }
}

/** Safe to call more than once: an already wrapped `fetch` is left alone. */
export function installMobileFetch(target: Win = window): void {
  const original = target.fetch as MarkedFetch;
  if (original.bamendjouMobile) return;
  const wrapped: MarkedFetch = (...args: Parameters<typeof fetch>) => {
    const [input, init] = args;
    if (!goesToApi(input, target.location.href)) return original.apply(target, args);
    return original.call(target, input, { ...init, credentials: 'include' });
  };
  wrapped.bamendjouMobile = true;
  target.fetch = wrapped;
}
