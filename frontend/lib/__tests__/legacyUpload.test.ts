import { migrateLegacyIfBackendEmpty, legacyBackupKey, type LegacyUploadOptions } from '@/lib/legacyUpload';

// MOBILE-P0 T2 (#724) — generic legacy-localStorage -> backend upload helper.

interface Item { id: string; v: number }
const KEY = 'bamendjou-test-v1';
const BACKUP = 'bamendjou:legacy-backup:' + KEY;

function setup(opts: {
  local?: Item[] | string | null;
  backend?: Item[];
  fetchFails?: boolean;
  uploadFailsAfter?: number; // upload n items then throw
  corrupt?: (items: Item[]) => Item[]; // what the backend actually stores
  unrepresentable?: boolean;
}) {
  window.localStorage.clear();
  if (opts.local !== undefined && opts.local !== null) {
    window.localStorage.setItem(KEY, typeof opts.local === 'string' ? opts.local : JSON.stringify(opts.local));
  }
  const backend: Item[] = [...(opts.backend ?? [])];
  const uploadCalls: Item[][] = [];
  const o: LegacyUploadOptions<Item> = {
    key: KEY,
    parse: (raw) => {
      const j = JSON.parse(raw) as Item[];
      if (!Array.isArray(j)) throw new Error('bad');
      return { items: j, unrepresentable: opts.unrepresentable };
    },
    fetchBackend: async () => {
      if (opts.fetchFails) throw new Error('down');
      return backend.map((i) => ({ ...i }));
    },
    keyOf: (i) => i.id,
    upload: async (items) => {
      uploadCalls.push(items);
      let n = 0;
      for (const it of items) {
        if (opts.uploadFailsAfter !== undefined && n >= opts.uploadFailsAfter) throw new Error('mid');
        backend.push(opts.corrupt ? opts.corrupt([it])[0] : { ...it });
        n++;
      }
    },
  };
  return { o, backend, uploadCalls };
}

const A = { id: 'a', v: 1 }, B = { id: 'b', v: 2 }, C = { id: 'c', v: 3 };

