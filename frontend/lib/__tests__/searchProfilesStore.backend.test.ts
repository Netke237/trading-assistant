import { legacyBackupKey } from '@/lib/legacyUpload';
import { SEARCH_PROFILES_STORAGE_KEY, parseLegacySearchProfiles } from '@/lib/searchProfilesStore';
import type { SearchProfile, SearchProfileSnapshot } from '@/types/searchProfile';

type Row = {
  id: string; name: string; snapshot: Record<string, unknown>; schema_version: number;
  created_at: string; updated_at: string;
};

// One fake backend shared by every store instance in a test.
const mockBackend = {
  rows: [] as Row[],
  down: false,
  failCreate: false,
  failReplace: false,
  failDelete: false,
  creates: [] as { id: string; name: string; snapshot: Record<string, unknown>; schema_version: number }[],
  replaces: [] as string[],
  schedule: [] as { id: string; profile_id: string; label: string }[],
  pushes: [] as string[],
};

jest.mock('@/lib/scanScheduleResolve', () => ({
  resolveProfileToScanRequest: jest.fn(() => ({ resolved: true })),
}));

jest.mock('@/lib/api', () => ({
  api: {
    getSearchProfiles: jest.fn(async () => {
      if (mockBackend.down) throw new Error('down');
      return JSON.parse(JSON.stringify(mockBackend.rows));
    }),
    createSearchProfile: jest.fn(async (body: { id: string; name: string; snapshot: Record<string, unknown>; schema_version: number }) => {
      if (mockBackend.down || mockBackend.failCreate) throw new Error('create failed');
      mockBackend.creates.push(JSON.parse(JSON.stringify(body)));
      const existing = mockBackend.rows.find((r) => r.id === body.id);
      if (existing) return existing; // idempotent: never overwrites
      const row: Row = { ...JSON.parse(JSON.stringify(body)), created_at: '2026-11-30T00:00:00+00:00', updated_at: '2026-11-30T00:00:00+00:00' };
      mockBackend.rows.push(row);
      return row;
    }),
    replaceSearchProfile: jest.fn(async (id: string, body: { name: string; snapshot: Record<string, unknown>; schema_version: number }) => {
      if (mockBackend.down || mockBackend.failReplace) throw new Error('replace failed');
      const row = mockBackend.rows.find((r) => r.id === id);
      if (!row) throw new Error('404');
      mockBackend.replaces.push(id);
      Object.assign(row, JSON.parse(JSON.stringify(body)));
      return row;
    }),
    deleteSearchProfile: jest.fn(async (id: string) => {
      if (mockBackend.down || mockBackend.failDelete) throw new Error('delete failed');
      mockBackend.rows = mockBackend.rows.filter((r) => r.id !== id);
    }),
    getScanSchedule: jest.fn(async () => JSON.parse(JSON.stringify(mockBackend.schedule))),
    updateScanScheduleEntry: jest.fn(async (id: string) => { mockBackend.pushes.push(id); }),
  },
}));

type Mod = typeof import('@/lib/searchProfilesStore');

function freshStore(): Mod['useSearchProfilesStore'] {
  let m!: Mod;
  jest.isolateModules(() => {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    m = require('@/lib/searchProfilesStore');
  });
  return m.useSearchProfilesStore;
}

function profile(id: string, name = id, extra: Record<string, unknown> = {}): SearchProfile {
  return {
    id, name, mode: 'options',
    createdAt: '2026-01-01T00:00:00.000Z', updatedAt: '2026-01-02T00:00:00.000Z',
    universe: { pick: 'SP500', customRaw: '', minPriceRaw: '', maxPriceRaw: '', minCapRaw: '', maxCapRaw: '', capUnit: 'B' },
    direction: 'Bullish', horizonPreset: 'Swing', holdMin: 5, holdMax: 15, scanOverrides: {},
    scanSettings: { confidenceGate: { enabled: true, cautionBelow: 50, rejectBelow: 35, atrMult: {
      intraday: { target: 2, stop: 1.5 }, swing: { target: 3, stop: 1.5 }, position: { target: 2.5, stop: 1.5 } } } },
    ...extra,
  } as SearchProfile;
}

function snapshotOf(p: SearchProfile): SearchProfileSnapshot {
  const { id: _i, name: _n, createdAt: _c, updatedAt: _u, ...rest } = p;
  void _i; void _n; void _c; void _u;
  return rest;
}

