/**
 * CHART-LEVELS-ATR T2: the persisted Levels store (decisions D7, D8, D14, D15 of
 * docs/superpowers/plans/2026-12-09-chart-levels-atr-targets-plan.md).
 *
 * Each test loads a fresh copy of the module (jest.isolateModules) so the
 * module-level "writes refused after a failed read" flag starts clear.
 */
type StoreModule = typeof import('@/lib/levelsStore');

const KEY = 'bamendjou:levels';

function load(): StoreModule {
  let mod: StoreModule | undefined;
  jest.isolateModules(() => {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    mod = require('@/lib/levelsStore');
  });
  return mod!;
}

function stored(): { state: Record<string, unknown>; version: number } | null {
  const raw = localStorage.getItem(KEY);
  return raw === null ? null : JSON.parse(raw);
}

function seed(state: unknown, version = 1) {
  localStorage.setItem(KEY, JSON.stringify({ state, version }));
}

async function hydrated(): Promise<StoreModule> {
  const mod = load();
  await mod.useLevelsStore.persist.rehydrate();
  return mod;
}

beforeEach(() => {
  localStorage.clear();
  jest.restoreAllMocks();
});

describe('levelsStore: validation on load (D14)', () => {
  const dirty = {
    levelsVisible: true,
    settings: { pivotSide: 5, clusterAtr: 'x', windowAtr: -1 },
    savedTargets: {
      aapl: [190.5, NaN, 0, -3, 'abc', 200.123, null],
      'BRK.B': [400],
      '^spx': [5000],
      'not a ticker!': [10],
      '': [10],
      TSLA: 'oops',
      MSFT: [Infinity],
    },
    lines: [{ symbol: 'AAPL', multiple: 2, anchor: 'close' }],
  };
  const expectedTargets = { AAPL: [190.5, 200.12], 'BRK.B': [400], '^SPX': [5000] };

  it('migrate drops bad entries and keys', () => {
    const { migrateLevels } = load();
    const out = migrateLevels(dirty, 0);
    expect(out.savedTargets).toEqual(expectedTargets);
    expect(out.levelsVisible).toBe(true);
    expect(out.settings).toEqual({ ...load().DEFAULT_LEVEL_SETTINGS, pivotSide: 5 });
    expect('lines' in out).toBe(false);
  });

  it('merge drops bad entries and keys', () => {
    const { mergeLevels, useLevelsStore } = load();
    const out = mergeLevels(dirty, useLevelsStore.getState());
    expect(out.savedTargets).toEqual(expectedTargets);
    expect(out.lines).toEqual([]);
  });

  it('a stored value at the CURRENT version is cleaned too (migrate is not called then)', async () => {
    seed(dirty, 1);
    const { useLevelsStore } = await hydrated();
    expect(useLevelsStore.getState().savedTargets).toEqual(expectedTargets);
    expect(useLevelsStore.getState().lines).toEqual([]);
    expect(useLevelsStore.getState().levelsVisible).toBe(true);
  });

  it('an older stored version goes through migrate and is cleaned', async () => {
    seed(dirty, 0);
    const { useLevelsStore } = await hydrated();
    expect(useLevelsStore.getState().savedTargets).toEqual(expectedTargets);
  });

  it('caps a stored file: 4 prices per symbol, 40 newest symbols', () => {
    const { mergeLevels, useLevelsStore } = load();
    const many: Record<string, number[]> = {};
    for (let i = 0; i < 45; i++) many[`S${i}`] = [10 + i];
    many.S44 = [1, 2, 3, 4, 5, 6];
    const out = mergeLevels({ savedTargets: many }, useLevelsStore.getState());
    const keys = Object.keys(out.savedTargets);
    expect(keys).toHaveLength(40);
    expect(keys[0]).toBe('S5');
    expect(out.savedTargets.S44).toEqual([1, 2, 3, 4]);
  });
});

