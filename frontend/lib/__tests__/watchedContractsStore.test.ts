import { legacyBackupKey } from '@/lib/legacyUpload';
import {
  migrateWatchedContracts, sanitizePersisted, parseLegacyWatchedContracts, WATCHED_CONTRACTS_STORAGE_KEY,
} from '@/lib/watchedContractsStore';
import type { ContractGrading } from '@/types/domain';

const A = 'AAPL|190|2026-05-15|C';
const B = 'MSFT|400|2026-06-19|P';
const C = 'XOM|110|2026-07-17|C';
const G: ContractGrading = { contract_rules: { min_volume: 20 }, hold_min_days: 20, hold_max_days: 25, stock_score: 72 };
const G2: ContractGrading = { ...G, stock_score: 55 };

// One fake backend shared by every store instance in a test.
const mockBackend = {
  rows: [] as { contract_id: string; grading: ContractGrading | null }[],
  down: false,
  failAdd: false,
  failRemove: false,
  failDetail: false,
  posts: [] as { id: string; grading: ContractGrading | null | undefined }[],
  deletes: [] as string[],
};

jest.mock('@/lib/api', () => ({
  api: {
    getWatchedContractsDetail: jest.fn(async () => {
      if (mockBackend.down || mockBackend.failDetail) throw new Error('down');
      return JSON.parse(JSON.stringify(mockBackend.rows));
    }),
    addWatchedContract: jest.fn(async (id: string, grading?: ContractGrading | null) => {
      if (mockBackend.down || mockBackend.failAdd) throw new Error('add failed');
      mockBackend.posts.push({ id, grading });
      const row = mockBackend.rows.find((r) => r.contract_id === id);
      // Like the backend: an explicit grading (object or null) overwrites; no key keeps.
      if (row) { if (grading !== undefined) row.grading = grading; }
      else mockBackend.rows.push({ contract_id: id, grading: grading ?? null });
      return { contract_id: id };
    }),
    removeWatchedContract: jest.fn(async (id: string) => {
      if (mockBackend.down || mockBackend.failRemove) throw new Error('remove failed');
      mockBackend.deletes.push(id);
      mockBackend.rows = mockBackend.rows.filter((r) => r.contract_id !== id);
    }),
  },
}));

type Mod = typeof import('@/lib/watchedContractsStore');

function freshStore(): Mod['useWatchedContractsStore'] {
  let m!: Mod;
  jest.isolateModules(() => {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    m = require('@/lib/watchedContractsStore');
  });
  return m.useWatchedContractsStore;
}

const legacy = (ids: string[], grading: Record<string, unknown> = {}, version = 3) =>
  JSON.stringify({ state: { ids, grading }, version });

describe('watchedContractsStore — migrate', () => {
  it('v1 -> v3 keeps the ids and adds an empty grading map', () => {
    expect(migrateWatchedContracts({ ids: [A] }, 1)).toEqual({ ids: [A], grading: {} });
  });

  it('v2 -> v3 keeps the ids and adds an empty grading map', () => {
    expect(migrateWatchedContracts({ ids: [A, B] }, 2)).toEqual({ ids: [A, B], grading: {} });
  });

  it('v3 is kept as is', () => {
    expect(migrateWatchedContracts({ ids: [A], grading: { [A]: G } }, 3)).toEqual({ ids: [A], grading: { [A]: G } });
  });

  it('drops orphan keys and corrupt grading entries during migration', () => {
    expect(migrateWatchedContracts({
      ids: [A],
      grading: { [A]: G, [B]: G2, corrupt: { stock_score: 999 } },
    }, 3)).toEqual({ ids: [A], grading: { [A]: G } });
  });

  it('a non-object or array grading, and non-string or empty ids, are repaired', () => {
    expect(migrateWatchedContracts({ ids: [A, 7, '', null], grading: [G] }, 3)).toEqual({ ids: [A], grading: {} });
  });
});

