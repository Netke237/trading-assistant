/**
 * Passkey ceremonies against /api/mobile-auth (MOBILE-P1b B3, #761).
 *
 * The server sends py_webauthn's options JSON and parses the credential JSON
 * built here: every binary field is base64url without padding. The browser
 * adds the Origin header the server checks.
 */
import { getApiBase } from '@/lib/apiBase';

/** The passkey last used on this phone, for the offline unlock. */
export const CREDENTIAL_ID_KEY = 'bamendjou:mobile-credential-id';
/** Its relying party: the phone app's host is `app.<domain>`, the passkey's is `<domain>`. */
export const RP_ID_KEY = 'bamendjou:mobile-rp-id';

const SESSION_TIMEOUT_MS = 8_000;
const REQUEST_TIMEOUT_MS = 15_000;

/** No answer at all: a network error or a timeout. */
export class ServerUnreachable extends Error {
  constructor() {
    super('The server cannot be reached.');
  }
}

/** The server answered, and not with success. */
export class ServerRefused extends Error {
  constructor(readonly status: number) {
    super(`The server answered ${status}.`);
  }
}

/** The server verified a signed assertion and said no: not a passkey it knows. */
export class PasskeyRejected extends ServerRefused {
  constructor() {
    super(400);
  }
}

export class PasskeyUnsupported extends Error {
  constructor() {
    super('This browser does not support passkeys.');
  }
}

// ── requests ────────────────────────────────────────────────────────────────

interface Reply {
  status: number;
  ok: boolean;
  /** null when the body is not JSON. */
  body: unknown;
}

/** One request, bounded in time even if `fetch` never settles. */
async function request(path: string, init: RequestInit, timeoutMs: number): Promise<Reply> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => {
      controller.abort();
      reject(new ServerUnreachable());
    }, timeoutMs);
  });
  const exchange = async (): Promise<Reply> => {
    const response = await fetch(`${getApiBase()}/api/mobile-auth/${path}`, {
      ...init, credentials: 'include', cache: 'no-store', signal: controller.signal,
    });
    const body: unknown = await response.json().catch(() => null);
    return { status: response.status, ok: response.ok, body };
  };
  try {
    return await Promise.race([exchange(), timeout]);
  } catch {
    throw new ServerUnreachable();
  } finally {
    clearTimeout(timer);
  }
}

function post(path: string, body: unknown): Promise<Reply> {
  return request(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }, REQUEST_TIMEOUT_MS);
}

async function postOrRefuse(path: string, body: unknown): Promise<unknown> {
  const reply = await post(path, body);
  if (!reply.ok) throw new ServerRefused(reply.status);
  return reply.body;
}

/** `valid` only for the session answer itself, not for any 200. */
export async function checkSession(): Promise<{ valid: boolean; status: number }> {
  const reply = await request('session', {}, SESSION_TIMEOUT_MS);
  const ok = (reply.body as { ok?: unknown } | null)?.ok === true;
  return { valid: reply.ok && ok, status: reply.status };
}

export async function logoutSession(): Promise<void> {
  await postOrRefuse('logout', {});
}

// ── serialisation ───────────────────────────────────────────────────────────

