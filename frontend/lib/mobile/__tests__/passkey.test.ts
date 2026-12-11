import { setApiBase } from '@/lib/apiBase';
import {
  attestationCredential, assertionCredential, bytes, fixture,
  installAuthenticator, installAuthServer,
} from '../../../__mocks__/mobileAuthFakes';
import {
  CREDENTIAL_ID_KEY, RP_ID_KEY, PasskeyRejected, ServerRefused, ServerUnreachable,
  credentialToJson, getStepUpAssertion, hasOfflinePasskey, loginWithPasskey, registerPasskey, verifyPasskeyOnPhone,
} from '../passkey';

const BASE = 'https://api.example';
const ID = fixture.login.credential.id;

beforeEach(() => {
  localStorage.clear();
  setApiBase(BASE);
});
afterEach(() => {
  setApiBase(null);
  jest.useRealTimers();
});

const asBytes = (value: unknown) => Array.from(new Uint8Array(value as ArrayBuffer));
const expected = (base64url: string) => Array.from(new Uint8Array(bytes(base64url)));

describe('the JSON py_webauthn parses', () => {
  it('serialises a registration credential exactly as the P1a service accepted it', () => {
    const json = credentialToJson(attestationCredential() as unknown as PublicKeyCredential);
    expect(json).toStrictEqual(fixture.registration.credential);
  });

  it('serialises a login assertion exactly as the P1a service accepted it', () => {
    const json = credentialToJson(assertionCredential() as unknown as PublicKeyCredential);
    expect(json).toStrictEqual(fixture.login.credential);
  });

  it('writes base64url without padding', () => {
    const json = credentialToJson({
      rawId: new Uint8Array([251, 255, 254, 1]).buffer,
      type: 'public-key',
      response: {
        clientDataJSON: new Uint8Array([255]).buffer,
        authenticatorData: new Uint8Array([251, 240]).buffer,
        signature: new Uint8Array([0]).buffer,
        userHandle: null,
      },
      getClientExtensionResults: () => ({}),
    } as unknown as PublicKeyCredential);
    expect(json.id).toBe('-__-AQ');
    expect(json.rawId).toBe('-__-AQ');
    expect(json.response).toStrictEqual({ clientDataJSON: '_w', authenticatorData: '-_A', signature: 'AA' });
  });
});

describe('registration', () => {
  it('runs begin, create and finish and remembers the passkey', async () => {
    const server = installAuthServer();
    const authenticator = installAuthenticator();
    await registerPasskey('123456', 'Xiaomi 13T Pro');

    expect(server.calls()).toEqual(['POST register/begin', 'POST register/finish']);
    expect(server.fetch.mock.calls[0][0]).toBe(`${BASE}/api/mobile-auth/register/begin`);
    for (const [, init] of server.fetch.mock.calls) {
      expect(init).toMatchObject({ credentials: 'include', headers: { 'Content-Type': 'application/json' } });
    }
    expect(server.sentBody('register/begin')).toEqual({ code: '123456' });
    expect(server.sentBody('register/finish')).toStrictEqual({
      code: '123456', label: 'Xiaomi 13T Pro', credential: fixture.registration.credential,
    });

    const { publicKey } = authenticator.create.mock.calls[0][0] as { publicKey: PublicKeyCredentialCreationOptions };
    const sent = fixture.registration.options;
    expect(asBytes(publicKey.challenge)).toEqual(expected(sent.challenge));
    expect(asBytes(publicKey.user.id)).toEqual(expected(sent.user.id));
    expect(publicKey.rp).toEqual(sent.rp);
    expect(publicKey.pubKeyCredParams).toEqual(sent.pubKeyCredParams);
    expect(publicKey.authenticatorSelection).toEqual({
      residentKey: 'required', requireResidentKey: true, userVerification: 'required',
    });
    expect(localStorage.getItem(CREDENTIAL_ID_KEY)).toBe(ID);
    expect(localStorage.getItem(RP_ID_KEY)).toBe('example.test');
  });

  it('converts the excluded credential ids to bytes', async () => {
    installAuthServer({
      'register/begin': {
        status: 200,
        body: { ...fixture.registration.options, excludeCredentials: [{ type: 'public-key', id: ID }] },
      },
    });
    const authenticator = installAuthenticator();
    await registerPasskey('123456', 'spare');
    const { publicKey } = authenticator.create.mock.calls[0][0] as { publicKey: PublicKeyCredentialCreationOptions };
    expect(publicKey.excludeCredentials).toHaveLength(1);
    expect(asBytes(publicKey.excludeCredentials![0].id)).toEqual(expected(ID));
  });

  it.each([400, 403, 429])('reports a %s and remembers nothing', async (status) => {
    const server = installAuthServer({ 'register/finish': status });
    installAuthenticator();
    await expect(registerPasskey('123456', 'x')).rejects.toMatchObject({ status });
    await expect(registerPasskey('123456', 'x')).rejects.toBeInstanceOf(ServerRefused);
    expect(server.calls()).toHaveLength(4);
    expect(localStorage.length).toBe(0);
  });
});

