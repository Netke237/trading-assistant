import { act, renderHook } from '@testing-library/react';
import type { IChartApi, ISeriesApi, MouseEventParams, Time } from 'lightweight-charts';
import { useChartDrawings } from './useChartDrawings';
import { buildFutureSlots, utcWallToUnix } from './futureTime';
import { useDrawingStore } from '@/lib/drawingStore';
import type { Interval } from '@/lib/chartStore';
import type { PreviewPrimitive } from '@/lib/chartPrimitives/PreviewPrimitive';

interface MockChartEnv {
  chartApi: IChartApi;
  mainSeries: ISeriesApi<'Candlestick'>;
  click: (param: Partial<MouseEventParams<Time>>) => void;
  crosshairMove: (param: Partial<MouseEventParams<Time>>) => void;
  getRightOffset: () => number;
  applyOptionsSpy: jest.Mock;
  getPreview: () => PreviewPrimitive | null;
}

function createMockChartEnv(
  candleTimes: number[],
  initialRightOffset = 5,
): MockChartEnv {
  let clickCb: ((p: MouseEventParams<Time>) => void) | null = null;
  let crosshairCb: ((p: MouseEventParams<Time>) => void) | null = null;
  let rightOffset = initialRightOffset;
  let attachedPreview: PreviewPrimitive | null = null;

  const el = document.createElement('div');
  el.getBoundingClientRect = () =>
    ({ left: 0, top: 0, width: 800, height: 400, right: 800, bottom: 400, x: 0, y: 0, toJSON: () => {} }) as DOMRect;

  const applyOptionsSpy = jest.fn((opts: { rightOffset?: number }) => {
    if (opts.rightOffset !== undefined) rightOffset = opts.rightOffset;
  });

  // Historical bars live at x = index * 10 (indices 0..candleTimes.length-1).
  // Future space starts at logical >= candleTimes.length (x >= candleTimes.length * 10).
  const timeScale = {
    timeToCoordinate: jest.fn((t: Time) => {
      const idx = candleTimes.indexOf(t as unknown as number);
      return idx >= 0 ? idx * 10 : null;
    }),
    coordinateToTime: jest.fn((x: number) => {
      const idx = Math.round(x / 10);
      if (idx >= 0 && idx < candleTimes.length) return candleTimes[idx] as unknown as Time;
      return null;
    }),
    logicalToCoordinate: jest.fn((logical: number) => logical * 10),
    coordinateToLogical: jest.fn((x: number) => Math.round(x / 10)),
    options: jest.fn(() => ({ rightOffset })),
    applyOptions: applyOptionsSpy,
  };

  const chartApi = {
    chartElement: () => el,
    timeScale: () => timeScale,
    applyOptions: jest.fn(),
    subscribeClick: jest.fn((cb: (p: MouseEventParams<Time>) => void) => { clickCb = cb; }),
    unsubscribeClick: jest.fn((cb: (p: MouseEventParams<Time>) => void) => { if (clickCb === cb) clickCb = null; }),
    subscribeCrosshairMove: jest.fn((cb: (p: MouseEventParams<Time>) => void) => { crosshairCb = cb; }),
    unsubscribeCrosshairMove: jest.fn((cb: (p: MouseEventParams<Time>) => void) => { if (crosshairCb === cb) crosshairCb = null; }),
  } as unknown as IChartApi;

  const mainSeries = {
    coordinateToPrice: jest.fn((y: number) => 100 + (300 - y)),
    priceToCoordinate: jest.fn((p: number) => 300 - (p - 100)),
    attachPrimitive: jest.fn((prim: PreviewPrimitive) => { attachedPreview = prim; }),
    detachPrimitive: jest.fn((prim: PreviewPrimitive) => { if (attachedPreview === prim) attachedPreview = null; }),
  } as unknown as ISeriesApi<'Candlestick'>;

  return {
    chartApi,
    mainSeries,
    click: (param) => clickCb?.(param as MouseEventParams<Time>),
    crosshairMove: (param) => crosshairCb?.(param as MouseEventParams<Time>),
    getRightOffset: () => rightOffset,
    applyOptionsSpy,
    getPreview: () => attachedPreview,
  };
}