function toBase64Url(buffer: ArrayBuffer): string {
  const binary = Array.from(new Uint8Array(buffer), (byte) => String.fromCharCode(byte)).join('');
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function fromBase64Url(value: string): ArrayBuffer {
  const binary = atob(value.replace(/-/g, '+').replace(/_/g, '/'));
  return Uint8Array.from(binary, (char) => char.charCodeAt(0)).buffer;
}

export interface CredentialJson {
  id: string;
  rawId: string;
  type: string;
  response: Record<string, string | string[]>;
  clientExtensionResults: AuthenticationExtensionsClientOutputs;
}

/** What navigator.credentials returned, as the server parses it. */
export function credentialToJson(credential: PublicKeyCredential): CredentialJson {
  const source = credential.response as Partial<
    AuthenticatorAttestationResponse & AuthenticatorAssertionResponse
  >;
  const response: Record<string, string | string[]> = {};
  for (const field of ['clientDataJSON', 'attestationObject', 'authenticatorData', 'signature', 'userHandle'] as const) {
    const value = source[field];
    if (value) response[field] = toBase64Url(value);
  }
  if (source.getTransports) response.transports = source.getTransports();
  const id = toBase64Url(credential.rawId);
  return {
    id,
    rawId: id,
    type: credential.type,
    response,
    clientExtensionResults: credential.getClientExtensionResults(),
  };
}

type Descriptor = { type: 'public-key'; id: string; transports?: AuthenticatorTransport[] };

type CreationOptionsJson = Omit<PublicKeyCredentialCreationOptions, 'challenge' | 'user' | 'excludeCredentials'> & {
  challenge: string;
  user: { id: string; name: string; displayName: string };
  excludeCredentials?: Descriptor[];
};

type RequestOptionsJson = Omit<PublicKeyCredentialRequestOptions, 'challenge' | 'allowCredentials'> & {
  challenge: string;
  allowCredentials?: Descriptor[];
};

const descriptors = (list: Descriptor[] = []): PublicKeyCredentialDescriptor[] =>
  list.map((d) => ({ ...d, id: fromBase64Url(d.id) }));

function authenticator(): CredentialsContainer {
  if (!window.PublicKeyCredential || !navigator.credentials) throw new PasskeyUnsupported();
  return navigator.credentials;
}

async function prompt(result: Promise<Credential | null>): Promise<PublicKeyCredential> {
  const credential = await result;
  if (!credential) throw new DOMException('No passkey was returned.', 'NotAllowedError');
  return credential as PublicKeyCredential;
}

// ── the remembered passkey ──────────────────────────────────────────────────

function remembered(): { id: string; rpId: string } | null {
  try {
    const id = localStorage.getItem(CREDENTIAL_ID_KEY);
    const rpId = localStorage.getItem(RP_ID_KEY);
    return id && rpId ? { id, rpId } : null;
  } catch {
    return null;
  }
}

export function hasOfflinePasskey(): boolean {
  return remembered() !== null;
}

function remember(id: string, rpId: string | undefined): void {
  try {
    localStorage.setItem(CREDENTIAL_ID_KEY, id);
    localStorage.setItem(RP_ID_KEY, rpId ?? window.location.hostname);
  } catch {
    // Without storage there is no offline unlock; online unlock still works.
  }
}

function forget(id: string): void {
  if (remembered()?.id !== id) return;
  try {
    localStorage.removeItem(CREDENTIAL_ID_KEY);
    localStorage.removeItem(RP_ID_KEY);
  } catch {
    // Same as above.
  }
}

// ── ceremonies ──────────────────────────────────────────────────────────────

export async function registerPasskey(code: string, label: string): Promise<void> {
  const credentials = authenticator();
  const options = (await postOrRefuse('register/begin', { code })) as CreationOptionsJson;
  const credential = await prompt(credentials.create({
    publicKey: {
      ...options,
      challenge: fromBase64Url(options.challenge),
      user: { ...options.user, id: fromBase64Url(options.user.id) },
      excludeCredentials: descriptors(options.excludeCredentials),
      authenticatorSelection: {
        ...options.authenticatorSelection,
        residentKey: 'required',
        requireResidentKey: true,
        userVerification: 'required',
      },
    },
  }));
  const json = credentialToJson(credential);
  await postOrRefuse('register/finish', { code, label, credential: json });
  remember(json.id, options.rp.id);
}

/** Logs in: on success the server has set the session cookie. */
export async function loginWithPasskey(): Promise<void> {
  const credentials = authenticator();
  const options = (await postOrRefuse('login/begin', {})) as RequestOptionsJson;
  const credential = await prompt(credentials.get({
    publicKey: {
      ...options,
      challenge: fromBase64Url(options.challenge),
      allowCredentials: descriptors(options.allowCredentials),
      userVerification: 'required',
    },
  }));
  const json = credentialToJson(credential);
  const reply = await post('login/finish', { credential: json });
  if (reply.status === 400) {
    forget(json.id);
    throw new PasskeyRejected();
  }
  if (!reply.ok) throw new ServerRefused(reply.status);
  remember(json.id, options.rpId);
}

/**
 * The passkey check for ONE order (MOBILE-P3-PAPER-TRADE T7): signs the challenge the order
 * preview carries (`passkey`, py_webauthn's request options) and returns the credential JSON for
 * `confirmOrder`. It makes no request and keeps nothing: it is not the login, so it never
 * remembers or forgets a passkey and never reports a rejection as a failed login (which wipes
 * the phone's data). A cancelled prompt rejects with the browser's own error.
 */
export async function getStepUpAssertion(options: Record<string, unknown>): Promise<CredentialJson> {
  const credentials = authenticator();
  const wanted = options as unknown as RequestOptionsJson;
  const credential = await prompt(credentials.get({
    publicKey: {
      ...wanted,
      challenge: fromBase64Url(wanted.challenge),
      allowCredentials: descriptors(wanted.allowCredentials),
      userVerification: 'required',
    },
  }));
  return credentialToJson(credential);
}

/**
 * The offline unlock: the phone's own biometric prompt for the remembered
 * passkey. Nothing verifies the signature, so this gates the screen only.
 */
export async function verifyPasskeyOnPhone(): Promise<void> {
  const credentials = authenticator();
  const known = remembered();
  if (!known) throw new Error('No passkey has been used on this phone.');
  await prompt(credentials.get({
    publicKey: {
      challenge: crypto.getRandomValues(new Uint8Array(32)),
      rpId: known.rpId,
      allowCredentials: [{ type: 'public-key', id: fromBase64Url(known.id) }],
      userVerification: 'required',
      timeout: 60_000,
    },
  }));
}

// ── messages ────────────────────────────────────────────────────────────────

/** What to tell the user about a failure other than a rejected passkey. */
export function describeFailure(error: unknown): string {
  if (error instanceof ServerUnreachable) return 'Cannot reach the server - check the VPN';
  if (error instanceof PasskeyUnsupported) return error.message;
  if (error instanceof ServerRefused) {
    if (error.status === 429) return 'Too many tries, wait a minute';
    if (error.status === 403) return 'Origin or access refused - check the setup guide';
    return `The server answered with an error (${error.status})`;
  }
  if ((error as { name?: string } | null)?.name === 'InvalidStateError') {
    return 'This phone already has a passkey for this app';
  }
  return 'The passkey prompt was cancelled or timed out';
}