describe('levelsStore: hydration guard (D15)', () => {
  it('every action is ignored before hydration', () => {
    seed({ levelsVisible: false, settings: {}, savedTargets: { AAPL: [190] } });
    const { useLevelsStore } = load();
    const s = useLevelsStore.getState();
    expect(s.hydrated).toBe(false);
    s.toggleLevels();
    expect(s.addSavedTarget('MSFT', 300)).toBe(false);
    s.removeSavedTarget('AAPL', 190);
    expect(s.addLine('AAPL', 2, 'close')).toBe(false);
    s.removeLine('x');
    s.clearLines();
    s.setSettings({ pivotSide: 7 });
    const after = useLevelsStore.getState();
    expect(after.levelsVisible).toBe(false);
    expect(after.savedTargets).toEqual({});
    expect(after.lines).toEqual([]);
    expect(after.settings.pivotSide).toBe(5);
    // Nothing was written over the stored targets.
    expect(stored()!.state.savedTargets).toEqual({ AAPL: [190] });
  });

  it('stored targets survive a toggle made right after startup', async () => {
    seed({ levelsVisible: false, settings: {}, savedTargets: { AAPL: [190, 210] } });
    const { useLevelsStore } = load();
    // A component can act before StoreHydration's effect has run the read:
    // ignored, so the defaults are not written over the stored targets.
    useLevelsStore.getState().toggleLevels();
    expect(stored()!.state.savedTargets).toEqual({ AAPL: [190, 210] });
    await useLevelsStore.persist.rehydrate();
    useLevelsStore.getState().toggleLevels(); // after: applied
    expect(useLevelsStore.getState().levelsVisible).toBe(true);
    expect(stored()!.state.savedTargets).toEqual({ AAPL: [190, 210] });
    expect(stored()!.state.levelsVisible).toBe(true);
  });

  it('hydrated is true after a throwing read, and setItem is refused afterwards', async () => {
    seed({ levelsVisible: false, settings: {}, savedTargets: { AAPL: [190] } });
    const before = localStorage.getItem(KEY);
    const getSpy = jest.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('SecurityError');
    });
    const { useLevelsStore } = await hydrated();
    getSpy.mockRestore();
    expect(useLevelsStore.getState().hydrated).toBe(true);
    useLevelsStore.getState().toggleLevels();
    useLevelsStore.getState().addSavedTarget('MSFT', 300);
    expect(useLevelsStore.getState().levelsVisible).toBe(true);
    expect(localStorage.getItem(KEY)).toBe(before);
  });

  it('a stored value that is not valid JSON also blocks writes for the session', async () => {
    localStorage.setItem(KEY, '{not json');
    const { useLevelsStore } = await hydrated();
    expect(useLevelsStore.getState().hydrated).toBe(true);
    useLevelsStore.getState().addSavedTarget('MSFT', 300);
    expect(localStorage.getItem(KEY)).toBe('{not json');
  });

  it('with nothing stored, hydration ends with defaults and writes work', async () => {
    const { useLevelsStore } = await hydrated();
    expect(useLevelsStore.getState().hydrated).toBe(true);
    expect(useLevelsStore.getState().addSavedTarget('msft', 300)).toBe(true);
    expect(stored()!.state.savedTargets).toEqual({ MSFT: [300] });
    expect('hydrated' in stored()!.state).toBe(false);
  });
});

