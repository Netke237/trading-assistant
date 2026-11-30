import { WATCHLIST_STORAGE_KEY, migrateWatchlist, parseLegacyWatchlist } from '@/lib/watchlistStore';
import { legacyBackupKey } from '@/lib/legacyUpload';

// One fake backend shared by every store instance in a test.
const mockBackend = {
  symbols: [] as string[],
  down: false,
  failAdd: false,
  failRemove: false,
  adds: [] as string[],
  removes: [] as string[],
};

jest.mock('@/lib/api', () => ({
  api: {
    getWatchlist: jest.fn(async () => {
      if (mockBackend.down) throw new Error('down');
      return mockBackend.symbols.map((symbol) => ({ symbol }));
    }),
    addWatchlist: jest.fn(async (symbol: string) => {
      if (mockBackend.down || mockBackend.failAdd) throw new Error('add failed');
      mockBackend.adds.push(symbol);
      const s = symbol.toUpperCase();
      if (!mockBackend.symbols.includes(s)) mockBackend.symbols.push(s);
      return { symbol: s };
    }),
    removeWatchlist: jest.fn(async (symbol: string) => {
      if (mockBackend.down || mockBackend.failRemove) throw new Error('remove failed');
      mockBackend.removes.push(symbol);
      mockBackend.symbols = mockBackend.symbols.filter((x) => x !== symbol.toUpperCase());
    }),
  },
}));

type Mod = typeof import('@/lib/watchlistStore');

function freshStore(): Mod['useWatchlistStore'] {
  let m!: Mod;
  jest.isolateModules(() => {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    m = require('@/lib/watchlistStore');
  });
  return m.useWatchlistStore;
}

const legacy = (added: string[], version = 1) => JSON.stringify({ state: { added }, version });

describe('watchlistStore — backend is the truth', () => {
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
    Object.assign(mockBackend, { symbols: [], down: false, failAdd: false, failRemove: false, adds: [], removes: [] });
  });

  it('before the first load nothing is watched and nothing crashes', () => {
    const useStore = freshStore();
    const s = useStore.getState();
    expect(s.added).toEqual([]);
    expect(s.loaded).toBe(false);
    expect(s.isWatched('AAPL')).toBe(false);
  });

  it('syncFromBackend loads uppercase symbols; an empty backend list is a valid empty list', async () => {
    mockBackend.symbols = ['AAPL', 'MSFT'];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().added).toEqual(['AAPL', 'MSFT']);
    expect(useStore.getState().loaded).toBe(true);

    mockBackend.symbols = [];
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().added).toEqual([]);
    expect(useStore.getState().error).toBe(false);
  });

  it('backend down keeps the last good list and sets error', async () => {
    mockBackend.symbols = ['AAPL'];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    mockBackend.down = true;
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().added).toEqual(['AAPL']);
    expect(useStore.getState().error).toBe(true);
    mockBackend.down = false;
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().error).toBe(false);
  });

  it('addSymbol writes the backend, uppercases, ignores blanks and duplicates', async () => {
    const useStore = freshStore();
    const p = useStore.getState().addSymbol('aapl');
    expect(useStore.getState().isWatched('AAPL')).toBe(true); // optimistic
    expect(await p).toBe(true);
    expect(await useStore.getState().addSymbol('AAPL')).toBe(true);
    expect(await useStore.getState().addSymbol('  ')).toBe(false);
    expect(mockBackend.adds).toEqual(['AAPL']);
    expect(mockBackend.symbols).toEqual(['AAPL']);
  });

  it('addSymbol reverts when the backend write fails (no local-only state)', async () => {
    mockBackend.failAdd = true;
    const useStore = freshStore();
    expect(await useStore.getState().addSymbol('AAPL')).toBe(false);
    expect(useStore.getState().added).toEqual([]);
    expect(useStore.getState().error).toBe(true);
  });

  it('removeSymbol calls the backend and reverts on failure', async () => {
    mockBackend.symbols = ['AAPL', 'MSFT'];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    mockBackend.failRemove = true;
    expect(await useStore.getState().removeSymbol('AAPL')).toBe(false);
    expect(useStore.getState().added).toEqual(['AAPL', 'MSFT']);
    mockBackend.failRemove = false;
    expect(await useStore.getState().removeSymbol('aapl')).toBe(true);
    expect(useStore.getState().added).toEqual(['MSFT']);
    expect(mockBackend.symbols).toEqual(['MSFT']);
  });

  it('two store instances over one backend show identical data after reload', async () => {
    const a = freshStore();
    const b = freshStore();
    await a.getState().addSymbol('AAPL');
    await a.getState().addSymbol('TSLA');
    await b.getState().syncFromBackend();
    expect(b.getState().added).toEqual(a.getState().added);
    expect(b.getState().added).toEqual(['AAPL', 'TSLA']);
  });

  it('does not persist the symbol list to localStorage', async () => {
    const useStore = freshStore();
    await useStore.getState().addSymbol('AAPL');
    expect(mem[WATCHLIST_STORAGE_KEY]).toBeUndefined();
  });
});