function rowOf(p: SearchProfile, version = 5): Row {
  const { id, name, ...snapshot } = p;
  return { id, name, snapshot: snapshot as Record<string, unknown>, schema_version: version,
    created_at: '2026-11-01T00:00:00+00:00', updated_at: '2026-11-01T00:00:00+00:00' };
}

const legacy = (profiles: unknown[], version = 5, extra: Record<string, unknown> = {}) =>
  JSON.stringify({ state: { profiles, legacyTargetPctDropped: false, ...extra }, version });

let mem: Record<string, string>;
let setItemCalls: string[];

beforeEach(() => {
  mem = {};
  setItemCalls = [];
  Object.defineProperty(window, 'localStorage', {
    value: {
      getItem: jest.fn((k: string) => (k in mem ? mem[k] : null)),
      setItem: jest.fn((k: string, v: string) => { setItemCalls.push(k); mem[k] = v; }),
      removeItem: jest.fn((k: string) => { delete mem[k]; }),
    },
    writable: true,
    configurable: true,
  });
  Object.assign(mockBackend, {
    rows: [], down: false, failCreate: false, failReplace: false, failDelete: false,
    creates: [], replaces: [], schedule: [], pushes: [],
  });
});

describe('parseLegacySearchProfiles', () => {
  it('returns valid v5 profiles as items, byte-equal to what was stored', () => {
    const p = profile('a', 'A', { futureField: { x: 1 } });
    expect(parseLegacySearchProfiles(legacy([p])).items).toEqual([p]);
  });

  it('flags a payload above the current version and never parses its profiles', () => {
    const r = parseLegacySearchProfiles(legacy([profile('a')], 6));
    expect(r.unrepresentable).toBe(true);
    expect(r.items).toEqual([]);
  });

  it('flags a payload holding a profile sanitising would drop', () => {
    const r = parseLegacySearchProfiles(legacy([profile('a'), { id: 'bad', name: 'x' }]));
    expect(r.unrepresentable).toBe(true);
  });

  it('flags duplicate ids', () => {
    expect(parseLegacySearchProfiles(legacy([profile('a'), profile('a', 'again')])).unrepresentable).toBe(true);
  });

  it('rejects malformed payloads', () => {
    expect(() => parseLegacySearchProfiles('nope')).toThrow();
    expect(() => parseLegacySearchProfiles(JSON.stringify({ state: { profiles: 'x' }, version: 5 }))).toThrow();
    expect(() => parseLegacySearchProfiles(JSON.stringify({ state: null, version: 5 }))).toThrow();
  });
});

