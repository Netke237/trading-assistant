/**
 * Test doubles for the phone app's unlock (MOBILE-P1b B3, #761): the
 * /api/mobile-auth answers and the browser's navigator.credentials, both fed
 * from the ceremonies the real P1a service accepted
 * (lib/mobile/__tests__/fixtures/passkeyCeremonies.json).
 */
import fixture from '@/lib/mobile/__tests__/fixtures/passkeyCeremonies.json';

export { fixture };

export function bytes(base64url: string): ArrayBuffer {
  const buffer = Buffer.from(base64url, 'base64url');
  const out = new Uint8Array(buffer.length);
  out.set(buffer);
  return out.buffer;
}

/** What navigator.credentials.create() resolves to for the fixture. */
export function attestationCredential() {
  const { credential } = fixture.registration;
  return {
    id: credential.id,
    rawId: bytes(credential.rawId),
    type: credential.type,
    response: {
      clientDataJSON: bytes(credential.response.clientDataJSON),
      attestationObject: bytes(credential.response.attestationObject),
      getTransports: () => [...credential.response.transports],
    },
    getClientExtensionResults: () => ({}),
  };
}

/** What navigator.credentials.get() resolves to for the fixture. */
export function assertionCredential() {
  const { credential } = fixture.login;
  return {
    id: credential.id,
    rawId: bytes(credential.rawId),
    type: credential.type,
    response: {
      authenticatorData: bytes(credential.response.authenticatorData),
      clientDataJSON: bytes(credential.response.clientDataJSON),
      signature: bytes(credential.response.signature),
      userHandle: bytes(credential.response.userHandle),
    },
    getClientExtensionResults: () => ({}),
  };
}

export function installAuthenticator() {
  const create = jest.fn(async (_options?: unknown): Promise<unknown> => attestationCredential());
  const get = jest.fn(async (_options?: unknown): Promise<unknown> => assertionCredential());
  Object.defineProperty(navigator, 'credentials', { configurable: true, value: { create, get } });
  Object.defineProperty(window, 'PublicKeyCredential', { configurable: true, value: function PublicKeyCredential() {} });
  return { create, get };
}

/** `down` rejects like a dead network; `hang` never answers. */
export type Answer = number | 'down' | 'hang' | { status: number; body: unknown };

const DEFAULT_BODIES: Record<string, unknown> = {
  session: { ok: true, credentialCount: 1 },
  'register/begin': fixture.registration.options,
  'register/finish': { ok: true },
  'login/begin': fixture.login.options,
  'login/finish': { ok: true },
  logout: { ok: true },
};

/** A fake `fetch` over /api/mobile-auth. Change `answers` at any time. */
export function installAuthServer(initial: Record<string, Answer> = {}) {
  const answers: Record<string, Answer> = {
    session: 200, 'register/begin': 200, 'register/finish': 200,
    'login/begin': 200, 'login/finish': 200, logout: 200, ...initial,
  };
  const fetch = jest.fn(async (input: string, _init?: RequestInit) => {
    const path = String(input).split('/api/mobile-auth/')[1];
    const answer = answers[path];
    if (answer === undefined) throw new Error(`unexpected request: ${input}`);
    if (answer === 'down') throw new TypeError('Failed to fetch');
    if (answer === 'hang') return new Promise<never>(() => {});
    const status = typeof answer === 'number' ? answer : answer.status;
    const body = typeof answer === 'number'
      ? (status < 300 ? DEFAULT_BODIES[path] : { detail: 'refused' })
      : answer.body;
    return { status, ok: status >= 200 && status < 300, json: async () => body };
  });
  window.fetch = fetch as unknown as typeof window.fetch;
  /** The requests made, as "METHOD path". */
  const calls = () => fetch.mock.calls.map(
    ([input, init]) => `${init?.method ?? 'GET'} ${String(input).split('/api/mobile-auth/')[1]}`);
  const sentBody = (path: string) => {
    const call = fetch.mock.calls.find(([input]) => String(input).endsWith(`/${path}`));
    return call ? JSON.parse(String(call[1]?.body)) : undefined;
  };
  return { answers, fetch, calls, sentBody };
}
