/**
 * Whether the phone app is locked (MOBILE-P1b B3, #761).
 *
 * "Offline" means no answer from the server. Any answer, a 401 above all, is
 * not offline and never opens the offline view.
 *
 * A 401 alone does not clear the offline data: an expired session answers it
 * just like a reset. A reset shows when the server rejects the passkey at the
 * next login, and then the data is cleared.
 */
import { useSyncExternalStore } from 'react';
import {
  PasskeyRejected, ServerRefused, ServerUnreachable,
  checkSession, describeFailure, hasOfflinePasskey, loginWithPasskey, logoutSession, verifyPasskeyOnPhone,
} from './passkey';
import { reloadPage } from './reloadPage';
import { clearSnapshot } from './snapshotClear';

export type LockState =
  | { status: 'checking' }
  | { status: 'locked'; reachable: boolean; notice: string | null }
  | { status: 'unlocked'; mode: 'online' | 'offline' };

/**
 * Set by "Lock now" until the next login: if the logout did not reach the
 * server, the session cookie still works and must not reopen the app.
 */
const LOCKED_KEY = 'bamendjou:mobile-locked';

const CHECKING: LockState = { status: 'checking' };

let state: LockState = CHECKING;
/** Counts state changes, so a slow answer cannot undo a later one. */
let version = 0;
const listeners = new Set<() => void>();

function set(next: LockState): void {
  state = next;
  version += 1;
  listeners.forEach((listener) => listener());
}

const locked = (reachable = true, notice: string | null = null): LockState =>
  ({ status: 'locked', reachable, notice });

export function getLockState(): LockState {
  return state;
}

export function subscribeLockState(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function useLockState(): LockState {
  return useSyncExternalStore(subscribeLockState, getLockState, () => CHECKING);
}

/** Back to the state of a freshly loaded page (tests). */
export function resetLockState(): void {
  set(CHECKING);
}

function lockedByUser(): boolean {
  try {
    return localStorage.getItem(LOCKED_KEY) !== null;
  } catch {
    return false;
  }
}

function setLockedByUser(value: boolean): void {
  try {
    if (value) localStorage.setItem(LOCKED_KEY, '1');
    else localStorage.removeItem(LOCKED_KEY);
  } catch {
    // Without storage "Lock now" still locks this page and logs out.
  }
}

/** The state the server's answer about the session leads to. */
async function askServer(): Promise<LockState> {
  try {
    const { valid, status } = await checkSession();
    if (valid) {
      if (!lockedByUser()) return { status: 'unlocked', mode: 'online' };
      await logoutSession().catch(() => {});
      return locked();
    }
    if (status === 401) return locked();
    return locked(true, status === 200 ? 'Unexpected answer from the server' : describeFailure(new ServerRefused(status)));
  } catch {
    return locked(false);
  }
}

export async function startSessionCheck(): Promise<void> {
  set(CHECKING);
  const started = version;
  const next = await askServer();
  if (version === started) set(next);
}

/** The next contact after an offline unlock. Still no answer: stays offline. */
export async function recheckWhileOffline(): Promise<void> {
  if (state.status !== 'unlocked' || state.mode !== 'offline') return;
  const started = version;
  const next = await askServer();
  if (version !== started) return;
  if (next.status === 'locked' && !next.reachable) return;
  set(next);
}

/** The login ceremony; the page reloads so everything loads with the session. */
export async function unlock(): Promise<void> {
  const started = version;
  try {
    await loginWithPasskey();
    setLockedByUser(false);
    reloadPage();
  } catch (error) {
    if (error instanceof PasskeyRejected) await clearSnapshot();
    if (version !== started) return;
    if (error instanceof ServerUnreachable) set(locked(false));
    else if (error instanceof PasskeyRejected) {
      set(locked(true, 'This passkey was not accepted. If the passkeys were reset, register this phone again.'));
    } else set(locked(true, describeFailure(error)));
  }
}

/** Only when the server cannot be reached and a passkey was used here before. */
export async function unlockOffline(): Promise<void> {
  if (state.status !== 'locked' || state.reachable || !hasOfflinePasskey()) return;
  const started = version;
  try {
    await verifyPasskeyOnPhone();
    if (version === started) set({ status: 'unlocked', mode: 'offline' });
  } catch (error) {
    if (version === started) set(locked(false, describeFailure(error)));
  }
}

/** For any data request that was answered 401. */
export function reportUnauthorized(): void {
  if (state.status === 'unlocked') set(locked());
}

/** "Lock now": locks, clears the offline data, ends the server session. */
export async function lockNow(): Promise<void> {
  setLockedByUser(true);
  // First, so that nothing is still mounted to write the data back.
  set(locked());
  const started = version;
  await clearSnapshot();
  try {
    await logoutSession();
  } catch (error) {
    if (error instanceof ServerUnreachable && version === started) set(locked(false));
  }
}
