import { setApiBase } from '@/lib/apiBase';
import { fixture, installAuthenticator, installAuthServer, type Answer } from '../../../__mocks__/mobileAuthFakes';
import { reloadPage } from '../reloadPage';
import { CREDENTIAL_ID_KEY, RP_ID_KEY } from '../passkey';
import { onSnapshotClear } from '../snapshotClear';
import {
  getLockState, lockNow, recheckWhileOffline, reportUnauthorized, resetLockState,
  startSessionCheck, subscribeLockState, unlock, unlockOffline,
} from '../lockState';

jest.mock('../reloadPage', () => ({ reloadPage: jest.fn() }));

const cleared = jest.fn();
onSnapshotClear(cleared);

function remember() {
  localStorage.setItem(CREDENTIAL_ID_KEY, fixture.login.credential.id);
  localStorage.setItem(RP_ID_KEY, 'example.test');
}

beforeEach(() => {
  localStorage.clear();
  setApiBase('https://api.example');
  resetLockState();
  cleared.mockClear();
  jest.mocked(reloadPage).mockClear();
  installAuthenticator();
});
afterEach(() => {
  setApiBase(null);
  jest.useRealTimers();
});

const LOCKED = { status: 'locked', reachable: true, notice: null };
const ONLINE = { status: 'unlocked', mode: 'online' };
const OFFLINE = { status: 'unlocked', mode: 'offline' };

describe('the session check', () => {
  it('starts as checking', () => {
    expect(getLockState()).toEqual({ status: 'checking' });
  });

  it('unlocks online on a valid session', async () => {
    const server = installAuthServer();
    await startSessionCheck();
    expect(getLockState()).toEqual(ONLINE);
    expect(server.calls()).toEqual(['GET session']);
    expect(server.fetch.mock.calls[0][1]).toMatchObject({ credentials: 'include' });
  });

  it('locks on 401 and keeps the snapshot', async () => {
    remember();
    installAuthServer({ session: 401 });
    await startSessionCheck();
    expect(getLockState()).toEqual(LOCKED);
    expect(cleared).not.toHaveBeenCalled();
    expect(localStorage.getItem(CREDENTIAL_ID_KEY)).not.toBeNull();
  });

  it.each([403, 429, 500, 502, 503])('stays locked, not offline, on %s', async (status) => {
    installAuthServer({ session: status });
    await startSessionCheck();
    expect(getLockState()).toMatchObject({ status: 'locked', reachable: true, notice: expect.any(String) });
  });

  it('does not unlock on a 200 that is not the session answer', async () => {
    installAuthServer({ session: { status: 200, body: '<html>hotel wifi</html>' } });
    await startSessionCheck();
    expect(getLockState()).toMatchObject({ status: 'locked', reachable: true, notice: expect.any(String) });
  });

  it('treats a network error as unreachable', async () => {
    installAuthServer({ session: 'down' });
    await startSessionCheck();
    expect(getLockState()).toEqual({ status: 'locked', reachable: false, notice: null });
  });

  it('treats a check that hangs as unreachable after a bounded wait', async () => {
    jest.useFakeTimers();
    installAuthServer({ session: 'hang' });
    const done = startSessionCheck();
    await jest.advanceTimersByTimeAsync(7_000);
    expect(getLockState()).toEqual({ status: 'checking' });
    await jest.advanceTimersByTimeAsync(1_000);
    await done;
    expect(getLockState()).toEqual({ status: 'locked', reachable: false, notice: null });
  });

  it('tells subscribers', async () => {
    installAuthServer();
    const seen: string[] = [];
    const stop = subscribeLockState(() => seen.push(getLockState().status));
    await startSessionCheck();
    stop();
    reportUnauthorized();
    expect(seen).toEqual(['checking', 'unlocked']);
  });
});