describe('useChartDrawings (D2 future placement, stable toX, rightOffset)', () => {
  const day0 = utcWallToUnix(2026, 12, 16, 0, 0); // Wed
  const day1 = utcWallToUnix(2026, 12, 17, 0, 0); // Thu
  const day2 = utcWallToUnix(2026, 12, 18, 0, 0); // Fri (last candle)
  const baseCandles = [day0, day1, day2];
  const futureSlots = buildFutureSlots(day2, '1D');

  beforeEach(() => {
    useDrawingStore.setState({ drawings: [] });
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response),
    );
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it.each(['hline', 'arrow_up', 'arrow_down'] as const)(
    'places single-point tool %s in empty future area without epoch 0',
    (tool) => {
      const env = createMockChartEnv(baseCandles);
      const { result } = renderHook(() =>
        useChartDrawings({
          chartApi: env.chartApi,
          mainSeries: env.mainSeries,
          symbol: 'SPY',
          interval: '1D',
          candleTimes: baseCandles,
          onToolPopover: jest.fn(),
        }),
      );

      act(() => { result.current.setDrawingTool(tool); });
      act(() => {
        // Logical index = 4 (1 slot past last bar index 2 -> futureSlots[1])
        env.click({ point: { x: 40, y: 200 } as never, time: undefined });
      });

      const created = useDrawingStore.getState().drawings;
      expect(created).toHaveLength(1);
      expect(created[0].kind).toBe(tool);
      expect(created[0].points[0].time).toBe(futureSlots[1]);
      expect(created[0].points[0].time).not.toBe(0);
    },
  );

  it('places text drawing in empty future area without epoch 0', () => {
    const env = createMockChartEnv(baseCandles);
    const { result } = renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    act(() => { result.current.setDrawingTool('text'); });
    act(() => {
      env.click({ point: { x: 30, y: 200 } as never, time: undefined });
    });

    expect(result.current.textDraft).toEqual({ time: futureSlots[0], price: 200 });
    act(() => { result.current.saveTextDraft('Future note'); });

    const created = useDrawingStore.getState().drawings;
    expect(created).toHaveLength(1);
    expect(created[0].kind).toBe('text');
    expect(created[0].points[0].time).toBe(futureSlots[0]);
    expect(created[0].text).toBe('Future note');
  });

  it.each(['trendline', 'rect', 'arrow', 'circle'] as const)(
    'places 2-point tool %s in empty future area',
    (tool) => {
      const env = createMockChartEnv(baseCandles);
      const { result } = renderHook(() =>
        useChartDrawings({
          chartApi: env.chartApi,
          mainSeries: env.mainSeries,
          symbol: 'SPY',
          interval: '1D',
          candleTimes: baseCandles,
          onToolPopover: jest.fn(),
        }),
      );

      act(() => { result.current.setDrawingTool(tool); });
      act(() => {
        env.click({ point: { x: 30, y: 200 } as never, time: undefined });
        env.click({ point: { x: 50, y: 180 } as never, time: undefined });
      });

      const created = useDrawingStore.getState().drawings;
      expect(created).toHaveLength(1);
      expect(created[0].kind).toBe(tool);
      expect(created[0].points.map((p) => p.time)).toEqual([futureSlots[0], futureSlots[2]]);
    },
  );

  it('commits a future-placed path when switching back to cursor', () => {
    const env = createMockChartEnv(baseCandles);
    const { result } = renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    act(() => { result.current.setDrawingTool('path'); });
    act(() => {
      env.click({ point: { x: 30, y: 200 } as never, time: undefined });
      env.click({ point: { x: 40, y: 190 } as never, time: undefined });
    });
    act(() => { result.current.setDrawingTool('cursor'); });

    const created = useDrawingStore.getState().drawings;
    expect(created).toHaveLength(1);
    expect(created[0].kind).toBe('path');
    expect(created[0].points.map((p) => p.time)).toEqual([futureSlots[0], futureSlots[1]]);
  });

  it('snaps drawing placement and crosshair preview cursor to the reach cap', () => {
    const env = createMockChartEnv(baseCandles);
    const lastFutureLogical = baseCandles.length + futureSlots.length - 1;
    const lastFutureX = lastFutureLogical * 10;

    const { result } = renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    act(() => { result.current.setDrawingTool('trendline'); });
    act(() => {
      // Click point 1 far past the cap
      env.click({ point: { x: lastFutureX + 5000, y: 200 } as never, time: undefined });
    });
    expect(env.getPreview()?.state.origin?.x).toBe(lastFutureX);

    act(() => {
      env.crosshairMove({ point: { x: lastFutureX + 9999, y: 150 } as never, time: undefined });
    });
    expect(env.getPreview()?.state.cursor).toEqual({ x: lastFutureX, y: 150 });

    act(() => {
      env.click({ point: { x: lastFutureX + 9999, y: 150 } as never, time: undefined });
    });
    const created = useDrawingStore.getState().drawings;
    expect(created).toHaveLength(1);
    expect(created[0].points.map((p) => p.time)).toEqual([
      futureSlots[futureSlots.length - 1],
      futureSlots[futureSlots.length - 1],
    ]);
  });

  it('skips drawing placement when time cannot be resolved (empty candleTimes)', () => {
    const env = createMockChartEnv([]);
    const { result } = renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: [],
        onToolPopover: jest.fn(),
      }),
    );

    act(() => { result.current.setDrawingTool('hline'); });
    act(() => {
      env.click({ point: { x: 40, y: 200 } as never, time: undefined });
    });

    expect(useDrawingStore.getState().drawings).toHaveLength(0);
  });

  it('keeps existing param.time handling for alert and buy tools', () => {
    const env = createMockChartEnv(baseCandles);
    const onToolPopover = jest.fn();
    const { result } = renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover,
      }),
    );

    act(() => { result.current.setDrawingTool('alert'); });
    act(() => { env.click({ point: { x: 40, y: 200 } as never, time: undefined }); });
    expect(onToolPopover).toHaveBeenCalledWith({ kind: 'alert', price: 200, time: 0 });

    act(() => { result.current.setDrawingTool('buy'); });
    act(() => { env.click({ point: { x: 40, y: 200 } as never, time: undefined }); });
    expect(onToolPopover).toHaveBeenCalledWith({ kind: 'buy', price: 200, time: 0 });
  });

  it('applies rightOffset 20 only while a drawing tool is active and restores saved offset', () => {
    const env = createMockChartEnv(baseCandles, 5);
    const { result, unmount } = renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    expect(env.getRightOffset()).toBe(5);
    act(() => { result.current.setDrawingTool('trendline'); });
    expect(env.getRightOffset()).toBe(20);
    // Must never set fixRightEdge
    for (const [opts] of env.applyOptionsSpy.mock.calls) {
      expect(opts).not.toHaveProperty('fixRightEdge');
    }

    // Switching to another drawing tool keeps rightOffset at 20 without overwriting saved 5
    act(() => { result.current.setDrawingTool('rect'); });
    expect(env.getRightOffset()).toBe(20);

    // Switching back to cursor restores original saved offset 5
    act(() => { result.current.setDrawingTool('cursor'); });
    expect(env.getRightOffset()).toBe(5);

    // Unmounting while a drawing tool is active restores saved offset 5
    act(() => { result.current.setDrawingTool('circle'); });
    expect(env.getRightOffset()).toBe(20);
    unmount();
    expect(env.getRightOffset()).toBe(5);
  });

  it('keeps toX function identity stable across candleTimes updates while delegating to latest data', () => {
    const env = createMockChartEnv(baseCandles);
    const { result, rerender } = renderHook(
      ({ times, iv }: { times: number[]; iv: Interval }) =>
        useChartDrawings({
          chartApi: env.chartApi,
          mainSeries: env.mainSeries,
          symbol: 'SPY',
          interval: iv,
          candleTimes: times,
          onToolPopover: jest.fn(),
        }),
      { initialProps: { times: baseCandles, iv: '1D' as Interval } },
    );

    const initialToX = result.current.toX;
    // Before new bar arrives, futureSlots[0] maps to logical index 3 (x=30)
    expect(initialToX(futureSlots[0])).toBe(30);

    const nextDay = futureSlots[0];
    const nextSlots = buildFutureSlots(nextDay, '1D');
    const expandedCandles = [...baseCandles, nextDay];
    rerender({ times: expandedCandles, iv: '1D' });

    expect(result.current.toX).toBe(initialToX);
    // nextSlots[0] is now logical index 4 (x=40)
    expect(result.current.toX(nextSlots[0])).toBe(40);
  });
});
