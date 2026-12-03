// MOBILE-P0 T2 (#724) — generic legacy-localStorage -> backend upload.
//
// A store that moves from persist() to a backend plugs in `parse` (its
// existing exported migrateX(), so every historical version is understood),
// `fetchBackend`, `keyOf` and an idempotent `upload`. The helper:
//   - merges by key, never discards: only local items whose key is missing on
//     the backend are uploaded; the backend wins only for the same key;
//   - re-fetches and verifies each uploaded item by deep equality;
//   - never touches a payload the app cannot represent (future version or a
//     field migrateX reports as dropped) and never touches a malformed one;
//   - copies the raw payload to `bamendjou:legacy-backup:<key>` before the one
//     removeItem; the backup is deleted only on a later load that finds every
//     backed-up item still present and equal on the backend;
//   - is single-flight per key (two tabs / StrictMode double mounts).

export interface LegacyParseResult<T> {
  items: T[];
  /** True when the stored version is above the current schema, or a field was dropped. */
  unrepresentable?: boolean;
}

export interface LegacyUploadOptions<T> {
  /** Existing persisted key — never renamed. */
  key: string;
  /** Run the raw payload through the store's migrateX(); throw on malformed input. */
  parse: (raw: string) => LegacyParseResult<T>;
  /** Throw (or reject) when the backend is unreachable or non-2xx. */
  fetchBackend: () => Promise<T[]>;
  keyOf: (item: T) => string;
  /** Idempotent per store; throw on any failure. */
  upload: (items: T[]) => Promise<void>;
  /** Defaults to structural deep equality. */
  equals?: (a: T, b: T) => boolean;
  /** Defaults to window.localStorage. */
  storage?: Storage;
}

export type LegacyUploadResult =
  | 'no-legacy'
  | 'backend-unreachable'
  | 'malformed'
  | 'unrepresentable'
  | 'upload-failed'
  | 'verify-failed'
  | 'migrated';

export function legacyBackupKey(key: string): string {
  return `bamendjou:legacy-backup:${key}`;
}

export function deepEqual(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  const ka = Object.keys(a as object);
  const kb = Object.keys(b as object);
  if (ka.length !== kb.length) return false;
  return ka.every(
    (k) => Object.prototype.hasOwnProperty.call(b, k) && deepEqual((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k]),
  );
}

const inFlight = new Map<string, Promise<LegacyUploadResult>>();

export function migrateLegacyIfBackendEmpty<T>(opts: LegacyUploadOptions<T>): Promise<LegacyUploadResult> {
  const existing = inFlight.get(opts.key);
  if (existing) return existing;
  const p = run(opts).finally(() => {
    inFlight.delete(opts.key);
  });
  inFlight.set(opts.key, p);
  return p;
}

function getStorage(opts: { storage?: Storage }): Storage | null {
  try {
    return opts.storage ?? (typeof window !== 'undefined' ? window.localStorage : null);
  } catch {
    return null;
  }
}

async function run<T>(opts: LegacyUploadOptions<T>): Promise<LegacyUploadResult> {
  const store = getStorage(opts);
  if (!store) return 'no-legacy';
  const eq = opts.equals ?? ((a: T, b: T) => deepEqual(a, b));
  const raw = store.getItem(opts.key);

  if (raw === null) {
    await clearBackupIfBackendEqual(opts, store, eq);
    return 'no-legacy';
  }

  let parsed: LegacyParseResult<T>;
  try {
    parsed = opts.parse(raw);
  } catch {
    return 'malformed';
  }
  if (parsed.unrepresentable) return 'unrepresentable';

  let remote: T[];
  try {
    remote = await opts.fetchBackend();
  } catch {
    return 'backend-unreachable';
  }

  const remoteKeys = new Set(remote.map(opts.keyOf));
  const missing = parsed.items.filter((i) => !remoteKeys.has(opts.keyOf(i)));

  if (missing.length > 0) {
    try {
      await opts.upload(missing);
    } catch {
      return 'upload-failed';
    }
    let after: T[];
    try {
      after = await opts.fetchBackend();
    } catch {
      return 'verify-failed';
    }
    const byKey = new Map(after.map((i) => [opts.keyOf(i), i] as const));
    for (const m of missing) {
      const got = byKey.get(opts.keyOf(m));
      if (got === undefined || !eq(m, got)) return 'verify-failed';
    }
  }

  try {
    store.setItem(legacyBackupKey(opts.key), raw);
    if (store.getItem(legacyBackupKey(opts.key)) !== raw) return 'verify-failed';
  } catch {
    return 'verify-failed'; // cannot back up -> never remove
  }
  store.removeItem(opts.key);
  return 'migrated';
}

async function clearBackupIfBackendEqual<T>(
  opts: LegacyUploadOptions<T>,
  store: Storage,
  eq: (a: T, b: T) => boolean,
): Promise<void> {
  const bk = legacyBackupKey(opts.key);
  const backupRaw = store.getItem(bk);
  if (backupRaw === null) return;
  try {
    const items = opts.parse(backupRaw).items;
    const remote = await opts.fetchBackend();
    const byKey = new Map(remote.map((i) => [opts.keyOf(i), i] as const));
    const allEqual = items.every((i) => {
      const got = byKey.get(opts.keyOf(i));
      return got !== undefined && eq(i, got);
    });
    if (allEqual) store.removeItem(bk);
  } catch {
    // keep the backup
  }
}
