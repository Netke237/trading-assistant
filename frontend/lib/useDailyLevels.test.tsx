import { renderHook, waitFor, act } from '@testing-library/react';
import { api } from '@/lib/api';
import * as chartLevels from './chartLevels';
import type { Candle } from './indicators';
import { DEFAULT_LEVEL_SETTINGS, useLevelsStore } from './levelsStore';
import { useDailyLevels, __resetDailyLevelsCache } from './useDailyLevels';

jest.mock('@/lib/api', () => ({
  api: { getCandlesWithMeta: jest.fn() },
}));

const getMeta = api.getCandlesWithMeta as jest.Mock;

function addDays(date: string, n: number): string {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

const TODAY = '2026-12-10';

/**
 * 60 completed daily bars ending yesterday (ET): closes swing 100 +/- 5 on a
 * 12-bar cycle, high = close + 1, low = close - 1. Peaks (high 106) and troughs
 * (low 94) repeat exactly, so there is one zone near 106 and one near 94.
 */
function swingBars(n = 60, scale = 1): Candle[] {
  const out: Candle[] = [];
  for (let i = 0; i < n; i++) {
    const c = (100 + 5 * Math.sin((2 * Math.PI * i) / 12 + Math.PI / 2)) * scale;
    out.push({
      time: addDays(TODAY, i - n),
      open: c, high: c + 1 * scale, low: c - 1 * scale, close: c, volume: 1000,
    });
  }
  return out;
}

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

beforeEach(() => {
  jest.spyOn(chartLevels, 'todayEtString').mockReturnValue(TODAY);
  useLevelsStore.setState({ settings: { ...DEFAULT_LEVEL_SETTINGS } });
  __resetDailyLevelsCache();
  getMeta.mockReset();
});

afterEach(() => {
  jest.restoreAllMocks();
});

describe('useDailyLevels', () => {
  it('returns zones, shown zones, ATR and last daily close for good data', async () => {
    const bars = swingBars();
    getMeta.mockResolvedValue({ candles: bars, adjusted: false });
    const { result } = renderHook(() => useDailyLevels('AAPL', 100, 'AAPL'));
    await waitFor(() => expect(result.current.status).toBe('ok'));
    const r = result.current;
    if (r.status !== 'ok') throw new Error('not ok');
    expect(r.lastDailyClose).toBe(bars[bars.length - 1].close);
    expect(r.atr).toBeGreaterThan(0);
    expect(r.zones.length).toBeGreaterThanOrEqual(2);
    expect(r.zones.some(z => z.side === 'R' && z.low > 100)).toBe(true);
    expect(r.zones.some(z => z.side === 'S' && z.high < 100)).toBe(true);
    expect(r.shown.length).toBeGreaterThan(0);
    expect(r.hiddenCount).toBe(r.zones.length - r.shown.length);
  });

  it('fetches once per symbol and reuses the cache on rerender and remount', async () => {
    getMeta.mockResolvedValue({ candles: swingBars(), adjusted: false });
    const first = renderHook(({ p }) => useDailyLevels('AAPL', p, 'AAPL'), { initialProps: { p: 100 } });
    await waitFor(() => expect(first.result.current.status).toBe('ok'));
    first.rerender({ p: 101 });
    first.rerender({ p: 99 });
    first.unmount();
    const second = renderHook(() => useDailyLevels('AAPL', 100, 'AAPL'));
    expect(second.result.current.status).toBe('ok');
    expect(getMeta).toHaveBeenCalledTimes(1);
  });

  it('two mounts while a fetch is in flight share one request', async () => {
    const d = deferred<{ candles: Candle[]; adjusted: boolean }>();
    getMeta.mockReturnValue(d.promise);
    const a = renderHook(() => useDailyLevels('AAPL', 100, 'AAPL'));
    const b = renderHook(() => useDailyLevels('AAPL', 100, 'AAPL'));
    await act(async () => { d.resolve({ candles: swingBars(), adjusted: false }); });
    await waitFor(() => expect(a.result.current.status).toBe('ok'));
    await waitFor(() => expect(b.result.current.status).toBe('ok'));
    expect(getMeta).toHaveBeenCalledTimes(1);
  });

  it('is loading (unavailable, no numbers) while the fetch is in flight', () => {
    getMeta.mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => useDailyLevels('AAPL', 100, 'AAPL'));
    expect(result.current).toEqual({ status: 'unavailable', reason: 'loading' });
  });

  it('symbol mismatch when the chart candles belong to another symbol', async () => {
    const d = deferred<{ candles: Candle[]; adjusted: boolean }>();
    getMeta.mockReturnValue(d.promise);
    const { result } = renderHook(() => useDailyLevels('AAPL', 100, 'MSFT'));
    await waitFor(() => expect(getMeta).toHaveBeenCalled());
    await act(async () => { d.resolve({ candles: swingBars(), adjusted: false }); });
    expect(result.current).toEqual({ status: 'unavailable', reason: 'symbol mismatch' });
  });

  it('symbol mismatch when the chart has no candle tag yet', async () => {
    const d = deferred<{ candles: Candle[]; adjusted: boolean }>();
    getMeta.mockReturnValue(d.promise);
    const { result } = renderHook(() => useDailyLevels('AAPL', 100, null));
    await act(async () => { d.resolve({ candles: swingBars(), adjusted: false }); });
    expect(result.current).toEqual({ status: 'unavailable', reason: 'symbol mismatch' });
  });

  it('never shows a stale response for the old symbol after a symbol change', async () => {
    const aapl = deferred<{ candles: Candle[]; adjusted: boolean }>();
    const msft = deferred<{ candles: Candle[]; adjusted: boolean }>();
    getMeta.mockImplementation((s: string) => (s === 'AAPL' ? aapl.promise : msft.promise));
    const { result, rerender } = renderHook(
      ({ sym, p }) => useDailyLevels(sym, p, sym),
      { initialProps: { sym: 'AAPL', p: 100 } },
    );
    rerender({ sym: 'MSFT', p: 400 });
    // The old symbol's data arrives after the switch: it must not be used for MSFT.
    await act(async () => { aapl.resolve({ candles: swingBars(), adjusted: false }); });
    expect(result.current).toEqual({ status: 'unavailable', reason: 'loading' });
    await act(async () => { msft.resolve({ candles: swingBars(60, 4), adjusted: false }); });
    await waitFor(() => expect(result.current.status).toBe('ok'));
    const r = result.current;
    if (r.status !== 'ok') throw new Error('not ok');
    expect(r.lastDailyClose).toBeCloseTo(swingBars(60, 4)[59].close, 6);
  });

  it('adjusted data (header true) is unavailable', async () => {
    getMeta.mockResolvedValue({ candles: swingBars(), adjusted: true });
    const { result } = renderHook(() => useDailyLevels('AAPL', 100, 'AAPL'));
    await waitFor(() => expect(result.current).toEqual({ status: 'unavailable', reason: 'adjusted data' }));
  });

  it('missing adjusted header is unavailable (adjustment unknown)', async () => {
    getMeta.mockResolvedValue({ candles: swingBars(), adjusted: null });
    const { result } = renderHook(() => useDailyLevels('AAPL', 100, 'AAPL'));
    await waitFor(() => expect(result.current).toEqual({ status: 'unavailable', reason: 'adjustment unknown' }));
  });

  it('too few completed bars (today\'s bar does not count)', async () => {
    const bars = swingBars(10);
    bars.push({ ...bars[9], time: TODAY });
    getMeta.mockResolvedValue({ candles: bars, adjusted: false });
    const { result } = renderHook(() => useDailyLevels('AAPL', 100, 'AAPL'));
    await waitFor(() => expect(result.current).toEqual({ status: 'unavailable', reason: 'too few bars' }));
  });

  it('null ATR (11-14 bars) is unavailable', async () => {
    getMeta.mockResolvedValue({ candles: swingBars(12), adjusted: false });
    const { result } = renderHook(() => useDailyLevels('AAPL', 100, 'AAPL'));
    await waitFor(() => expect(result.current).toEqual({ status: 'unavailable', reason: 'no ATR' }));
  });

  it('price scale mismatch when the live price is more than 25% from the last daily close', async () => {
    getMeta.mockResolvedValue({ candles: swingBars(), adjusted: false });
    const { result } = renderHook(() => useDailyLevels('AAPL', 210, 'AAPL'));
    await waitFor(() => expect(result.current).toEqual({ status: 'unavailable', reason: 'price scale mismatch' }));
  });

  it('no live price is unavailable', async () => {
    const d = deferred<{ candles: Candle[]; adjusted: boolean }>();
    getMeta.mockReturnValue(d.promise);
    const { result } = renderHook(() => useDailyLevels('AAPL', null, 'AAPL'));
    await waitFor(() => expect(getMeta).toHaveBeenCalled());
    await act(async () => { d.resolve({ candles: swingBars(), adjusted: false }); });
    await waitFor(() => expect(result.current).toEqual({ status: 'unavailable', reason: 'no live price' }));
  });

  it('scale break inside the daily series (unadjusted 2:1 split)', async () => {
    const bars = swingBars().map((b, i) =>
      i < 30 ? { ...b, open: b.open * 2, high: b.high * 2, low: b.low * 2, close: b.close * 2 } : b);
    getMeta.mockResolvedValue({ candles: bars, adjusted: false });
    const { result } = renderHook(() => useDailyLevels('AAPL', 100, 'AAPL'));
    await waitFor(() => expect(result.current).toEqual({ status: 'unavailable', reason: 'scale break' }));
  });

  it('fetch error is unavailable and is retried on the next mount', async () => {
    getMeta.mockRejectedValueOnce(new Error('API /api/candles/AAPL -> 500'));
    const first = renderHook(() => useDailyLevels('AAPL', 100, 'AAPL'));
    await waitFor(() => expect(first.result.current).toEqual({ status: 'unavailable', reason: 'fetch error' }));
    first.unmount();
    getMeta.mockResolvedValueOnce({ candles: swingBars(), adjusted: false });
    const second = renderHook(() => useDailyLevels('AAPL', 100, 'AAPL'));
    await waitFor(() => expect(second.result.current.status).toBe('ok'));
    expect(getMeta).toHaveBeenCalledTimes(2);
  });

  it('uses the store settings for the display window', async () => {
    useLevelsStore.setState({ settings: { ...DEFAULT_LEVEL_SETTINGS, windowAtr: 0.5 } });
    getMeta.mockResolvedValue({ candles: swingBars(), adjusted: false });
    const { result } = renderHook(() => useDailyLevels('AAPL', 100, 'AAPL'));
    await waitFor(() => expect(result.current.status).toBe('ok'));
    const r = result.current;
    if (r.status !== 'ok') throw new Error('not ok');
    expect(r.zones.length).toBeGreaterThan(0);
    expect(r.shown).toEqual([]);
    expect(r.hiddenCount).toBe(r.zones.length);
    expect(r.zones.every(z => !z.drawn)).toBe(true);
  });

  it('upper-cases the symbol for the fetch', async () => {
    getMeta.mockResolvedValue({ candles: swingBars(), adjusted: false });
    const { result } = renderHook(() => useDailyLevels('aapl', 100, 'aapl'));
    await waitFor(() => expect(result.current.status).toBe('ok'));
    expect(getMeta).toHaveBeenCalledWith('AAPL');
  });
});