describe('watchedContractsStore — sanitizePersisted', () => {
  it('drops orphan keys not present in ids', () => {
    expect(sanitizePersisted({ ids: [A], grading: { [A]: G, [B]: G2 } })).toEqual({ ids: [A], grading: { [A]: G } });
  });

  it('drops invalid grading entries', () => {
    expect(sanitizePersisted({ ids: [A], grading: { [A]: { stock_score: 999 } } })).toEqual({ ids: [A], grading: {} });
  });

  it('handles non-array ids by resetting ids to [] and grading to {}', () => {
    expect(sanitizePersisted({ ids: 'not-an-array', grading: { [A]: G } })).toEqual({ ids: [], grading: {} });
  });
});

describe('parseLegacyWatchedContracts', () => {
  it('maps ids and their grading through migrateWatchedContracts', () => {
    expect(parseLegacyWatchedContracts(legacy([A, B], { [A]: G })).items).toEqual([
      { contract_id: A, grading: G },
      { contract_id: B, grading: null },
    ]);
  });

  it('a v2 payload carries no grading', () => {
    expect(parseLegacyWatchedContracts(legacy([A], { [A]: G }, 2)).items).toEqual([{ contract_id: A, grading: null }]);
  });

  it('flags future versions and rejects malformed payloads', () => {
    expect(parseLegacyWatchedContracts(legacy([A], {}, 4)).unrepresentable).toBe(true);
    expect(() => parseLegacyWatchedContracts('not json')).toThrow();
    expect(() => parseLegacyWatchedContracts(JSON.stringify({ state: { ids: 'x' }, version: 3 }))).toThrow();
    expect(() => parseLegacyWatchedContracts(JSON.stringify({ state: null, version: 3 }))).toThrow();
  });
});

