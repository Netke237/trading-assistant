/**
 * The phone app's offline data (MOBILE-P1b B4, #762): one IndexedDB record,
 * with a time per part and none for the record. A record of another version or
 * shape is read as none. Without a working IndexedDB nothing is kept.
 */
import { PARTS, isSnapshotPart, type SnapshotPartName } from './mobileParts';
import { onSnapshotClear } from './snapshotClear';

export const SNAPSHOT_KEY = 'bamendjou:mobile-snapshot';
export const SNAPSHOT_VERSION = 1;
export const SNAPSHOT_DB = 'bamendjou:mobile';
export const SNAPSHOT_STORE = 'kv';

/** A part dated further ahead than this is not usable. */
const CLOCK_SKEW_MS = 60_000;

export interface SnapshotPart { data: unknown; asOf: number }
export interface SnapshotRecord {
  version: typeof SNAPSHOT_VERSION;
  parts: Partial<Record<SnapshotPartName, SnapshotPart>>;
}

/** Counts clears: whatever started before one must not write or apply after it. */
let generation = 0;
export const snapshotGeneration = (): number => generation;

const isObject = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);

/** The record, or null when any of it is not what this version writes. */
function parseRecord(raw: unknown): SnapshotRecord | null {
  if (!isObject(raw) || raw.version !== SNAPSHOT_VERSION || !isObject(raw.parts)) return null;
  const parts: SnapshotRecord['parts'] = {};
  try {
    for (const [name, part] of Object.entries(raw.parts)) {
      if (!isSnapshotPart(name) || !isObject(part)) return null;
      const { data, asOf } = part;
      if (typeof asOf !== 'number' || !Number.isFinite(asOf) || asOf <= 0) return null;
      const parsed = PARTS[name].parse(data);
      if (asOf <= Date.now() + CLOCK_SKEW_MS) parts[name] = { data: parsed, asOf };
    }
  } catch {
    return null;
  }
  return { version: SNAPSHOT_VERSION, parts };
}

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(SNAPSHOT_DB, 1);
    request.onupgradeneeded = () => { request.result.createObjectStore(SNAPSHOT_STORE); };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

/** One transaction; resolves when it has committed. */
async function transaction<T>(mode: IDBTransactionMode, work: (store: IDBObjectStore) => () => T): Promise<T> {
  const database = await openDatabase();
  try {
    return await new Promise<T>((resolve, reject) => {
      const tx = database.transaction(SNAPSHOT_STORE, mode);
      const result = work(tx.objectStore(SNAPSHOT_STORE));
      tx.oncomplete = () => resolve(result());
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    });
  } finally {
    database.close();
  }
}

export async function readSnapshot(): Promise<SnapshotRecord | null> {
  try {
    const raw = await transaction('readonly', (store) => {
      const request = store.get(SNAPSHOT_KEY);
      return () => request.result as unknown;
    });
    return parseRecord(raw);
  } catch {
    return null;
  }
}

/**
 * Puts one part into the record. Read and write share one transaction, so
 * parts written at the same time cannot lose each other.
 */
export async function writeSnapshotPart(
  name: SnapshotPartName, data: unknown, asOf: number, startedIn: number,
): Promise<void> {
  if (startedIn !== generation) return;
  try {
    await transaction('readwrite', (store) => {
      const request = store.get(SNAPSHOT_KEY);
      request.onsuccess = () => {
        if (startedIn !== generation) return;
        const parts = parseRecord(request.result)?.parts ?? {};
        if ((parts[name]?.asOf ?? 0) >= asOf) return;
        store.put({ version: SNAPSHOT_VERSION, parts: { ...parts, [name]: { data, asOf } } }, SNAPSHOT_KEY);
      };
      return () => undefined;
    });
  } catch {
    // No storage: the data stays in memory only.
  }
}

export async function deleteSnapshot(): Promise<void> {
  // Before anything is awaited, so no write that is under way can come after.
  generation += 1;
  if (typeof indexedDB === 'undefined') return;
  await transaction('readwrite', (store) => {
    store.delete(SNAPSHOT_KEY);
    return () => undefined;
  });
}

// At module level: a rejected passkey is found on the lock screen, where no
// data component is mounted.
onSnapshotClear(deleteSnapshot);