describe('searchProfilesStore — backend is the truth', () => {
  it('before the first load the list is empty and not loaded', () => {
    const s = freshStore().getState();
    expect(s.profiles).toEqual([]);
    expect(s.loaded).toBe(false);
  });

  it('loads the backend list as client profiles (id and name from the row, rest from the snapshot)', async () => {
    const a = profile('a', 'Alpha', { futureField: 1 });
    mockBackend.rows = [rowOf(a)];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().profiles).toEqual([a]);
    expect(useStore.getState().loaded).toBe(true);
  });

  it('hides rows it cannot represent (newer schema, invalid shape) but never deletes them', async () => {
    mockBackend.rows = [rowOf(profile('ok')), rowOf(profile('new'), 6), { ...rowOf(profile('bad')), snapshot: { mode: 'weird' } }];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().profiles.map((p) => p.id)).toEqual(['ok']);
    expect(mockBackend.rows.map((r) => r.id)).toEqual(['ok', 'new', 'bad']);
  });

  it('backend down keeps the last good list and sets error', async () => {
    mockBackend.rows = [rowOf(profile('a'))];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    mockBackend.down = true;
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().profiles.map((p) => p.id)).toEqual(['a']);
    expect(useStore.getState().error).toBe(true);
    mockBackend.down = false;
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().error).toBe(false);
  });

  it('saveProfile is optimistic, writes the backend with the same client id and an opaque snapshot, then resyncs schedules', async () => {
    mockBackend.schedule = [{ id: 'e1', profile_id: 'x', label: 'L' }];
    const useStore = freshStore();
    const snap = snapshotOf(profile('ignored'));
    const pending = useStore.getState().saveProfile('Mine', snap);
    expect(useStore.getState().profiles).toHaveLength(1);
    const id = await pending;
    expect(useStore.getState().profiles[0].id).toBe(id);
    expect(mockBackend.creates).toHaveLength(1);
    const body = mockBackend.creates[0];
    expect(body.id).toBe(id);
    expect(body.name).toBe('Mine');
    expect(body.schema_version).toBe(5);
    expect(body.snapshot).toEqual(expect.objectContaining({ mode: 'options', direction: 'Bullish' }));
    expect(body.snapshot).not.toHaveProperty('id');
    expect(body.snapshot).not.toHaveProperty('name');
    await new Promise((r) => setTimeout(r, 20));
    expect(mockBackend.pushes).toEqual([]); // no entry references the new id
  });

  it('saveProfile failure reverts the optimistic profile, rejects and sets error', async () => {
    mockBackend.failCreate = true;
    const useStore = freshStore();
    await expect(useStore.getState().saveProfile('Mine', snapshotOf(profile('x')))).rejects.toThrow();
    expect(useStore.getState().profiles).toEqual([]);
    expect(useStore.getState().error).toBe(true);
    expect(mockBackend.pushes).toEqual([]);
  });

  it('updateProfile PUTs, then pushes the resolved request to the schedule entries of that profile', async () => {
    mockBackend.rows = [rowOf(profile('a', 'A'))];
    mockBackend.schedule = [{ id: 'e1', profile_id: 'a', label: 'L' }, { id: 'e2', profile_id: 'other', label: 'M' }];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    await useStore.getState().updateProfile('a', { ...snapshotOf(profile('a')), holdMax: 30 });
    expect(mockBackend.replaces).toEqual(['a']);
    expect(mockBackend.rows[0].snapshot.holdMax).toBe(30);
    await new Promise((r) => setTimeout(r, 20));
    expect(mockBackend.pushes).toEqual(['e1']);
    expect(useStore.getState().staleScheduleEntryIds).toEqual([]);
  });

  it('updateProfile failure restores only that profile, rejects, and does not push', async () => {
    mockBackend.rows = [rowOf(profile('a', 'A')), rowOf(profile('b', 'B'))];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    mockBackend.failReplace = true;
    await expect(useStore.getState().updateProfile('a', { ...snapshotOf(profile('a')), holdMax: 99 })).rejects.toThrow();
    expect(useStore.getState().profiles.find((p) => p.id === 'a')!.holdMax).toBe(15);
    expect(useStore.getState().error).toBe(true);
    expect(mockBackend.pushes).toEqual([]);
  });

  it('a profile save is not blocked when resolving it for a schedule entry throws: the entry goes stale', async () => {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const resolve = require('@/lib/scanScheduleResolve').resolveProfileToScanRequest as jest.Mock;
    mockBackend.rows = [rowOf(profile('a', 'A'))];
    mockBackend.schedule = [{ id: 'e1', profile_id: 'a', label: 'L' }];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    resolve.mockImplementationOnce(() => { throw new Error('risk limits unavailable'); });
    await expect(useStore.getState().updateProfile('a', { ...snapshotOf(profile('a')), holdMax: 40 })).resolves.toBeUndefined();
    await new Promise((r) => setTimeout(r, 20));
    expect(mockBackend.rows[0].snapshot.holdMax).toBe(40);
    expect(useStore.getState().staleScheduleEntryIds).toEqual(['e1']);
  });

  it('renameProfile and deleteProfile write the backend; failures restore the item in its place', async () => {
    mockBackend.rows = [rowOf(profile('a')), rowOf(profile('b')), rowOf(profile('c'))];
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    mockBackend.failReplace = true;
    await expect(useStore.getState().renameProfile('b', 'New')).rejects.toThrow();
    expect(useStore.getState().profiles.find((p) => p.id === 'b')!.name).toBe('b');
    mockBackend.failReplace = false;
    await useStore.getState().renameProfile('b', 'New');
    expect(mockBackend.rows.find((r) => r.id === 'b')!.name).toBe('New');

    mockBackend.failDelete = true;
    await expect(useStore.getState().deleteProfile('b')).rejects.toThrow();
    expect(useStore.getState().profiles.map((p) => p.id)).toEqual(['a', 'b', 'c']);
    mockBackend.failDelete = false;
    await useStore.getState().deleteProfile('b');
    expect(useStore.getState().profiles.map((p) => p.id)).toEqual(['a', 'c']);
    expect(mockBackend.rows.map((r) => r.id)).toEqual(['a', 'c']);
  });

  it('two store instances over one backend show identical data after reload', async () => {
    const one = freshStore();
    const id = await one.getState().saveProfile('One', snapshotOf(profile('x')));
    await one.getState().renameProfile(id, 'Renamed');
    const two = freshStore();
    await one.getState().syncFromBackend();
    await two.getState().syncFromBackend();
    expect(two.getState().profiles).toEqual(one.getState().profiles);
    expect(two.getState().profiles[0].name).toBe('Renamed');
  });

  it('never writes the legacy key to localStorage', async () => {
    const useStore = freshStore();
    const id = await useStore.getState().saveProfile('One', snapshotOf(profile('x')));
    await useStore.getState().updateProfile(id, snapshotOf(profile('x')));
    await useStore.getState().deleteProfile(id);
    expect(setItemCalls).not.toContain(SEARCH_PROFILES_STORAGE_KEY);
  });
});

