import {
  defaultPaneRatios,
  migrateChartStore,
  normalizePaneRatios,
  sanitizePaneLayoutsByCount,
  useChartStore,
} from '@/lib/chartStore';

describe('chartStore — migrate (T4)', () => {
  it('v0 -> v3 defaults symbolName to symbol, fills all fields, and adds paneLayoutsByCount', () => {
    const result = migrateChartStore({ symbol: 'TSLA' }, 0);
    expect(result.symbolName).toBe('TSLA');
    expect(result.interval).toBe('1D');
    expect(result.chartType).toBe('candle');
    expect(result.activeIndicators.length).toBeGreaterThan(0);
    expect(result.paneLayout).toBeDefined();
    expect(result.paneLayoutsByCount).toEqual({});
  });

  it('v1 -> v3 fills symbolName only if missing, preserving an explicit one and adding paneLayoutsByCount', () => {
    const result = migrateChartStore({ symbol: 'TSLA', symbolName: 'Tesla Inc' }, 1);
    expect(result.symbolName).toBe('Tesla Inc');
    expect(result.paneLayoutsByCount).toEqual({});
  });

  it('v1 -> v3 backfills symbolName from symbol when absent and adds paneLayoutsByCount', () => {
    const result = migrateChartStore({ symbol: 'TSLA' }, 1);
    expect(result.symbolName).toBe('TSLA');
    expect(result.paneLayoutsByCount).toEqual({});
  });

  it('v2 -> v3 adds paneLayoutsByCount: {} while preserving all existing v2 fields', () => {
    const v2 = {
      symbol: 'MSFT',
      symbolName: 'Microsoft',
      interval: '4h' as const,
      chartType: 'bar' as const,
      activeIndicators: [{ id: 'vol', type: 'VOL', params: {}, pane: 'sub' as const, color: '#4a4a6a' }],
      paneLayout: { mainHeightPct: 65, subPanes: [{ id: 'vol', heightPct: 35 }] },
    };
    const result = migrateChartStore(v2, 2);
    expect(result).toEqual({
      ...v2,
      paneLayoutsByCount: {},
    });
  });

  it('v2 -> v3 sanitizes corrupted paneLayoutsByCount entries', () => {
    const result = migrateChartStore(
      {
        symbol: 'NVDA',
        symbolName: 'NVIDIA',
        paneLayoutsByCount: {
          1: [100],
          2: [3, 1],
          3: [50, -10, 60],
          4: [25, 25, 25],
          abc: [50, 50],
          5: [50, NaN, 20, 20, 10],
          6: [50, Infinity, 10, 10, 10, 10],
          7: 'invalid',
        },
      },
      2,
    );
    expect(result.paneLayoutsByCount).toEqual({
      2: [75, 25],
    });
  });

  it('v2 -> v3 resets non-object paneLayoutsByCount to {}', () => {
    expect(migrateChartStore({ symbol: 'AAPL', paneLayoutsByCount: null }, 2).paneLayoutsByCount).toEqual({});
    expect(migrateChartStore({ symbol: 'AAPL', paneLayoutsByCount: [50, 50] }, 2).paneLayoutsByCount).toEqual({});
    expect(migrateChartStore({ symbol: 'AAPL', paneLayoutsByCount: 'bad' }, 2).paneLayoutsByCount).toEqual({});
  });

  it('v3 -> v3 is a passthrough', () => {
    const state = { symbol: 'MSFT', symbolName: 'Microsoft', paneLayoutsByCount: { 2: [70, 30] } };
    expect(migrateChartStore(state, 3)).toEqual(state);
  });
});

