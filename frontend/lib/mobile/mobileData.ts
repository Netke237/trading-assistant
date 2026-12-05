/**
 * The phone app's data (MOBILE-P1b B4, #762). The desktop stores are not used:
 * they keep numbers across failures and stamp them when a sync finishes.
 *
 * The rules, per part:
 * - `asOf` is the time its request STARTED. An answer is applied only if that
 *   start is newer than `asOf`; a failure changes neither data nor `asOf`.
 * - `live` needs a success of this page session, no failure of a request made
 *   later than the successful one (nor of that one itself, when it timed out),
 *   and a start younger than LIVE_MAX_AGE_MS. Else the data is a `snapshot`.
 *   An older request failing after a newer success changes nothing.
 */
import { getApiBase } from '@/lib/apiBase';
import { reportUnauthorized } from './lockState';
import {
  PARTS, PART_NAMES, SNAPSHOT_PARTS, isSnapshotPart, type PartData, type PartName,
} from './mobileParts';
import { readSnapshot, snapshotGeneration, writeSnapshotPart } from './snapshot';
import { onSnapshotClear } from './snapshotClear';

export const FETCH_TIMEOUT_MS = 20_000;
export const LIVE_MAX_AGE_MS = 90_000;
export const POLL_MS = 30_000;

export interface MobileData<T> {
  data: T | null;
  /** When the request that brought `data` started (ms). */
  asOf: number | null;
  source: 'live' | 'snapshot' | 'none';
}

interface PartState {
  data: unknown;
  asOf: number | null;
  /** Order number of the request behind `data`; 0 if not from this session. */
  succeeded: number;
  /** Highest order number of a failed request. */
  failed: number;
}

const EMPTY: PartState = { data: null, asOf: null, succeeded: 0, failed: 0 };

const states = new Map<PartName, PartState>();
const listeners = new Set<() => void>();
/** Numbers the requests in the order they were made. */
let requests = 0;

const stateOf = (name: PartName): PartState => states.get(name) ?? EMPTY;

function set(name: PartName, next: PartState): void {
  states.set(name, next);
  listeners.forEach((listener) => listener());
}

export function subscribeMobileData(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function readPart<P extends PartName>(name: P, now: number): MobileData<PartData[P]> {
  const { data, asOf, succeeded, failed } = stateOf(name);
  if (asOf === null) return { data: null, asOf: null, source: 'none' };
  const age = now - asOf;
  const live = succeeded > failed && age >= 0 && age < LIVE_MAX_AGE_MS;
  return { data: data as PartData[P], asOf, source: live ? 'live' : 'snapshot' };
}

/** Drops everything held in memory. */
export function resetMobileData(): void {
  states.clear();
  listeners.forEach((listener) => listener());
}

onSnapshotClear(resetMobileData);

/** One GET of one part. Never rejects. */
export async function fetchPart(name: PartName): Promise<void> {
  const { path, parse, view } = PARTS[name];
  const url = `${getApiBase()}${path}`;
  const generation = snapshotGeneration();
  const order = ++requests;
  const controller = new AbortController();
  const fail = () => {
    if (generation !== snapshotGeneration()) return;
    const state = stateOf(name);
    set(name, { ...state, failed: Math.max(state.failed, order) });
  };
  // Marks the failure itself: a `fetch` that ignores the abort may never settle.
  const timer = setTimeout(() => {
    controller.abort();
    fail();
  }, FETCH_TIMEOUT_MS);

  try {
    const startedAt = Date.now();
    const response = await fetch(url, { signal: controller.signal, cache: 'no-store', credentials: 'include' });
    if (response.status === 401) reportUnauthorized();
    if (!response.ok) throw new Error(`${path}: ${response.status}`);
    const stored = parse(await response.json());

    if (generation !== snapshotGeneration()) return; // cleared meanwhile
    // Too late, though the timer did not run (a frozen tab): never live.
    if (Date.now() - startedAt >= FETCH_TIMEOUT_MS) fail();
    const state = stateOf(name);
    if (state.asOf !== null && startedAt <= state.asOf) {
      // A later request with an earlier start: the clock was set back. What is
      // held must not read as live again when the clock catches up.
      if (startedAt < state.asOf && order > state.succeeded) fail();
      return;
    }
    set(name, { ...state, data: view ? view(stored) : stored, asOf: startedAt, succeeded: order });
    if (isSnapshotPart(name)) void writeSnapshotPart(name, stored, startedAt, generation);
  } catch {
    fail();
  } finally {
    clearTimeout(timer);
  }
}

/** Fills in what the snapshot has and memory does not have newer. */
export async function loadSnapshot(): Promise<void> {
  const generation = snapshotGeneration();
  const record = await readSnapshot();
  if (!record || generation !== snapshotGeneration()) return;
  for (const name of SNAPSHOT_PARTS) {
    const saved = record.parts[name];
    const state = stateOf(name);
    if (!saved || (state.asOf !== null && saved.asOf <= state.asOf)) continue;
    const { view } = PARTS[name];
    set(name, { ...state, data: view ? view(saved.data) : saved.data, asOf: saved.asOf, succeeded: 0 });
  }
}

/**
 * Reads the snapshot, then fetches every part every 30 s while the page is
 * visible, and at once on becoming visible or online. Returns the stop function.
 */
export function startPolling(): () => void {
  let timer: ReturnType<typeof setInterval> | undefined;
  const fetchAll = () => PART_NAMES.forEach((name) => { void fetchPart(name); });
  const stop = () => {
    clearInterval(timer);
    timer = undefined;
  };
  const restart = () => {
    stop();
    if (document.visibilityState === 'hidden') return;
    fetchAll();
    timer = setInterval(fetchAll, POLL_MS);
  };

  void loadSnapshot();
  restart();
  document.addEventListener('visibilitychange', restart);
  window.addEventListener('online', restart);
  return () => {
    stop();
    document.removeEventListener('visibilitychange', restart);
    window.removeEventListener('online', restart);
  };
}