describe('levelsStore: targets, lines and caps (D7, D8, D14)', () => {
  it('upper-cases the symbol, rounds to 0.01 and rejects junk', async () => {
    const { useLevelsStore } = await hydrated();
    const s = useLevelsStore.getState();
    expect(s.addSavedTarget('brk.b', 401.237)).toBe(true);
    expect(s.addSavedTarget('not a ticker', 10)).toBe(false);
    expect(s.addSavedTarget('AAPL', NaN)).toBe(false);
    expect(s.addSavedTarget('AAPL', 0)).toBe(false);
    expect(s.addSavedTarget('AAPL', -5)).toBe(false);
    expect(useLevelsStore.getState().savedTargets).toEqual({ 'BRK.B': [401.24] });
  });

  it('multiple-based lines are never stored', async () => {
    const { useLevelsStore } = await hydrated();
    expect(useLevelsStore.getState().addLine('aapl', 2, 'close')).toBe(true);
    expect(useLevelsStore.getState().lines).toEqual([
      expect.objectContaining({ symbol: 'AAPL', multiple: 2, anchor: 'close' }),
    ]);
    useLevelsStore.getState().toggleLevels();
    expect('lines' in stored()!.state).toBe(false);
    expect(JSON.stringify(stored())).not.toContain('multiple');
  });

  it('rejects a bad multiple', async () => {
    const { useLevelsStore } = await hydrated();
    const s = useLevelsStore.getState();
    expect(s.addLine('AAPL', 0, 'close')).toBe(false);
    expect(s.addLine('AAPL', 21, 'close')).toBe(false);
    expect(s.addLine('AAPL', NaN, 'close')).toBe(false);
    expect(useLevelsStore.getState().lines).toEqual([]);
  });

  it('caps 4 entries per symbol, saved prices and multiples counted together', async () => {
    const { useLevelsStore } = await hydrated();
    const s = useLevelsStore.getState();
    expect(s.addSavedTarget('AAPL', 190)).toBe(true);
    expect(s.addSavedTarget('AAPL', 200)).toBe(true);
    expect(s.addLine('AAPL', 1, 'close')).toBe(true);
    expect(s.addLine('AAPL', 2, 'close')).toBe(true);
    expect(s.addSavedTarget('AAPL', 210)).toBe(false);
    expect(s.addLine('AAPL', 3, 'close')).toBe(false);
    expect(useLevelsStore.getState().savedTargets.AAPL).toEqual([190, 200]);
    expect(useLevelsStore.getState().lines).toHaveLength(2);
    // Removing a line frees a slot.
    s.removeLine(useLevelsStore.getState().lines[0].id);
    expect(s.addSavedTarget('AAPL', 210)).toBe(true);
  });

  it('caps 4 saved prices alone', async () => {
    const { useLevelsStore } = await hydrated();
    const s = useLevelsStore.getState();
    for (const p of [1, 2, 3, 4]) expect(s.addSavedTarget('AAPL', p)).toBe(true);
    expect(s.addSavedTarget('AAPL', 5)).toBe(false);
    expect(useLevelsStore.getState().savedTargets.AAPL).toEqual([1, 2, 3, 4]);
  });

  it('keeps at most 40 symbols, dropping the oldest', async () => {
    const { useLevelsStore } = await hydrated();
    const s = useLevelsStore.getState();
    for (let i = 0; i < 40; i++) expect(s.addSavedTarget(`S${i}`, 10)).toBe(true);
    expect(s.addSavedTarget('NEW', 10)).toBe(true);
    const keys = Object.keys(useLevelsStore.getState().savedTargets);
    expect(keys).toHaveLength(40);
    expect(keys).not.toContain('S0');
    expect(keys[keys.length - 1]).toBe('NEW');
    expect(Object.keys(stored()!.state.savedTargets as object)).toHaveLength(40);
  });

  it('removes a saved price, and the symbol when it was the last one', async () => {
    const { useLevelsStore } = await hydrated();
    const s = useLevelsStore.getState();
    s.addSavedTarget('AAPL', 190);
    s.addSavedTarget('AAPL', 200);
    s.removeSavedTarget('aapl', 190);
    expect(useLevelsStore.getState().savedTargets).toEqual({ AAPL: [200] });
    s.removeSavedTarget('AAPL', 200);
    expect(useLevelsStore.getState().savedTargets).toEqual({});
  });

  it('clearLines removes every multiple-based line (symbol change)', async () => {
    const { useLevelsStore } = await hydrated();
    const s = useLevelsStore.getState();
    s.addLine('AAPL', 1, 'close');
    s.addLine('AAPL', 2, 'entry');
    s.clearLines();
    expect(useLevelsStore.getState().lines).toEqual([]);
  });

  it('setSettings keeps valid numbers only and persists them', async () => {
    const { useLevelsStore, DEFAULT_LEVEL_SETTINGS } = await hydrated();
    useLevelsStore.getState().setSettings({ pivotSide: 7, clusterAtr: NaN, windowAtr: -2 });
    expect(useLevelsStore.getState().settings).toEqual({ ...DEFAULT_LEVEL_SETTINGS, pivotSide: 7 });
    expect((stored()!.state.settings as { pivotSide: number }).pivotSide).toBe(7);
  });
});