describe('login', () => {
  it('runs begin, get with user verification, and finish', async () => {
    const server = installAuthServer();
    const authenticator = installAuthenticator();
    await loginWithPasskey();

    expect(server.calls()).toEqual(['POST login/begin', 'POST login/finish']);
    for (const [, init] of server.fetch.mock.calls) expect(init).toMatchObject({ credentials: 'include' });
    expect(server.sentBody('login/finish')).toStrictEqual({ credential: fixture.login.credential });
    const { publicKey } = authenticator.get.mock.calls[0][0] as { publicKey: PublicKeyCredentialRequestOptions };
    expect(asBytes(publicKey.challenge)).toEqual(expected(fixture.login.options.challenge));
    expect(publicKey.rpId).toBe('example.test');
    expect(publicKey.userVerification).toBe('required');
    expect(publicKey.allowCredentials).toEqual([]);
    expect(localStorage.getItem(CREDENTIAL_ID_KEY)).toBe(ID);
    expect(localStorage.getItem(RP_ID_KEY)).toBe('example.test');
  });

  it('calls a 400 on finish a rejected passkey and forgets that passkey', async () => {
    localStorage.setItem(CREDENTIAL_ID_KEY, ID);
    localStorage.setItem(RP_ID_KEY, 'example.test');
    installAuthServer({ 'login/finish': 400 });
    installAuthenticator();
    await expect(loginWithPasskey()).rejects.toBeInstanceOf(PasskeyRejected);
    expect(hasOfflinePasskey()).toBe(false);
    expect(localStorage.length).toBe(0);
  });

  it('keeps the remembered passkey when another one is rejected', async () => {
    localStorage.setItem(CREDENTIAL_ID_KEY, 'another');
    localStorage.setItem(RP_ID_KEY, 'example.test');
    installAuthServer({ 'login/finish': 400 });
    installAuthenticator();
    await expect(loginWithPasskey()).rejects.toBeInstanceOf(PasskeyRejected);
    expect(localStorage.getItem(CREDENTIAL_ID_KEY)).toBe('another');
  });

  it.each([
    ['login/begin', 400], ['login/begin', 403], ['login/finish', 401],
    ['login/finish', 403], ['login/finish', 429], ['login/finish', 500],
  ])('does not call %s answering %s a rejected passkey', async (path, status) => {
    localStorage.setItem(CREDENTIAL_ID_KEY, ID);
    installAuthServer({ [path]: status });
    installAuthenticator();
    const error = await loginWithPasskey().catch((e) => e);
    expect(error).toBeInstanceOf(ServerRefused);
    expect(error).not.toBeInstanceOf(PasskeyRejected);
    expect(error.status).toBe(status);
    expect(localStorage.getItem(CREDENTIAL_ID_KEY)).toBe(ID);
  });

  it('calls a network failure unreachable', async () => {
    installAuthServer({ 'login/begin': 'down' });
    const authenticator = installAuthenticator();
    await expect(loginWithPasskey()).rejects.toBeInstanceOf(ServerUnreachable);
    expect(authenticator.get).not.toHaveBeenCalled();
  });

  it('gives up on a request that never answers', async () => {
    jest.useFakeTimers();
    installAuthServer({ 'login/begin': 'hang' });
    installAuthenticator();
    const result = loginWithPasskey().catch((e) => e);
    await jest.advanceTimersByTimeAsync(15_000);
    expect(await result).toBeInstanceOf(ServerUnreachable);
  });
});