describe('watchedContractsStore — backend is the truth', () => {
  let mem: Record<string, string>;

  beforeEach(() => {
    mem = {};
    Object.defineProperty(window, 'localStorage', {
      value: {
        getItem: jest.fn((k: string) => (k in mem ? mem[k] : null)),
        setItem: jest.fn((k: string, v: string) => { mem[k] = v; }),
        removeItem: jest.fn((k: string) => { delete mem[k]; }),
      },
      writable: true,
      configurable: true,
    });
    Object.assign(mockBackend, { rows: [], down: false, failAdd: false, failRemove: false, failDetail: false, posts: [], deletes: [] });
  });

  it('before the first load nothing is watched', () => {
    const useStore = freshStore();
    const s = useStore.getState();
    expect(s.ids).toEqual([]);
    expect(s.loaded).toBe(false);
    expect(s.isWatched(A)).toBe(false);
  });

  it('syncFromBackend loads ids and grading from /detail; an empty backend is a valid empty list', async () => {
    mockBackend.rows = [{ contract_id: A, grading: G }, { contract_id: B, grading: null }];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().ids).toEqual([A, B]);
    expect(useStore.getState().grading).toEqual({ [A]: G });
    expect(useStore.getState().loaded).toBe(true);
    mockBackend.rows = [];
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().ids).toEqual([]);
    expect(useStore.getState().grading).toEqual({});
    expect(useStore.getState().error).toBe(false);
  });

  it('backend down keeps the last good state and sets error', async () => {
    mockBackend.rows = [{ contract_id: A, grading: G }];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    mockBackend.down = true;
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().ids).toEqual([A]);
    expect(useStore.getState().grading).toEqual({ [A]: G });
    expect(useStore.getState().error).toBe(true);
    mockBackend.down = false;
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().error).toBe(false);
  });

  it('a no-op sync keeps the ids and grading references', async () => {
    mockBackend.rows = [{ contract_id: A, grading: G }];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    const before = useStore.getState();
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().ids).toBe(before.ids);
    expect(useStore.getState().grading).toBe(before.grading);
  });

  it('add writes the backend with the grading (optimistic) and resolves true', async () => {
    const useStore = freshStore();
    const p = useStore.getState().add(A, G);
    expect(useStore.getState().isWatched(A)).toBe(true);
    expect(await p).toBe(true);
    expect(mockBackend.rows).toEqual([{ contract_id: A, grading: G }]);
    expect(useStore.getState().grading[A]).toEqual(G);
  });

  it('add reverts when the backend write fails (no local-only state)', async () => {
    mockBackend.failAdd = true;
    const useStore = freshStore();
    expect(await useStore.getState().add(A, G)).toBe(false);
    expect(useStore.getState().ids).toEqual([]);
    expect(useStore.getState().grading).toEqual({});
    expect(useStore.getState().error).toBe(true);
  });

  it('a failed re-add of a present id restores its previous grading', async () => {
    mockBackend.rows = [{ contract_id: A, grading: G }];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    mockBackend.failAdd = true;
    expect(await useStore.getState().add(A, G2)).toBe(false);
    expect(useStore.getState().ids).toEqual([A]);
    expect(useStore.getState().grading[A]).toEqual(G);
  });

  it('remove calls the backend; a failure restores the id, its grading and its place', async () => {
    mockBackend.rows = [{ contract_id: A, grading: G }, { contract_id: B, grading: G2 }, { contract_id: C, grading: null }];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    mockBackend.failRemove = true;
    expect(await useStore.getState().remove(B)).toBe(false);
    expect(useStore.getState().ids).toEqual([A, B, C]);
    expect(useStore.getState().grading[B]).toEqual(G2);
    mockBackend.failRemove = false;
    expect(await useStore.getState().remove(B)).toBe(true);
    expect(useStore.getState().ids).toEqual([A, C]);
    expect(useStore.getState().grading[B]).toBeUndefined();
    expect(mockBackend.deletes).toEqual([B]);
  });

  it('a failure reverts only its own id, leaving a concurrent change intact', async () => {
    const useStore = freshStore();
    mockBackend.failAdd = true;
    const p1 = useStore.getState().add(A, G);
    mockBackend.failAdd = false;
    const p2 = useStore.getState().add(B);
    await Promise.all([p1, p2]);
    expect(useStore.getState().ids).toEqual([B]);
  });

  it('a 422 on the grading retries once with null: the star stays, YAML-graded', async () => {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const api = require('@/lib/api').api as { addWatchedContract: jest.Mock };
    api.addWatchedContract.mockRejectedValueOnce(new Error('API /api/watched-contracts → 422: grading: bad'));
    jest.spyOn(console, 'warn').mockImplementation(() => {});
    const useStore = freshStore();
    expect(await useStore.getState().add(A, G)).toBe(true);
    expect(mockBackend.posts).toEqual([{ id: A, grading: null }]);
    expect(useStore.getState().ids).toEqual([A]);
    expect(useStore.getState().grading[A]).toBeUndefined();
    (console.warn as jest.Mock).mockRestore();
  });

  it('two store instances over one backend show identical data after reload', async () => {
    const one = freshStore();
    await one.getState().add(A, G);
    await one.getState().add(B);
    await one.getState().remove(B);
    const two = freshStore();
    await one.getState().syncFromBackend();
    await two.getState().syncFromBackend();
    expect(two.getState().ids).toEqual(one.getState().ids);
    expect(two.getState().grading).toEqual(one.getState().grading);
    expect(two.getState().ids).toEqual([A]);
  });

  it('does not persist to localStorage', async () => {
    const useStore = freshStore();
    await useStore.getState().add(A, G);
    expect(mem[WATCHED_CONTRACTS_STORAGE_KEY]).toBeUndefined();
  });

  describe('legacy upload', () => {
    it('uploads local ids with grading, verifies, removes the key (backup kept)', async () => {
      mem[WATCHED_CONTRACTS_STORAGE_KEY] = legacy([A, B], { [A]: G });
      const useStore = freshStore();
      await useStore.getState().syncFromBackend();
      expect(useStore.getState().ids).toEqual([A, B]);
      expect(useStore.getState().grading).toEqual({ [A]: G });
      expect(mem[WATCHED_CONTRACTS_STORAGE_KEY]).toBeUndefined();
      expect(mem[legacyBackupKey(WATCHED_CONTRACTS_STORAGE_KEY)]).toBeDefined();
      expect(mockBackend.posts).toEqual([{ id: A, grading: G }, { id: B, grading: undefined }]);
    });

    it('backend-only + local-only: union, nothing lost', async () => {
      mockBackend.rows = [{ contract_id: B, grading: G2 }];
      mem[WATCHED_CONTRACTS_STORAGE_KEY] = legacy([A], { [A]: G });
      const useStore = freshStore();
      await useStore.getState().syncFromBackend();
      expect(useStore.getState().ids.slice().sort()).toEqual([A, B].sort());
      expect(useStore.getState().grading).toEqual({ [A]: G, [B]: G2 });
    });

    it('a local grading is never uploaded over an existing backend row', async () => {
      mockBackend.rows = [{ contract_id: A, grading: G2 }];
      mem[WATCHED_CONTRACTS_STORAGE_KEY] = legacy([A, B], { [A]: G, [B]: G });
      const useStore = freshStore();
      await useStore.getState().syncFromBackend();
      expect(mockBackend.posts).toEqual([{ id: B, grading: G }]);
      expect(useStore.getState().grading[A]).toEqual(G2);
      expect(mockBackend.rows.find((r) => r.contract_id === A)!.grading).toEqual(G2);
    });

    it('failed upload keeps the local copy and the store keeps reading the backend', async () => {
      mockBackend.rows = [{ contract_id: B, grading: null }];
      mockBackend.failAdd = true;
      mem[WATCHED_CONTRACTS_STORAGE_KEY] = legacy([A], { [A]: G });
      const useStore = freshStore();
      await useStore.getState().syncFromBackend();
      expect(mem[WATCHED_CONTRACTS_STORAGE_KEY]).toBe(legacy([A], { [A]: G }));
      expect(useStore.getState().ids).toEqual([B]);
      expect(useStore.getState().loaded).toBe(true);
    });

    it('backend down keeps the local copy and does not clear it', async () => {
      mockBackend.down = true;
      mem[WATCHED_CONTRACTS_STORAGE_KEY] = legacy([A], { [A]: G });
      const useStore = freshStore();
      await useStore.getState().syncFromBackend();
      expect(mem[WATCHED_CONTRACTS_STORAGE_KEY]).toBeDefined();
      expect(useStore.getState().error).toBe(true);
      expect(useStore.getState().ids).toEqual([]);
    });

    it('future-version and malformed payloads stay untouched', async () => {
      for (const raw of [legacy([A], {}, 4), 'not json', JSON.stringify({ state: { ids: 'x' }, version: 3 })]) {
        mem = { [WATCHED_CONTRACTS_STORAGE_KEY]: raw };
        const useStore = freshStore();
        await useStore.getState().syncFromBackend();
        expect(mem[WATCHED_CONTRACTS_STORAGE_KEY]).toBe(raw);
        expect(mockBackend.posts).toEqual([]);
      }
    });

    it('an old v1 payload is understood through migrateWatchedContracts', async () => {
      mem[WATCHED_CONTRACTS_STORAGE_KEY] = legacy([A], {}, 1);
      const useStore = freshStore();
      await useStore.getState().syncFromBackend();
      expect(useStore.getState().ids).toEqual([A]);
      expect(mem[WATCHED_CONTRACTS_STORAGE_KEY]).toBeUndefined();
    });

    it('StrictMode double mount does not double-upload', async () => {
      mem[WATCHED_CONTRACTS_STORAGE_KEY] = legacy([A], { [A]: G });
      const useStore = freshStore();
      await Promise.all([useStore.getState().syncFromBackend(), useStore.getState().syncFromBackend()]);
      expect(mockBackend.posts).toHaveLength(1);
    });
  });
});