describe('watchlistStore — legacy upload', () => {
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
    Object.assign(mockBackend, { symbols: [], down: false, failAdd: false, failRemove: false, adds: [], removes: [] });
  });

  it('uploads local symbols, verifies, and removes the key (backup kept)', async () => {
    mem[WATCHLIST_STORAGE_KEY] = legacy(['aapl', 'MSFT']);
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(mockBackend.symbols.sort()).toEqual(['AAPL', 'MSFT']);
    expect(mem[WATCHLIST_STORAGE_KEY]).toBeUndefined();
    expect(mem[legacyBackupKey(WATCHLIST_STORAGE_KEY)]).toBeDefined();
    expect(useStore.getState().added.sort()).toEqual(['AAPL', 'MSFT']);
  });

  it('backend has other symbols and local has extras: union, nothing lost', async () => {
    mockBackend.symbols = ['NVDA', 'AAPL'];
    mem[WATCHLIST_STORAGE_KEY] = legacy(['AAPL', 'TSLA']);
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(mockBackend.adds).toEqual(['TSLA']); // AAPL is already there
    expect(mockBackend.symbols.sort()).toEqual(['AAPL', 'NVDA', 'TSLA']);
    expect(useStore.getState().added.sort()).toEqual(['AAPL', 'NVDA', 'TSLA']);
  });

  it('failed upload keeps the local copy and the store keeps reading the backend', async () => {
    mockBackend.symbols = ['NVDA'];
    mem[WATCHLIST_STORAGE_KEY] = legacy(['AAPL']);
    mockBackend.failAdd = true;
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(mem[WATCHLIST_STORAGE_KEY]).toBe(legacy(['AAPL']));
    expect(useStore.getState().added).toEqual(['NVDA']);
    // next load retries and succeeds
    mockBackend.failAdd = false;
    await useStore.getState().syncFromBackend();
    expect(mem[WATCHLIST_STORAGE_KEY]).toBeUndefined();
    expect(mockBackend.symbols.sort()).toEqual(['AAPL', 'NVDA']);
  });

  it('backend down keeps the local copy and does not clear it', async () => {
    mem[WATCHLIST_STORAGE_KEY] = legacy(['AAPL']);
    mockBackend.down = true;
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(mem[WATCHLIST_STORAGE_KEY]).toBe(legacy(['AAPL']));
    expect(mem[legacyBackupKey(WATCHLIST_STORAGE_KEY)]).toBeUndefined();
    expect(useStore.getState().error).toBe(true);
  });

  it('future-version and malformed payloads stay untouched', async () => {
    const useStore = freshStore();
    mem[WATCHLIST_STORAGE_KEY] = legacy(['AAPL'], 2);
    await useStore.getState().syncFromBackend();
    expect(mem[WATCHLIST_STORAGE_KEY]).toBe(legacy(['AAPL'], 2));
    expect(mockBackend.adds).toEqual([]);

    mem[WATCHLIST_STORAGE_KEY] = '{not json';
    await useStore.getState().syncFromBackend();
    expect(mem[WATCHLIST_STORAGE_KEY]).toBe('{not json');
    expect(mockBackend.adds).toEqual([]);
  });

  it('StrictMode double mount does not double-upload', async () => {
    mem[WATCHLIST_STORAGE_KEY] = legacy(['AAPL', 'MSFT']);
    const useStore = freshStore();
    await Promise.all([useStore.getState().syncFromBackend(), useStore.getState().syncFromBackend()]);
    expect(mockBackend.adds.sort()).toEqual(['AAPL', 'MSFT']);
  });

  it('an old v0 payload (lowercase) is understood through migrateWatchlist', async () => {
    mem[WATCHLIST_STORAGE_KEY] = legacy(['aapl'], 0);
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(mockBackend.symbols).toEqual(['AAPL']);
  });
});

describe('parseLegacyWatchlist — seed rule', () => {
  // Rule: a local list equal to the pristine seed is not user data and uploads
  // nothing; any list that differs from the seed is the user's own and uploads whole
  // (including seed symbols they kept).
  it('the pristine seed list is not uploaded', () => {
    expect(parseLegacyWatchlist(legacy(['SPY', 'QQQ']), ['SPY', 'QQQ']).items).toEqual([]);
    expect(parseLegacyWatchlist(legacy([]), []).items).toEqual([]);
  });
  it('a list that differs from the seed is uploaded whole', () => {
    expect(parseLegacyWatchlist(legacy(['spy', 'AAPL']), ['SPY', 'QQQ']).items).toEqual(['SPY', 'AAPL']);
    expect(parseLegacyWatchlist(legacy(['AAPL']), []).items).toEqual(['AAPL']);
  });
  it('flags future versions and rejects malformed payloads', () => {
    expect(parseLegacyWatchlist(legacy(['AAPL'], 9)).unrepresentable).toBe(true);
    expect(() => parseLegacyWatchlist('null')).toThrow();
    expect(() => parseLegacyWatchlist(JSON.stringify({ state: { added: 'x' }, version: 1 }))).toThrow();
  });
});

describe('watchlistStore — migrate (T4)', () => {
  it('v0 -> v1 uppercases all persisted symbols', () => {
    expect(migrateWatchlist({ added: ['aapl', 'Tsla'] }, 0).added).toEqual(['AAPL', 'TSLA']);
  });
  it('v0 -> v1 defaults to an empty array when added is missing/malformed', () => {
    expect(migrateWatchlist({}, 0).added).toEqual([]);
    expect(migrateWatchlist({ added: 'not-an-array' }, 0).added).toEqual([]);
  });
  it('v1 -> v1 is a passthrough', () => {
    const state = { added: ['AAPL'] };
    expect(migrateWatchlist(state, 1)).toEqual(state);
  });
});