describe('unlocking online', () => {
  beforeEach(async () => {
    installAuthServer({ session: 401 });
    await startSessionCheck();
  });

  it('logs in and reloads the page once', async () => {
    const server = installAuthServer();
    await unlock();
    expect(server.calls()).toEqual(['POST login/begin', 'POST login/finish']);
    expect(reloadPage).toHaveBeenCalledTimes(1);
  });

  it('does not reload again when the reloaded page checks the session', async () => {
    installAuthServer();
    await unlock();
    resetLockState();
    await startSessionCheck();
    expect(getLockState()).toEqual(ONLINE);
    installAuthServer({ session: 401 });
    resetLockState();
    await startSessionCheck();
    expect(getLockState()).toEqual(LOCKED);
    expect(reloadPage).toHaveBeenCalledTimes(1);
  });

  it('clears the snapshot when the server rejects the passkey', async () => {
    remember();
    installAuthServer({ 'login/finish': 400 });
    await unlock();
    expect(cleared).toHaveBeenCalledTimes(1);
    expect(getLockState()).toMatchObject({ status: 'locked', reachable: true, notice: expect.stringContaining('not accepted') });
    expect(localStorage.getItem(CREDENTIAL_ID_KEY)).toBeNull();
    expect(reloadPage).not.toHaveBeenCalled();
  });

  it.each([
    [401, expect.any(String)],
    [403, 'Origin or access refused - check the setup guide'],
    [429, 'Too many tries, wait a minute'],
    [500, expect.stringContaining('500')],
  ])('keeps the snapshot on %s and says why', async (status, notice) => {
    remember();
    installAuthServer({ 'login/finish': status as Answer });
    await unlock();
    expect(getLockState()).toEqual({ status: 'locked', reachable: true, notice });
    expect(cleared).not.toHaveBeenCalled();
    expect(reloadPage).not.toHaveBeenCalled();
  });

  it('turns to the offline lock screen when the server cannot be reached', async () => {
    installAuthServer({ 'login/begin': 'down' });
    await unlock();
    expect(getLockState()).toMatchObject({ status: 'locked', reachable: false });
    expect(cleared).not.toHaveBeenCalled();
  });

  it('stays locked when the passkey prompt is cancelled', async () => {
    const server = installAuthServer();
    installAuthenticator().get.mockRejectedValue(new DOMException('no', 'NotAllowedError'));
    await unlock();
    expect(getLockState()).toMatchObject({ status: 'locked', reachable: true, notice: expect.any(String) });
    expect(server.calls()).toEqual(['POST login/begin']);
    expect(cleared).not.toHaveBeenCalled();
  });
});

describe('unlocking offline', () => {
  beforeEach(async () => {
    installAuthServer({ session: 'down' });
    await startSessionCheck();
  });

  it('unlocks on the phone prompt alone, without reloading', async () => {
    remember();
    const server = installAuthServer();
    const authenticator = installAuthenticator();
    await unlockOffline();
    expect(getLockState()).toEqual(OFFLINE);
    expect(authenticator.get).toHaveBeenCalledTimes(1);
    expect(server.fetch).not.toHaveBeenCalled();
    expect(reloadPage).not.toHaveBeenCalled();
  });

  it('stays locked without a remembered passkey', async () => {
    const authenticator = installAuthenticator();
    await unlockOffline();
    expect(getLockState()).toMatchObject({ status: 'locked', reachable: false });
    expect(authenticator.get).not.toHaveBeenCalled();
  });

  it('stays locked when the prompt fails', async () => {
    remember();
    installAuthenticator().get.mockRejectedValue(new DOMException('no', 'NotAllowedError'));
    await unlockOffline();
    expect(getLockState()).toMatchObject({ status: 'locked', reachable: false, notice: expect.any(String) });
  });

  it('is not available after the server has answered 401', async () => {
    remember();
    installAuthServer({ session: 401 });
    await startSessionCheck();
    const authenticator = installAuthenticator();
    await unlockOffline();
    expect(getLockState()).toEqual(LOCKED);
    expect(authenticator.get).not.toHaveBeenCalled();
  });

  it.each([
    [200, ONLINE],
    ['down', OFFLINE],
    ['hang', OFFLINE],
    [401, LOCKED],
    [403, expect.objectContaining({ status: 'locked', reachable: true })],
    [502, expect.objectContaining({ status: 'locked', reachable: true })],
  ])('on the next contact (session %s) ends up right', async (answer, state) => {
    jest.useFakeTimers();
    remember();
    await unlockOffline();
    installAuthServer({ session: answer as Answer });
    const done = recheckWhileOffline();
    await jest.advanceTimersByTimeAsync(8_000);
    await done;
    expect(getLockState()).toEqual(state);
    expect(cleared).not.toHaveBeenCalled();
  });

  it('checks nothing unless unlocked offline', async () => {
    const server = installAuthServer();
    await recheckWhileOffline();
    expect(server.fetch).not.toHaveBeenCalled();
    expect(getLockState()).toMatchObject({ status: 'locked' });
  });
});