describe('the offline check on the phone', () => {
  beforeEach(() => {
    localStorage.setItem(CREDENTIAL_ID_KEY, ID);
    localStorage.setItem(RP_ID_KEY, 'example.test');
  });

  it('asks for the remembered passkey with user verification and a fresh challenge, without the server', async () => {
    const server = installAuthServer();
    const authenticator = installAuthenticator();
    await verifyPasskeyOnPhone();
    await verifyPasskeyOnPhone();
    expect(server.fetch).not.toHaveBeenCalled();
    const [first, second] = authenticator.get.mock.calls.map(
      ([options]) => (options as { publicKey: PublicKeyCredentialRequestOptions }).publicKey);
    expect(first.userVerification).toBe('required');
    expect(first.rpId).toBe('example.test');
    expect(first.allowCredentials).toHaveLength(1);
    expect(first.allowCredentials![0].type).toBe('public-key');
    expect(asBytes(first.allowCredentials![0].id)).toEqual(expected(ID));
    expect(asBytes(first.challenge)).toHaveLength(32);
    expect(asBytes(first.challenge)).not.toEqual(asBytes(second.challenge));
  });

  it.each([CREDENTIAL_ID_KEY, RP_ID_KEY])('is impossible without %s', async (key) => {
    localStorage.removeItem(key);
    const authenticator = installAuthenticator();
    expect(hasOfflinePasskey()).toBe(false);
    await expect(verifyPasskeyOnPhone()).rejects.toThrow();
    expect(authenticator.get).not.toHaveBeenCalled();
  });

  it('fails when the phone prompt is refused or gives nothing', async () => {
    const authenticator = installAuthenticator();
    authenticator.get.mockRejectedValueOnce(new DOMException('no', 'NotAllowedError'));
    await expect(verifyPasskeyOnPhone()).rejects.toThrow();
    authenticator.get.mockResolvedValueOnce(null);
    await expect(verifyPasskeyOnPhone()).rejects.toThrow();
  });
});

describe('the step-up assertion for one order (MOBILE-P3-PAPER-TRADE T7)', () => {
  it('asks the authenticator with user verification and returns the credential JSON, with no request', async () => {
    const server = installAuthServer();
    const authenticator = installAuthenticator();
    const json = await getStepUpAssertion(fixture.login.options);
    expect(json).toStrictEqual(fixture.login.credential);
    expect(server.calls()).toEqual([]);
    const { publicKey } = authenticator.get.mock.calls[0][0] as { publicKey: PublicKeyCredentialRequestOptions };
    expect(asBytes(publicKey.challenge)).toEqual(expected(fixture.login.options.challenge));
    expect(publicKey.rpId).toBe('example.test');
    expect(publicKey.userVerification).toBe('required');
  });

  it('touches nothing the login keeps: no remembered passkey is written or forgotten', async () => {
    localStorage.setItem(CREDENTIAL_ID_KEY, 'other');
    localStorage.setItem(RP_ID_KEY, 'other.test');
    installAuthServer();
    installAuthenticator();
    await getStepUpAssertion(fixture.login.options);
    expect(localStorage.getItem(CREDENTIAL_ID_KEY)).toBe('other');
    expect(localStorage.getItem(RP_ID_KEY)).toBe('other.test');
    expect(localStorage).toHaveLength(2);
  });

  it('passes a cancelled prompt on, and says when passkeys are unsupported', async () => {
    const authenticator = installAuthenticator();
    authenticator.get.mockRejectedValueOnce(new DOMException('no', 'NotAllowedError'));
    await expect(getStepUpAssertion(fixture.login.options)).rejects.toMatchObject({ name: 'NotAllowedError' });
    Object.defineProperty(window, 'PublicKeyCredential', { configurable: true, value: undefined });
    await expect(getStepUpAssertion(fixture.login.options)).rejects.toMatchObject({ message: expect.stringMatching(/passkeys/) });
  });
});