describe('searchProfilesStore — legacy upload', () => {
  it('uploads the local list with the SAME ids, verifies, backs up and removes the key', async () => {
    const a = profile('a', 'A', { futureField: { n: [1, null] } });
    mem[SEARCH_PROFILES_STORAGE_KEY] = legacy([a]);
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(mockBackend.rows.map((r) => r.id)).toEqual(['a']);
    expect(mockBackend.creates[0].snapshot.createdAt).toBe(a.createdAt);
    expect(useStore.getState().profiles).toEqual([a]);
    expect(mem[SEARCH_PROFILES_STORAGE_KEY]).toBeUndefined();
    expect(mem[legacyBackupKey(SEARCH_PROFILES_STORAGE_KEY)]).toBeDefined();
  });

  it('is the union of backend and local; a same-id backend profile is not overwritten', async () => {
    mockBackend.rows = [rowOf(profile('a', 'Backend A')), rowOf(profile('b', 'B'))];
    mem[SEARCH_PROFILES_STORAGE_KEY] = legacy([profile('a', 'Local A', { holdMax: 99 }), profile('c', 'C')]);
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    const byId = Object.fromEntries(useStore.getState().profiles.map((p) => [p.id, p]));
    expect(Object.keys(byId).sort()).toEqual(['a', 'b', 'c']);
    expect(byId.a.name).toBe('Backend A');
    expect(byId.a.holdMax).toBe(15);
    expect(mockBackend.creates.map((c) => c.id)).toEqual(['c']);
  });

  it('a failed upload keeps the local payload', async () => {
    mockBackend.failCreate = true;
    const raw = legacy([profile('a')]);
    mem[SEARCH_PROFILES_STORAGE_KEY] = raw;
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(mem[SEARCH_PROFILES_STORAGE_KEY]).toBe(raw);
    expect(mem[legacyBackupKey(SEARCH_PROFILES_STORAGE_KEY)]).toBeUndefined();
  });

  it('backend down keeps the local payload', async () => {
    mockBackend.down = true;
    const raw = legacy([profile('a')]);
    mem[SEARCH_PROFILES_STORAGE_KEY] = raw;
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(mem[SEARCH_PROFILES_STORAGE_KEY]).toBe(raw);
    expect(useStore.getState().error).toBe(true);
  });

  it('a future-version payload is left untouched byte for byte and nothing is uploaded', async () => {
    const raw = legacy([profile('a'), { alien: true }], 6);
    mem[SEARCH_PROFILES_STORAGE_KEY] = raw;
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(mem[SEARCH_PROFILES_STORAGE_KEY]).toBe(raw);
    expect(mockBackend.creates).toEqual([]);
  });

  it('a payload holding an unrepresentable profile is left untouched and nothing is uploaded', async () => {
    const raw = legacy([profile('a'), { id: 'junk' }]);
    mem[SEARCH_PROFILES_STORAGE_KEY] = raw;
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(mem[SEARCH_PROFILES_STORAGE_KEY]).toBe(raw);
    expect(mockBackend.creates).toEqual([]);
  });

  it('an old-version payload is migrated through the existing migrate before upload', async () => {
    const old = profile('old', 'Old', { strategyParams: undefined });
    const { scanOverrides: _o, ...rest } = old; void _o;
    mem[SEARCH_PROFILES_STORAGE_KEY] = JSON.stringify({
      version: 3, state: { profiles: [{ ...rest, scanOverrides: { rr_bullish_target_pct: 0.2, foo: 1 } }] },
    });
    const useStore = freshStore();
    await useStore.getState().syncFromBackend();
    expect(useStore.getState().profiles[0].scanOverrides).toEqual({ foo: 1 });
    // The notice the old persist() migration raised is kept.
    expect(useStore.getState().legacyTargetPctDropped).toBe(true);
    expect(useStore.getState().profiles[0].id).toBe('old');
  });
});