describe('a 401 from a data fetch', () => {
  it('locks an online session and keeps the snapshot', async () => {
    installAuthServer();
    await startSessionCheck();
    reportUnauthorized();
    expect(getLockState()).toEqual(LOCKED);
    expect(cleared).not.toHaveBeenCalled();
  });

  it('locks an offline session', async () => {
    remember();
    installAuthServer({ session: 'down' });
    await startSessionCheck();
    await unlockOffline();
    reportUnauthorized();
    expect(getLockState()).toEqual(LOCKED);
  });

  it('wins over a session check still in flight', async () => {
    installAuthServer();
    await startSessionCheck();
    reportUnauthorized();
    const before = getLockState();
    reportUnauthorized();
    expect(getLockState()).toBe(before);
  });
});

describe('Lock now', () => {
  beforeEach(async () => {
    remember();
    installAuthServer();
    await startSessionCheck();
  });

  it('locks, clears the snapshot and logs out', async () => {
    const server = installAuthServer();
    const order: string[] = [];
    const stop = onSnapshotClear(async () => { order.push(getLockState().status); });
    await lockNow();
    stop();
    expect(order).toEqual(['locked']);
    expect(cleared).toHaveBeenCalledTimes(1);
    expect(server.calls()).toEqual(['POST logout']);
    expect(server.fetch.mock.calls[0][1]).toMatchObject({ credentials: 'include' });
    expect(getLockState()).toEqual(LOCKED);
  });

  it('locks even when clearing the snapshot fails', async () => {
    const server = installAuthServer();
    const stop = onSnapshotClear(() => { throw new Error('quota'); });
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => {});
    await lockNow();
    stop();
    warn.mockRestore();
    expect(getLockState()).toEqual(LOCKED);
    expect(server.calls()).toEqual(['POST logout']);
  });

  it('stays locked over a session the logout could not end, until a new login', async () => {
    installAuthServer({ logout: 'down' });
    await lockNow();
    expect(getLockState()).toEqual({ status: 'locked', reachable: false, notice: null });

    const server = installAuthServer({ logout: 500 });
    resetLockState();
    await startSessionCheck();
    expect(getLockState()).toEqual(LOCKED);
    expect(server.calls()).toEqual(['GET session', 'POST logout']);

    installAuthServer();
    await unlock();
    resetLockState();
    await startSessionCheck();
    expect(getLockState()).toEqual(ONLINE);
  });

  it('stays locked over that session after an offline unlock too', async () => {
    installAuthServer({ logout: 'down', session: 'down' });
    await lockNow();
    await unlockOffline();
    expect(getLockState()).toEqual(OFFLINE);
    installAuthServer();
    await recheckWhileOffline();
    expect(getLockState()).toEqual(LOCKED);
  });

  it('is not undone by a session check that was already running', async () => {
    jest.useFakeTimers();
    installAuthServer({ session: 'hang' });
    const check = startSessionCheck();
    installAuthServer();
    await lockNow();
    await jest.advanceTimersByTimeAsync(8_000);
    await check;
    expect(getLockState()).toEqual(LOCKED);
  });
});

it('writes only the phone app keys', async () => {
  installAuthServer({ logout: 'down' });
  await startSessionCheck();
  await unlock();
  await lockNow();
  const keys = Object.keys(localStorage);
  expect(keys.length).toBeGreaterThan(0);
  for (const key of keys) expect(key).toMatch(/^bamendjou:mobile-/);
});