describe('chartStore — pane ratio helpers', () => {
  it('defaultPaneRatios returns expected defaults for 1, 2, 3, 4, and 5 panes', () => {
    expect(defaultPaneRatios(0)).toEqual([100]);
    expect(defaultPaneRatios(1)).toEqual([100]);
    expect(defaultPaneRatios(2)).toEqual([72, 28]);
    expect(defaultPaneRatios(3)).toEqual([58, 21, 21]);
    expect(defaultPaneRatios(4)).toEqual([50, 16.7, 16.7, 16.6]);
    expect(defaultPaneRatios(5)).toEqual([50, 12.5, 12.5, 12.5, 12.5]);
    for (const n of [1, 2, 3, 4, 5, 6, 7]) {
      const r = defaultPaneRatios(n);
      expect(r).toHaveLength(n);
      expect(r.every((v) => Number.isFinite(v) && v > 0)).toBe(true);
      expect(r.reduce((a, b) => a + b, 0)).toBeCloseTo(100, 6);
    }
  });

  it('normalizePaneRatios normalizes arbitrary positive weights to sum to 100', () => {
    expect(normalizePaneRatios([3, 1], 2)).toEqual([75, 25]);
    expect(normalizePaneRatios([2, 1, 1], 3)).toEqual([50, 25, 25]);
    expect(normalizePaneRatios([1, 1, 1], 3)).toEqual([33.3, 33.3, 33.4]);
    expect(normalizePaneRatios(undefined, 1)).toEqual([100]);
    expect(normalizePaneRatios([5], 1)).toEqual([100]);
  });

  it('normalizePaneRatios keeps unrounded values if rounding would hit zero', () => {
    const tiny = normalizePaneRatios([0.01, 99.99], 2);
    expect(tiny[0]).toBeCloseTo(0.01, 6);
    expect(tiny[1]).toBeCloseTo(99.99, 6);
    expect(tiny.every((v) => v > 0)).toBe(true);
  });

  it('normalizePaneRatios falls back to defaults for invalid inputs', () => {
    expect(normalizePaneRatios(undefined, 3)).toEqual([58, 21, 21]);
    expect(normalizePaneRatios([70, 30], 3)).toEqual([58, 21, 21]);
    expect(normalizePaneRatios([70, 0, 30], 3)).toEqual([58, 21, 21]);
    expect(normalizePaneRatios([70, -10, 40], 3)).toEqual([58, 21, 21]);
    expect(normalizePaneRatios([70, NaN, 30], 3)).toEqual([58, 21, 21]);
    expect(normalizePaneRatios([70, Infinity, 30], 3)).toEqual([58, 21, 21]);
  });

  it('sanitizePaneLayoutsByCount filters invalid keys and values', () => {
    expect(sanitizePaneLayoutsByCount(null)).toEqual({});
    expect(sanitizePaneLayoutsByCount([])).toEqual({});
    expect(
      sanitizePaneLayoutsByCount({
        '1': [100],
        '2': [6, 4],
        '3': [60, 20, 20],
        '4': [50, 0, 25, 25],
        '2.5': [50, 50],
        'not-a-number': [50, 50],
      }),
    ).toEqual({
      2: [60, 40],
      3: [60, 20, 20],
    });
  });

  it('setPaneRatios stores normalized ratios per pane count >= 2 and ignores count < 2', () => {
    useChartStore.setState({ paneLayoutsByCount: {} });
    const store = useChartStore.getState();

    store.setPaneRatios(1, [100]);
    expect(useChartStore.getState().paneLayoutsByCount).toEqual({});

    store.setPaneRatios(2.5, [50, 50]);
    expect(useChartStore.getState().paneLayoutsByCount).toEqual({});

    const prevRef = useChartStore.getState().paneLayoutsByCount;
    store.setPaneRatios(2, [3, 1]);
    const after2 = useChartStore.getState().paneLayoutsByCount;
    expect(after2).not.toBe(prevRef);
    expect(after2).toEqual({ 2: [75, 25] });

    store.setPaneRatios(3, [50, 25, 25]);
    expect(useChartStore.getState().paneLayoutsByCount).toEqual({
      2: [75, 25],
      3: [50, 25, 25],
    });

    // Updating 3-pane keeps 2-pane untouched
    store.setPaneRatios(3, [6, 2, 2]);
    expect(useChartStore.getState().paneLayoutsByCount).toEqual({
      2: [75, 25],
      3: [60, 20, 20],
    });
  });
});