describe('migrateLegacyIfBackendEmpty', () => {
  it('returns no-legacy when nothing is stored', async () => {
    const { o } = setup({});
    expect(await migrateLegacyIfBackendEmpty(o)).toBe('no-legacy');
  });

  it('uploads local-only items, verifies, backs up, then removes the key', async () => {
    const { o, backend } = setup({ local: [A, B] });
    const raw = window.localStorage.getItem(KEY);
    expect(await migrateLegacyIfBackendEmpty(o)).toBe('migrated');
    expect(backend).toEqual([A, B]);
    expect(window.localStorage.getItem(KEY)).toBeNull();
    expect(window.localStorage.getItem(BACKUP)).toBe(raw);
  });

  it('writes the backup before removeItem', async () => {
    const { o } = setup({ local: [A] });
    const order: string[] = [];
    const set = Storage.prototype.setItem;
    const rem = Storage.prototype.removeItem;
    jest.spyOn(Storage.prototype, 'setItem').mockImplementation(function (this: Storage, k: string, v: string) {
      order.push('set:' + k); return set.call(this, k, v);
    });
    jest.spyOn(Storage.prototype, 'removeItem').mockImplementation(function (this: Storage, k: string) {
      order.push('remove:' + k); return rem.call(this, k);
    });
    await migrateLegacyIfBackendEmpty(o);
    jest.restoreAllMocks();
    expect(order.indexOf('set:' + BACKUP)).toBeGreaterThanOrEqual(0);
    expect(order.indexOf('set:' + BACKUP)).toBeLessThan(order.indexOf('remove:' + KEY));
    expect(legacyBackupKey(KEY)).toBe(BACKUP);
  });

  it('backend unreachable: untouched, no upload', async () => {
    const { o, uploadCalls } = setup({ local: [A], fetchFails: true });
    expect(await migrateLegacyIfBackendEmpty(o)).toBe('backend-unreachable');
    expect(uploadCalls).toHaveLength(0);
    expect(window.localStorage.getItem(KEY)).not.toBeNull();
    expect(window.localStorage.getItem(BACKUP)).toBeNull();
  });

  it('upload fails midway: local untouched, no backup, retry completes', async () => {
    const { o, backend } = setup({ local: [A, B, C], uploadFailsAfter: 1 });
    expect(await migrateLegacyIfBackendEmpty(o)).toBe('upload-failed');
    expect(window.localStorage.getItem(KEY)).not.toBeNull();
    expect(window.localStorage.getItem(BACKUP)).toBeNull();
    expect(backend).toEqual([A]);
    // next load: backend now has A; only B, C uploaded
    const retry = { ...o, upload: async (items: Item[]) => { items.forEach((i) => backend.push({ ...i })); } };
    expect(await migrateLegacyIfBackendEmpty(retry)).toBe('migrated');
    expect(backend.map((i) => i.id).sort()).toEqual(['a', 'b', 'c']);
    expect(window.localStorage.getItem(KEY)).toBeNull();
  });

  it('deep-equality verify mismatch (id present, content differs): keeps local', async () => {
    const { o } = setup({ local: [A], corrupt: (xs) => xs.map((x) => ({ ...x, v: 999 })) });
    expect(await migrateLegacyIfBackendEmpty(o)).toBe('verify-failed');
    expect(window.localStorage.getItem(KEY)).not.toBeNull();
    expect(window.localStorage.getItem(BACKUP)).toBeNull();
  });

  it('merges by key: backend-only kept, backend wins on same key, local-only uploaded', async () => {
    const { o, backend, uploadCalls } = setup({ local: [{ id: 'a', v: 1 }, B], backend: [{ id: 'a', v: 42 }, C] });
    expect(await migrateLegacyIfBackendEmpty(o)).toBe('migrated');
    expect(uploadCalls).toEqual([[B]]);
    expect(backend).toEqual([{ id: 'a', v: 42 }, C, B]);
    expect(window.localStorage.getItem(KEY)).toBeNull();
  });

  it('nothing missing on backend: no upload call, still migrates', async () => {
    const { o, uploadCalls } = setup({ local: [A], backend: [A] });
    expect(await migrateLegacyIfBackendEmpty(o)).toBe('migrated');
    expect(uploadCalls).toHaveLength(0);
  });

  it('double mount is single-flight', async () => {
    const { o, uploadCalls, backend } = setup({ local: [A, B] });
    const [r1, r2] = await Promise.all([migrateLegacyIfBackendEmpty(o), migrateLegacyIfBackendEmpty(o)]);
    expect(r1).toBe('migrated');
    expect(r2).toBe('migrated');
    expect(uploadCalls).toHaveLength(1);
    expect(backend).toHaveLength(2);
  });

  it('future-version / lossy payload: no fetch-upload, no removeItem', async () => {
    const { o, uploadCalls } = setup({ local: [A], unrepresentable: true });
    const rem = jest.spyOn(Storage.prototype, 'removeItem');
    expect(await migrateLegacyIfBackendEmpty(o)).toBe('unrepresentable');
    expect(uploadCalls).toHaveLength(0);
    expect(rem).not.toHaveBeenCalled();
    rem.mockRestore();
    expect(window.localStorage.getItem(KEY)).not.toBeNull();
    expect(window.localStorage.getItem(BACKUP)).toBeNull();
  });

  it('malformed payload: untouched, no upload', async () => {
    const { o, uploadCalls } = setup({ local: '{not json' });
    expect(await migrateLegacyIfBackendEmpty(o)).toBe('malformed');
    expect(uploadCalls).toHaveLength(0);
    expect(window.localStorage.getItem(KEY)).toBe('{not json');
  });

  it('later load deletes the backup only when backend still equals it', async () => {
    const { o, backend } = setup({ local: [A] });
    await migrateLegacyIfBackendEmpty(o);
    expect(window.localStorage.getItem(BACKUP)).not.toBeNull();
    // backend lost the item: backup must stay
    backend.length = 0;
    expect(await migrateLegacyIfBackendEmpty(o)).toBe('no-legacy');
    expect(window.localStorage.getItem(BACKUP)).not.toBeNull();
    backend.push({ ...A });
    expect(await migrateLegacyIfBackendEmpty(o)).toBe('no-legacy');
    expect(window.localStorage.getItem(BACKUP)).toBeNull();
  });
});
