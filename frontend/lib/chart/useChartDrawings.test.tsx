import { act, renderHook } from '@testing-library/react';
import type { IChartApi, ISeriesApi, MouseEventParams, Time } from 'lightweight-charts';
import { useChartDrawings } from './useChartDrawings';
import { channelExtendsRight, channelText } from './channel';
import { buildFutureSlots, nyWallToUnix, timeToLogical, utcWallToUnix } from './futureTime';
import { useDrawingStore } from '@/lib/drawingStore';
import type { Interval } from '@/lib/chartStore';
import type { PreviewPrimitive } from '@/lib/chartPrimitives/PreviewPrimitive';
import type { Drawing } from '@/types/overlays';

interface MockChartEnv {
  /** The price pane's row. */
  el: HTMLDivElement;
  separator: HTMLDivElement;
  subPane: HTMLDivElement;
  chartApi: IChartApi;
  mainSeries: ISeriesApi<'Candlestick'>;
  click: (param: Partial<MouseEventParams<Time>>) => void;
  crosshairMove: (param: Partial<MouseEventParams<Time>>) => void;
  getRightOffset: () => number;
  applyOptionsSpy: jest.Mock;
  getPreview: () => PreviewPrimitive | null;
  setPriceNullWhen: (fn: ((y: number) => boolean) | null) => void;
  setLogicalNullWhen: (fn: ((x: number) => boolean) | null) => void;
}

function dispatchPointer(
  target: EventTarget,
  type: string,
  opts: { clientX: number; clientY: number; button?: number; pointerId?: number },
): void {
  const evt = new MouseEvent(type, {
    bubbles: true,
    cancelable: true,
    clientX: opts.clientX,
    clientY: opts.clientY,
    button: opts.button ?? 0,
  });
  Object.defineProperty(evt, 'pointerId', { value: opts.pointerId ?? 1 });
  target.dispatchEvent(evt);
}

function createMockChartEnv(
  candleTimes: number[],
  initialRightOffset = 5,
): MockChartEnv {
  let clickCb: ((p: MouseEventParams<Time>) => void) | null = null;
  let crosshairCb: ((p: MouseEventParams<Time>) => void) | null = null;
  let rightOffset = initialRightOffset;
  let attachedPreview: PreviewPrimitive | null = null;
  let priceNullWhen: ((y: number) => boolean) | null = null;
  let logicalNullWhen: ((x: number) => boolean) | null = null;

  const chartElement = document.createElement('div');
  const [el, separator, subPane] = [0, 1, 2].map(() => document.createElement('div'));
  chartElement.append(el, separator, subPane);
  chartElement.getBoundingClientRect = () =>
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
    coordinateToLogical: jest.fn((x: number) => {
      if (logicalNullWhen?.(x)) return null;
      return Math.round(x / 10);
    }),
    options: jest.fn(() => ({ rightOffset })),
    applyOptions: applyOptionsSpy,
  };

  const chartApi = {
    chartElement: () => chartElement,
    timeScale: () => timeScale,
    applyOptions: jest.fn(),
    panes: () => [{ getHTMLElement: () => el }, { getHTMLElement: () => subPane }],
    subscribeClick: jest.fn((cb: (p: MouseEventParams<Time>) => void) => { clickCb = cb; }),
    unsubscribeClick: jest.fn((cb: (p: MouseEventParams<Time>) => void) => { if (clickCb === cb) clickCb = null; }),
    subscribeCrosshairMove: jest.fn((cb: (p: MouseEventParams<Time>) => void) => { crosshairCb = cb; }),
    unsubscribeCrosshairMove: jest.fn((cb: (p: MouseEventParams<Time>) => void) => { if (crosshairCb === cb) crosshairCb = null; }),
  } as unknown as IChartApi;

  const mainSeries = {
    coordinateToPrice: jest.fn((y: number) => {
      if (priceNullWhen?.(y)) return null;
      return 100 + (300 - y);
    }),
    priceToCoordinate: jest.fn((p: number) => 300 - (p - 100)),
    attachPrimitive: jest.fn((prim: PreviewPrimitive) => { attachedPreview = prim; }),
    detachPrimitive: jest.fn((prim: PreviewPrimitive) => { if (attachedPreview === prim) attachedPreview = null; }),
  } as unknown as ISeriesApi<'Candlestick'>;

  return {
    el,
    separator,
    subPane,
    chartApi,
    mainSeries,
    click: (param) => clickCb?.(param as MouseEventParams<Time>),
    crosshairMove: (param) => crosshairCb?.(param as MouseEventParams<Time>),
    getRightOffset: () => rightOffset,
    applyOptionsSpy,
    getPreview: () => attachedPreview,
    setPriceNullWhen: (fn) => { priceNullWhen = fn; },
    setLogicalNullWhen: (fn) => { logicalNullWhen = fn; },
  };
}

describe('useChartDrawings (D2 future placement, stable toX, rightOffset)', () => {
  const day0 = utcWallToUnix(2026, 12, 16, 0, 0); // Wed
  const day1 = utcWallToUnix(2026, 12, 17, 0, 0); // Thu
  const day2 = utcWallToUnix(2026, 12, 18, 0, 0); // Fri (last candle)
  const baseCandles = [day0, day1, day2];
  const futureSlots = buildFutureSlots(day2, '1D');

  const origUpdateDrawing = useDrawingStore.getState().updateDrawing;

  beforeEach(() => {
    useDrawingStore.setState({ drawings: [], updateDrawing: origUpdateDrawing });
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response),
    );
  });

  afterEach(() => {
    useDrawingStore.setState({ updateDrawing: origUpdateDrawing });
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

  it('places a measure with two clicks and labels it on the viewed grid', () => {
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

    act(() => { result.current.setDrawingTool('measure'); });
    act(() => {
      env.click({ point: { x: 0, y: 200 } as never, time: undefined });
      env.click({ point: { x: 20, y: 180 } as never, time: undefined });
    });

    const created = useDrawingStore.getState().drawings;
    expect(created).toHaveLength(1);
    expect(created[0].kind).toBe('measure');
    expect(created[0].points).toEqual([{ time: day0, price: 200 }, { time: day2, price: 220 }]);
    expect(result.current.measureLabel(created[0])).toEqual(['+20.00 (+10.00%)', '2 candles, 2 days']);
  });

  it('places a fib with two clicks: first click is 100%, second is 0%', () => {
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

    act(() => { result.current.setDrawingTool('fib'); });
    act(() => {
      env.click({ point: { x: 0, y: 200 } as never, time: undefined });
      env.click({ point: { x: 20, y: 180 } as never, time: undefined });
    });

    const created = useDrawingStore.getState().drawings;
    expect(created).toHaveLength(1);
    expect(created[0].kind).toBe('fib');
    expect(created[0].points).toEqual([{ time: day0, price: 200 }, { time: day2, price: 220 }]);
  });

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

async function flushMicrotasks(turns = 6): Promise<void> {
  for (let i = 0; i < turns; i += 1) {
    await Promise.resolve();
  }
}

describe('useChartDrawings (D3 drag/resize into future, click jitter, window listeners, multi-pointer safety)', () => {
  const day0 = utcWallToUnix(2026, 12, 16, 0, 0); // Wed (x=0)
  const day1 = utcWallToUnix(2026, 12, 17, 0, 0); // Thu (x=10)
  const day2 = utcWallToUnix(2026, 12, 18, 0, 0); // Fri (x=20, last candle)
  const baseCandles = [day0, day1, day2];
  const futureSlots = buildFutureSlots(day2, '1D');

  const origUpdateDrawing = useDrawingStore.getState().updateDrawing;

  beforeEach(() => {
    useDrawingStore.setState({ drawings: [], updateDrawing: origUpdateDrawing });
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response),
    );
  });

  afterEach(() => {
    useDrawingStore.setState({ updateDrawing: origUpdateDrawing });
    jest.restoreAllMocks();
  });

  it('finds a future drawing via mapper.toX so it can be dragged back onto historical bars', () => {
    const env = createMockChartEnv(baseCandles);
    // Future rect spanning futureSlots[0] (x=30) to futureSlots[2] (x=50), price 200 -> y=200
    useDrawingStore.setState({
      drawings: [{
        id: 'future-rect',
        symbol: 'SPY',
        interval: '1D',
        kind: 'rect',
        points: [
          { time: futureSlots[0], price: 200 },
          { time: futureSlots[2], price: 220 },
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

    renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    (global.fetch as jest.Mock).mockClear();

    // Hit top border midpoint at x=40, y=200 (whole drag), shift left by -2 bars (dx=-20) onto historical bars.
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 40, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 20, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 20, clientY: 200, pointerId: 1 });
    });

    const updated = useDrawingStore.getState().drawings.find((d) => d.id === 'future-rect');
    expect(updated?.points).toEqual([
      { time: day1, price: 200 },
      { time: futureSlots[0], price: 220 },
    ]);
  });

  it('uses persist:false during pointermove (0 POSTs) and sends exactly 1 POST on pointerup', async () => {
    const env = createMockChartEnv(baseCandles);
    useDrawingStore.setState({
      drawings: [{
        id: 'drag-1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'trendline',
        points: [
          { time: day0, price: 200 }, // x=0, y=200
          { time: day2, price: 200 }, // x=20, y=200
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

    renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    (global.fetch as jest.Mock).mockClear();

    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 20, clientY: 190, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 30, clientY: 180, pointerId: 1 });
    });
    await flushMicrotasks();

    // Zero POSTs during drag moves, while local state already previews the shifted position.
    const postCallsDuringMove = (global.fetch as jest.Mock).mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === 'POST',
    );
    expect(postCallsDuringMove).toHaveLength(0);
    expect(useDrawingStore.getState().drawings[0].points).toEqual([
      { time: day2, price: 220 },
      { time: futureSlots[1], price: 220 },
    ]);

    act(() => {
      dispatchPointer(window, 'pointerup', { clientX: 30, clientY: 180, pointerId: 1 });
    });
    await flushMicrotasks();

    const postCallsAfterUp = (global.fetch as jest.Mock).mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === 'POST',
    );
    expect(postCallsAfterUp).toHaveLength(1);
  });

  it('pointerup fallback (R1-F2): persists lastValidPoints if released outside valid bounds after valid move', async () => {
    const env = createMockChartEnv(baseCandles);
    useDrawingStore.setState({
      drawings: [{
        id: 'fallback-1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'trendline',
        points: [
          { time: day0, price: 200 },
          { time: day2, price: 200 },
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

    renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    (global.fetch as jest.Mock).mockClear();

    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 30, clientY: 190, pointerId: 1 });
      // Release where coordinateToPrice returns null
      env.setPriceNullWhen((y) => y < 0);
      dispatchPointer(window, 'pointerup', { clientX: 50, clientY: -50, pointerId: 1 });
    });
    await flushMicrotasks();

    const expectedPoints = [
      { time: day2, price: 210 },
      { time: futureSlots[1], price: 210 },
    ];
    expect(useDrawingStore.getState().drawings[0].points).toEqual(expectedPoints);
    const postCalls = (global.fetch as jest.Mock).mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === 'POST',
    );
    expect(postCalls).toHaveLength(1);
    expect(JSON.parse(postCalls[0][1].body as string).points).toEqual(expectedPoints);
  });

  it('pointerup fallback (R1-F2): restores startDrawing.points with persist:false when no valid move occurred', async () => {
    const env = createMockChartEnv(baseCandles);
    const startPoints = [
      { time: day0, price: 200 },
      { time: day2, price: 200 },
    ];
    useDrawingStore.setState({
      drawings: [{
        id: 'restore-1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'trendline',
        points: startPoints,
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

    const updateSpy = jest.spyOn(useDrawingStore.getState(), 'updateDrawing');

    renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    (global.fetch as jest.Mock).mockClear();

    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, pointerId: 1 });
      // Every move (>4px) and the pointerup happen where price cannot be resolved.
      env.setPriceNullWhen((y) => y < 0);
      dispatchPointer(window, 'pointermove', { clientX: 20, clientY: -20, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 30, clientY: -50, pointerId: 1 });
    });
    await flushMicrotasks();

    expect(useDrawingStore.getState().drawings[0].points).toEqual(startPoints);
    expect(updateSpy).toHaveBeenCalledWith(
      'restore-1',
      { points: startPoints },
      { persist: false },
    );
    const postCalls = (global.fetch as jest.Mock).mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === 'POST',
    );
    expect(postCalls).toHaveLength(0);
  });

  it('ignores 1-4px non-drag click jitter with zero updateDrawing calls and zero POSTs (R2-F3)', async () => {
    const env = createMockChartEnv(baseCandles);
    const startPoints = [
      { time: day0, price: 200 },
      { time: day2, price: 200 },
    ];
    useDrawingStore.setState({
      drawings: [{
        id: 'jitter-1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'trendline',
        points: startPoints,
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

    const updateSpy = jest.spyOn(useDrawingStore.getState(), 'updateDrawing');

    renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    (global.fetch as jest.Mock).mockClear();

    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 13, clientY: 200, pointerId: 1 }); // 3px jitter
      dispatchPointer(window, 'pointerup', { clientX: 13, clientY: 200, pointerId: 1 });
    });
    await flushMicrotasks();

    expect(updateSpy).not.toHaveBeenCalled();
    expect(useDrawingStore.getState().drawings[0].points).toEqual(startPoints);
    const postCalls = (global.fetch as jest.Mock).mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === 'POST',
    );
    expect(postCalls).toHaveLength(0);
  });

  it('restores startDrawing.points with persist:false when unmounted or tool changed mid-drag (R2-F1)', async () => {
    const env = createMockChartEnv(baseCandles);
    const startPoints = [
      { time: day0, price: 200 },
      { time: day2, price: 200 },
    ];
    useDrawingStore.setState({
      drawings: [{
        id: 'cleanup-1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'trendline',
        points: startPoints,
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

    const updateSpy = jest.spyOn(useDrawingStore.getState(), 'updateDrawing');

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

    (global.fetch as jest.Mock).mockClear();

    // Drag mid-way and switch tool
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 30, clientY: 180, pointerId: 1 });
    });
    expect(useDrawingStore.getState().drawings[0].points).not.toEqual(startPoints);

    act(() => {
      result.current.setDrawingTool('trendline');
    });
    expect(useDrawingStore.getState().drawings[0].points).toEqual(startPoints);
    expect(updateSpy).toHaveBeenLastCalledWith(
      'cleanup-1',
      { points: startPoints },
      { persist: false },
    );

    // Drag mid-way again and unmount
    act(() => { result.current.setDrawingTool('cursor'); });
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 30, clientY: 180, pointerId: 1 });
    });
    expect(useDrawingStore.getState().drawings[0].points).not.toEqual(startPoints);

    unmount();
    await flushMicrotasks();
    expect(useDrawingStore.getState().drawings[0].points).toEqual(startPoints);
    const postCalls = (global.fetch as jest.Mock).mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === 'POST',
    );
    expect(postCalls).toHaveLength(0);
  });

  it('ignores right-click, second touch pointerdown, and second pointerup mid-drag (R3-F1)', async () => {
    const env = createMockChartEnv(baseCandles);
    useDrawingStore.setState({
      drawings: [{
        id: 'mp-1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'trendline',
        points: [
          { time: day0, price: 200 },
          { time: day2, price: 200 },
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

    renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    (global.fetch as jest.Mock).mockClear();

    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, button: 0, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 20, clientY: 190, pointerId: 1 });
      // Interference: right-click, second touch down, second touch up
      dispatchPointer(env.el, 'pointerdown', { clientX: 50, clientY: 50, button: 2, pointerId: 1 });
      dispatchPointer(env.el, 'pointerdown', { clientX: 50, clientY: 50, button: 0, pointerId: 2 });
      dispatchPointer(window, 'pointermove', { clientX: 70, clientY: 70, pointerId: 2 });
      dispatchPointer(window, 'pointerup', { clientX: 70, clientY: 70, pointerId: 2 });
    });
    await flushMicrotasks();

    // Still previewing pointer 1's position; no POST committed yet.
    const postsBeforeP1Up = (global.fetch as jest.Mock).mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === 'POST',
    );
    expect(postsBeforeP1Up).toHaveLength(0);

    // Finish drag with pointer 1 -> commits cleanly.
    act(() => {
      dispatchPointer(window, 'pointerup', { clientX: 30, clientY: 180, pointerId: 1 });
    });
    await flushMicrotasks();

    expect(useDrawingStore.getState().drawings[0].points).toEqual([
      { time: day2, price: 220 },
      { time: futureSlots[1], price: 220 },
    ]);
    const postsAfterP1Up = (global.fetch as jest.Mock).mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === 'POST',
    );
    expect(postsAfterP1Up).toHaveLength(1);
  });

  it('eraser hitTest uses mapper.toX so future drawings can be erased', () => {
    const env = createMockChartEnv(baseCandles);
    useDrawingStore.setState({
      drawings: [{
        id: 'erase-future',
        symbol: 'SPY',
        interval: '1D',
        kind: 'rect',
        points: [
          { time: futureSlots[0], price: 200 },
          { time: futureSlots[2], price: 220 },
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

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

    act(() => { result.current.setDrawingTool('eraser'); });
    act(() => { env.click({ point: { x: 40, y: 200 } as never, time: undefined }); });

    expect(useDrawingStore.getState().drawings).toHaveLength(0);
  });

  it('cursor single-click selects a future text drawing and double-click opens edit popover', () => {
    const env = createMockChartEnv(baseCandles);
    useDrawingStore.setState({
      drawings: [{
        id: 'future-text',
        symbol: 'SPY',
        interval: '1D',
        kind: 'text',
        points: [{ time: futureSlots[1], price: 200 }],
        color: '#ffffff',
        width: 1,
        text: 'Hello future',
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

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

    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 40, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 40, clientY: 200, pointerId: 1 });
    });

    expect(result.current.selectedId).toBe('future-text');
    expect(result.current.textDraft).toBeNull();

    act(() => {
      env.el.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, clientX: 40, clientY: 200 }));
    });

    expect(result.current.textDraft).toEqual({
      time: futureSlots[1],
      price: 200,
      editId: 'future-text',
    });
  });

  it('ignores idle right-click pointerdown without selecting or starting a drag', () => {
    const env = createMockChartEnv(baseCandles);
    useDrawingStore.setState({
      drawings: [{
        id: 'rclick-1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'trendline',
        points: [
          { time: day0, price: 200 },
          { time: day2, price: 200 },
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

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

    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, button: 2, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 30, clientY: 180, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 30, clientY: 180, pointerId: 1 });
    });

    expect(result.current.selectedId).toBeNull();
    expect(useDrawingStore.getState().drawings[0].points).toEqual([
      { time: day0, price: 200 },
      { time: day2, price: 200 },
    ]);
  });

  it('pointercancel restores startDrawing.points with persist:false when pointer moved > 4px', () => {
    const env = createMockChartEnv(baseCandles);
    const startPoints = [
      { time: day0, price: 200 },
      { time: day2, price: 200 },
    ];
    useDrawingStore.setState({
      drawings: [{
        id: 'cancel-1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'trendline',
        points: startPoints,
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

    renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    (global.fetch as jest.Mock).mockClear();

    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 30, clientY: 180, pointerId: 1 });
      // Wrong pointer cancel is ignored
      dispatchPointer(window, 'pointercancel', { clientX: 30, clientY: 180, pointerId: 2 });
    });
    expect(useDrawingStore.getState().drawings[0].points).not.toEqual(startPoints);

    act(() => {
      dispatchPointer(window, 'pointercancel', { clientX: 30, clientY: 180, pointerId: 1 });
    });
    expect(useDrawingStore.getState().drawings[0].points).toEqual(startPoints);
    const postCalls = (global.fetch as jest.Mock).mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === 'POST',
    );
    expect(postCalls).toHaveLength(0);
  });
});

describe('useChartDrawings (D5 selection, rightOffset, edit bar actions)', () => {
  const day0 = utcWallToUnix(2026, 12, 16, 0, 0);
  const day1 = utcWallToUnix(2026, 12, 17, 0, 0);
  const day2 = utcWallToUnix(2026, 12, 18, 0, 0);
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

  it('selects on click, toggles rightOffset 20 while selected, clears on empty click / tool change / symbol change', () => {
    const env = createMockChartEnv(baseCandles, 5);
    useDrawingStore.setState({
      drawings: [{
        id: 'sel-1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'rect',
        points: [
          { time: day0, price: 200 },
          { time: day2, price: 220 },
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

    const { result, rerender } = renderHook(
      ({ sym, iv }: { sym: string; iv: Interval }) =>
        useChartDrawings({
          chartApi: env.chartApi,
          mainSeries: env.mainSeries,
          symbol: sym,
          interval: iv,
          candleTimes: baseCandles,
          onToolPopover: jest.fn(),
        }),
      { initialProps: { sym: 'SPY', iv: '1D' as Interval } },
    );

    expect(env.getRightOffset()).toBe(5);
    // Click top border at x=10, y=200
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 200, pointerId: 1 });
    });
    expect(result.current.selectedId).toBe('sel-1');
    expect(result.current.selectedDrawing?.id).toBe('sel-1');
    expect(env.getRightOffset()).toBe(20);

    // Click empty space clears selection and restores rightOffset
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 500, clientY: 350, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 500, clientY: 350, pointerId: 1 });
    });
    expect(result.current.selectedId).toBeNull();
    expect(env.getRightOffset()).toBe(5);

    // Select again, then pan empty space (>4px) -> stays selected
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 200, pointerId: 1 });
      dispatchPointer(env.el, 'pointerdown', { clientX: 500, clientY: 350, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 520, clientY: 350, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 520, clientY: 350, pointerId: 1 });
    });
    expect(result.current.selectedId).toBe('sel-1');

    // Switching tool clears selection
    act(() => { result.current.setDrawingTool('trendline'); });
    expect(result.current.selectedId).toBeNull();

    // Select again in cursor mode, then change symbol -> clears selection
    act(() => { result.current.setDrawingTool('cursor'); });
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 200, pointerId: 1 });
    });
    expect(result.current.selectedId).toBe('sel-1');
    rerender({ sym: 'AAPL', iv: '1D' });
    expect(result.current.selectedId).toBeNull();
  });

  it('duplicates selected drawing shifted +1 slot and selects the duplicate; updates colour/width; deletes and clears selection', () => {
    const env = createMockChartEnv(baseCandles);
    useDrawingStore.setState({
      drawings: [{
        id: 'orig-1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'trendline',
        points: [
          { time: day0, price: 200 },
          { time: day2, price: 210 },
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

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

    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 195, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 195, pointerId: 1 });
    });
    expect(result.current.selectedId).toBe('orig-1');

    act(() => {
      result.current.updateSelectedDrawing({ color: '#ff0055', width: 3 });
    });
    expect(useDrawingStore.getState().drawings[0].color).toBe('#ff0055');
    expect(useDrawingStore.getState().drawings[0].width).toBe(3);

    act(() => {
      result.current.duplicateSelectedDrawing();
    });
    const all = useDrawingStore.getState().drawings;
    expect(all).toHaveLength(2);
    expect(all[1].id).not.toBe('orig-1');
    expect(all[1].color).toBe('#ff0055');
    expect(all[1].width).toBe(3);
    expect(all[1].points).toEqual([
      { time: day1, price: 200 },
      { time: futureSlots[0], price: 210 },
    ]);
    expect(result.current.selectedId).toBe(all[1].id);

    act(() => {
      result.current.deleteSelectedDrawing();
    });
    expect(useDrawingStore.getState().drawings).toHaveLength(1);
    expect(result.current.selectedId).toBeNull();
  });

  it('text tool click on existing text opens edit popover immediately', () => {
    const env = createMockChartEnv(baseCandles);
    useDrawingStore.setState({
      drawings: [{
        id: 'txt-tool-1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'text',
        points: [{ time: day1, price: 200 }],
        color: '#ffffff',
        width: 1,
        text: 'Existing',
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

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
    act(() => { env.click({ point: { x: 10, y: 200 } as never, time: undefined }); });
    expect(result.current.textDraft).toEqual({ time: day1, price: 200, editId: 'txt-tool-1' });
  });
});

describe('useChartDrawings (D6 handle resize: circle p1, rect c01, path vertex:1)', () => {
  const day0 = utcWallToUnix(2026, 12, 16, 0, 0); // x=0
  const day1 = utcWallToUnix(2026, 12, 17, 0, 0); // x=10
  const day2 = utcWallToUnix(2026, 12, 18, 0, 0); // x=20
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

  it('drags circle perimeter handle p1 into the future keeping centre p0 fixed', () => {
    const env = createMockChartEnv(baseCandles);
    useDrawingStore.setState({
      drawings: [{
        id: 'circle-1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'circle',
        points: [
          { time: day0, price: 200 }, // x=0, y=200
          { time: day1, price: 220 }, // x=10, y=180
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

    renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 180, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 30, clientY: 160, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 30, clientY: 160, pointerId: 1 });
    });

    expect(useDrawingStore.getState().drawings[0].points).toEqual([
      { time: day0, price: 200 },
      { time: futureSlots[0], price: 240 },
    ]);
  });

  it('drags rect opposite corner c01 updating p0.time and p1.price only', () => {
    const env = createMockChartEnv(baseCandles);
    useDrawingStore.setState({
      drawings: [{
        id: 'rect-c01',
        symbol: 'SPY',
        interval: '1D',
        kind: 'rect',
        points: [
          { time: day0, price: 200 }, // x=0, y=200
          { time: day2, price: 220 }, // x=20, y=180 -> c01=(0, 180)
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

    renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 0, clientY: 180, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 10, clientY: 160, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 160, pointerId: 1 });
    });

    expect(useDrawingStore.getState().drawings[0].points).toEqual([
      { time: day1, price: 200 },
      { time: day2, price: 240 },
    ]);
  });

  it('drags path middle vertex vertex:1 into the future leaving vertices 0 and 2 unchanged', () => {
    const env = createMockChartEnv(baseCandles);
    useDrawingStore.setState({
      drawings: [{
        id: 'path-1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'path',
        points: [
          { time: day0, price: 200 }, // x=0, y=200
          { time: day1, price: 220 }, // x=10, y=180
          { time: day2, price: 210 }, // x=20, y=190
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

    renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 180, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 40, clientY: 150, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 40, clientY: 150, pointerId: 1 });
    });

    expect(useDrawingStore.getState().drawings[0].points).toEqual([
      { time: day0, price: 200 },
      { time: futureSlots[1], price: 250 },
      { time: day2, price: 210 },
    ]);
  });
});

describe('useChartDrawings (D7 Delete key, Undo/Redo, cross-symbol path cleanup, input focus guards)', () => {
  const day0 = utcWallToUnix(2026, 12, 16, 0, 0);
  const day1 = utcWallToUnix(2026, 12, 17, 0, 0);
  const day2 = utcWallToUnix(2026, 12, 18, 0, 0);
  const baseCandles = [day0, day1, day2];

  beforeEach(() => {
    useDrawingStore.setState({ drawings: [] });
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response),
    );
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  function dispatchKey(target: EventTarget, key: string, opts: KeyboardEventInit = {}) {
    target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...opts }));
  }

  it('undoes and redoes create, style update, delete via Delete key, and clearAll without pushing replay history', () => {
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

    // Create hline
    act(() => { result.current.setDrawingTool('hline'); });
    act(() => { env.click({ point: { x: 10, y: 200 } as never, time: undefined }); });
    expect(useDrawingStore.getState().drawings).toHaveLength(1);
    const createdId = useDrawingStore.getState().drawings[0].id;

    // Select & update colour
    act(() => { result.current.setDrawingTool('cursor'); });
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 50, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 50, clientY: 200, pointerId: 1 });
    });
    expect(result.current.selectedId).toBe(createdId);
    act(() => { result.current.updateSelectedDrawing({ color: '#ff0000' }); });
    expect(useDrawingStore.getState().drawings[0].color).toBe('#ff0000');

    // Delete via Delete key
    act(() => { dispatchKey(window, 'Delete'); });
    expect(useDrawingStore.getState().drawings).toHaveLength(0);
    expect(result.current.selectedId).toBeNull();

    // Undo delete -> restores red hline
    act(() => { dispatchKey(window, 'z', { ctrlKey: true }); });
    expect(useDrawingStore.getState().drawings).toHaveLength(1);
    expect(useDrawingStore.getState().drawings[0].color).toBe('#ff0000');

    // Undo colour update -> restores default colour
    act(() => { dispatchKey(window, 'z', { ctrlKey: true }); });
    expect(useDrawingStore.getState().drawings[0].color).toBe('#dddddd');

    // Redo colour update via Ctrl+Shift+Z
    act(() => { dispatchKey(window, 'Z', { ctrlKey: true, shiftKey: true }); });
    expect(useDrawingStore.getState().drawings[0].color).toBe('#ff0000');

    // Clear all -> undo restores it -> redo (Ctrl+Y) clears again
    act(() => { result.current.clearDrawings(); });
    act(() => { result.current.confirmClearDrawings(); });
    expect(useDrawingStore.getState().drawings).toHaveLength(0);
    act(() => { dispatchKey(window, 'z', { ctrlKey: true }); });
    expect(useDrawingStore.getState().drawings).toHaveLength(1);
    act(() => { dispatchKey(window, 'y', { ctrlKey: true }); });
    expect(useDrawingStore.getState().drawings).toHaveLength(0);

    // Extra undo beyond start restores nothing unexpected (no replay pollution)
    act(() => { dispatchKey(window, 'z', { ctrlKey: true }); });
    expect(useDrawingStore.getState().drawings).toHaveLength(1);
  });

  it('commits pending 2-point path to old symbol on symbol switch without polluting new symbol undo stack (R1-F4)', () => {
    const env = createMockChartEnv(baseCandles);
    const { result, rerender } = renderHook(
      ({ sym }: { sym: string }) =>
        useChartDrawings({
          chartApi: env.chartApi,
          mainSeries: env.mainSeries,
          symbol: sym,
          interval: '1D',
          candleTimes: baseCandles,
          onToolPopover: jest.fn(),
        }),
      { initialProps: { sym: 'SPY' } },
    );

    act(() => { result.current.setDrawingTool('path'); });
    act(() => {
      env.click({ point: { x: 0, y: 200 } as never, time: undefined });
      env.click({ point: { x: 10, y: 190 } as never, time: undefined });
    });

    // Switch symbol while 2-point path is pending
    rerender({ sym: 'AAPL' });
    const all = useDrawingStore.getState().drawings;
    expect(all).toHaveLength(1);
    expect(all[0].symbol).toBe('SPY');
    expect(all[0].kind).toBe('path');

    // Undo on AAPL must NOT delete SPY's committed path
    act(() => { dispatchKey(window, 'z', { ctrlKey: true }); });
    expect(useDrawingStore.getState().drawings).toHaveLength(1);
    expect(useDrawingStore.getState().drawings[0].symbol).toBe('SPY');
  });

  it('does not delete selected drawing when pressing Backspace/Delete inside an input or while textDraft is open', () => {
    const env = createMockChartEnv(baseCandles);
    useDrawingStore.setState({
      drawings: [{
        id: 'guard-txt',
        symbol: 'SPY',
        interval: '1D',
        kind: 'text',
        points: [{ time: day1, price: 200 }],
        color: '#ffffff',
        width: 1,
        text: 'Note',
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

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

    // Select the text drawing
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 200, pointerId: 1 });
    });
    expect(result.current.selectedId).toBe('guard-txt');

    // Backspace inside an <input>
    const input = document.createElement('input');
    document.body.appendChild(input);
    act(() => { dispatchKey(input, 'Backspace'); });
    expect(useDrawingStore.getState().drawings).toHaveLength(1);
    input.remove();

    // Open TextInputPopover draft -> Delete/Backspace ignored
    act(() => { result.current.editSelectedText(); });
    expect(result.current.textDraft).not.toBeNull();
    act(() => { dispatchKey(window, 'Backspace'); });
    act(() => { dispatchKey(window, 'Delete'); });
    expect(useDrawingStore.getState().drawings).toHaveLength(1);

    // Cancel draft -> Escape clears selectedId
    act(() => { result.current.cancelTextDraft(); });
    act(() => { dispatchKey(window, 'Escape'); });
    expect(result.current.selectedId).toBeNull();
  });

  it('undoes and redoes drag/resize moves using finalPoints', () => {
    const env = createMockChartEnv(baseCandles);
    const startPoints = [
      { time: day0, price: 200 },
      { time: day2, price: 200 },
    ];
    useDrawingStore.setState({
      drawings: [{
        id: 'drag-undo',
        symbol: 'SPY',
        interval: '1D',
        kind: 'trendline',
        points: startPoints,
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      }],
    });

    renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: baseCandles,
        onToolPopover: jest.fn(),
      }),
    );

    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200, pointerId: 1 });
      dispatchPointer(window, 'pointermove', { clientX: 20, clientY: 180, pointerId: 1 });
      dispatchPointer(window, 'pointerup', { clientX: 20, clientY: 180, pointerId: 1 });
    });
    const movedPoints = useDrawingStore.getState().drawings[0].points;
    expect(movedPoints).not.toEqual(startPoints);

    act(() => { dispatchKey(window, 'z', { ctrlKey: true }); });
    expect(useDrawingStore.getState().drawings[0].points).toEqual(startPoints);

    act(() => { dispatchKey(window, 'z', { ctrlKey: true, shiftKey: true }); });
    expect(useDrawingStore.getState().drawings[0].points).toEqual(movedPoints);
  });
});

describe('useChartDrawings (D8 drawings shared across intervals)', () => {
  // Thu 2026-12-17 and Fri 2026-12-18 1h candles, 09:30 .. 15:30 ET (Friday's open is index 7)
  const hourly = [17, 18].flatMap((d) => [9, 10, 11, 12, 13, 14, 15].map((h) => nyWallToUnix(2026, 12, d, h, 30)));
  const day = utcWallToUnix(2026, 12, 18, 0, 0);
  const make = (id: string, over: Partial<Drawing> = {}): Drawing => ({
    id, symbol: 'AAPL', interval: '1D', kind: 'hline', points: [{ time: day, price: 200 }],
    color: '#fff', width: 1, createdAt: '2026-12-18T00:00:00Z', ...over,
  });
  const ids = () => useDrawingStore.getState().drawings.map((d) => d.id).sort();

  beforeEach(() => {
    useDrawingStore.setState({ drawings: [] });
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response),
    );
  });
  afterEach(() => { jest.restoreAllMocks(); });

  function setup() {
    const env = createMockChartEnv(hourly);
    const hook = renderHook(
      ({ interval }: { interval: Interval }) =>
        useChartDrawings({
          chartApi: env.chartApi,
          mainSeries: env.mainSeries,
          symbol: 'AAPL',
          interval,
          candleTimes: hourly,
          onToolPopover: jest.fn(),
        }),
      { initialProps: { interval: '1h' as Interval } },
    );
    return { env, ...hook };
  }

  it('shows a 1D drawing on 1h, and no other stock', () => {
    useDrawingStore.setState({ drawings: [make('day'), make('msft', { symbol: 'MSFT' })] });
    const { result } = setup();
    expect(result.current.filteredDrawings.map((d) => d.id)).toEqual(['day']);
  });

  it('loads once per stock, not again on an interval change', async () => {
    const { rerender } = setup();
    rerender({ interval: '15min' });
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect((global.fetch as jest.Mock).mock.calls).toHaveLength(1);
  });

  it('the eraser on 1h removes a 1D drawing', () => {
    useDrawingStore.setState({ drawings: [make('day')] });
    const { env, result } = setup();
    act(() => { result.current.setDrawingTool('eraser'); });
    act(() => { env.click({ point: { x: 10, y: 200 } as never }); });
    expect(ids()).toEqual([]);
  });

  it('a 1D drawing can be selected on 1h', () => {
    useDrawingStore.setState({ drawings: [make('day')] });
    const { env, result } = setup();
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 200 });
    });
    expect(result.current.selectedDrawing?.id).toBe('day');
  });

  it('double-click and the text tool open a 1D note on 1h', () => {
    useDrawingStore.setState({ drawings: [make('note', { kind: 'text', text: 'hi' })] });
    const { env, result } = setup();
    // the daily point sits on the first 1h candle of its day (index 7, x = 70)
    act(() => {
      env.el.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, clientX: 72, clientY: 200 }));
    });
    expect(result.current.textDraft?.editId).toBe('note');
    act(() => { result.current.cancelTextDraft(); });
    act(() => { result.current.setDrawingTool('text'); });
    act(() => { env.click({ point: { x: 72, y: 200 } as never }); });
    expect(result.current.textDraft?.editId).toBe('note');
  });

  it('Clear all asks first; Cancel keeps everything, Confirm removes all intervals and Undo restores them', () => {
    useDrawingStore.setState({
      drawings: [make('a'), make('b', { interval: '1h' }), make('c', { interval: '15min' }), make('m', { symbol: 'MSFT' })],
    });
    const { result } = setup();

    act(() => { result.current.clearDrawings(); });
    expect(result.current.clearConfirm).toEqual({
      count: 3, kept: 0, symbol: 'AAPL', title: 'Remove all 3 drawings on AAPL, on every interval?',
    });
    expect(ids()).toEqual(['a', 'b', 'c', 'm']);
    act(() => { result.current.cancelClearDrawings(); });
    expect(result.current.clearConfirm).toBeNull();
    expect(ids()).toEqual(['a', 'b', 'c', 'm']);

    act(() => { result.current.clearDrawings(); });
    act(() => { result.current.confirmClearDrawings(); });
    expect(result.current.clearConfirm).toBeNull();
    expect(ids()).toEqual(['m']);
    act(() => {
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'z', ctrlKey: true, bubbles: true }));
    });
    expect(ids()).toEqual(['a', 'b', 'c', 'm']);
  });

  it('Clear all with no drawings on the stock opens no dialog', () => {
    useDrawingStore.setState({ drawings: [make('m', { symbol: 'MSFT' })] });
    const { result } = setup();
    act(() => { result.current.clearDrawings(); });
    expect(result.current.clearConfirm).toBeNull();
    expect(ids()).toEqual(['m']);
  });
});

describe('useChartDrawings (hide all drawings on the stock)', () => {
  const day0 = utcWallToUnix(2026, 12, 17, 0, 0);
  const day1 = utcWallToUnix(2026, 12, 18, 0, 0);
  const candles = [day0, day1];
  const make = (id: string, over: Partial<Drawing> = {}): Drawing => ({
    id, symbol: 'AAPL', interval: '1D', kind: 'hline', points: [{ time: day1, price: 200 }],
    color: '#fff', width: 1, createdAt: '2026-12-18T00:00:00Z', ...over,
  });
  const ids = () => useDrawingStore.getState().drawings.map((d) => d.id).sort();

  beforeEach(() => {
    useDrawingStore.setState({ drawings: [make('a')] });
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response),
    );
  });
  afterEach(() => { jest.restoreAllMocks(); });

  function setup() {
    const env = createMockChartEnv(candles);
    const hook = renderHook(
      ({ symbol, interval }: { symbol: string; interval: Interval }) =>
        useChartDrawings({
          chartApi: env.chartApi,
          mainSeries: env.mainSeries,
          symbol,
          interval,
          candleTimes: candles,
          onToolPopover: jest.fn(),
        }),
      { initialProps: { symbol: 'AAPL', interval: '1D' as Interval } },
    );
    const hide = () => act(() => { hook.result.current.toggleDrawingsHidden(); });
    const pointerClick = () => act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 200 });
    });
    const key = (k: string, opts: KeyboardEventInit = {}) => act(() => {
      window.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, ...opts }));
    });
    return { env, hide, pointerClick, key, ...hook };
  }

  it('hides every drawing and clears the selection; showing again brings them back', () => {
    const { result, hide, pointerClick, key } = setup();
    pointerClick();
    expect(result.current.selectedDrawing?.id).toBe('a');
    hide();
    expect(result.current.drawingsHidden).toBe(true);
    expect(result.current.filteredDrawings).toEqual([]);
    expect(result.current.selectedId).toBeNull();
    key('Delete');
    expect(ids()).toEqual(['a']);
    hide();
    expect(result.current.drawingsHidden).toBe(false);
    expect(result.current.filteredDrawings.map((d) => d.id)).toEqual(['a']);
  });

  it('a hidden drawing cannot be selected, double-clicked or opened with a click', () => {
    useDrawingStore.setState({ drawings: [make('note', { kind: 'text', text: 'hi' })] });
    const { env, result, hide, pointerClick } = setup();
    hide();
    pointerClick();
    expect(result.current.selectedId).toBeNull();
    act(() => {
      env.el.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, clientX: 12, clientY: 200 }));
    });
    expect(result.current.textDraft).toBeNull();
    expect(result.current.drawingsHidden).toBe(true);
  });

  it('an eraser that was already active erases nothing once drawings are hidden', () => {
    const { env, result, hide } = setup();
    act(() => { result.current.setDrawingTool('eraser'); });
    hide();
    act(() => { env.click({ point: { x: 10, y: 200 } as never }); });
    expect(ids()).toEqual(['a']);
    expect(result.current.drawingsHidden).toBe(true);
  });

  it('a placement click with a tool that was already active shows drawings again', () => {
    const { env, result, hide } = setup();
    act(() => { result.current.setDrawingTool('text'); });
    hide();
    act(() => { env.click({ point: { x: 12, y: 200 } as never }); });
    expect(result.current.drawingsHidden).toBe(false);
    expect(result.current.textDraft?.editId).toBeUndefined();
  });

  it.each([
    'eraser', 'trendline', 'hline', 'rect', 'arrow', 'arrow_up', 'arrow_down',
    'circle', 'path', 'text', 'measure', 'fib',
  ] as const)('picking %s while hidden shows drawings again', (tool) => {
    const { result, hide } = setup();
    hide();
    act(() => { result.current.setDrawingTool(tool); });
    expect(result.current.drawingTool).toBe(tool);
    expect(result.current.drawingsHidden).toBe(false);
  });

  it.each(['cursor', 'alert', 'buy'] as const)('picking %s leaves drawings hidden', (tool) => {
    const { result, hide } = setup();
    hide();
    act(() => { result.current.setDrawingTool(tool); });
    expect(result.current.drawingsHidden).toBe(true);
  });

  it('Undo and Redo show drawings again', () => {
    const { result, hide, key } = setup();
    hide();
    key('z', { ctrlKey: true });
    expect(result.current.drawingsHidden).toBe(false);
    hide();
    key('y', { ctrlKey: true });
    expect(result.current.drawingsHidden).toBe(false);
  });

  it('Clear all shows drawings again before asking', () => {
    const { result, hide } = setup();
    hide();
    act(() => { result.current.clearDrawings(); });
    expect(result.current.drawingsHidden).toBe(false);
    expect(result.current.filteredDrawings.map((d) => d.id)).toEqual(['a']);
  });

  it('switching interval keeps drawings hidden; switching stock shows them, also on the way back', () => {
    const { result, rerender, hide } = setup();
    hide();
    rerender({ symbol: 'AAPL', interval: '1h' });
    expect(result.current.drawingsHidden).toBe(true);
    expect(result.current.filteredDrawings).toEqual([]);
    rerender({ symbol: 'MSFT', interval: '1h' });
    expect(result.current.drawingsHidden).toBe(false);
    rerender({ symbol: 'AAPL', interval: '1h' });
    expect(result.current.drawingsHidden).toBe(false);
    expect(result.current.filteredDrawings.map((d) => d.id)).toEqual(['a']);
  });

  it('hiding is not saved in the browser or sent to the backend', async () => {
    const { result, hide } = setup();
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    const stored = localStorage.getItem('bamendjou:drawings');
    const setItem = jest.spyOn(Storage.prototype, 'setItem');
    (global.fetch as jest.Mock).mockClear();
    hide();
    expect(result.current.drawingsHidden).toBe(true);
    hide();
    hide();
    expect(setItem).not.toHaveBeenCalled();
    expect(global.fetch).not.toHaveBeenCalled();
    expect(localStorage.getItem('bamendjou:drawings')).toBe(stored);
  });
});

describe('useChartDrawings (1D drawing on 15min with extended-hours bars)', () => {
  const ny = (day: number, h: number) => nyWallToUnix(2026, 12, day, h, 0);
  const quarters = (day: number, fromH: number, count: number) =>
    Array.from({ length: count }, (_, i) => ny(day, fromH) + i * 900);
  // Fri 12-18 04:00 is index 16 (x = 160); 00:00 UTC of that date is the Thursday 19:00 candle (x = 120).
  // A text box spans x - 4 .. x + 120, so x = 260 hits the note only when it sits at x = 160.
  const candles = [...quarters(17, 16, 16), ...quarters(18, 4, 4)];
  const note: Drawing = {
    id: 'note', symbol: 'AAPL', interval: '1D', kind: 'text', text: 'hi',
    points: [{ time: utcWallToUnix(2026, 12, 18, 0, 0), price: 200 }],
    color: '#fff', width: 1, createdAt: '2026-12-18T00:00:00Z',
  };

  beforeEach(() => {
    useDrawingStore.setState({ drawings: [note] });
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response),
    );
  });
  afterEach(() => { jest.restoreAllMocks(); });

  function setup() {
    const env = createMockChartEnv(candles);
    const hook = renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'AAPL',
        interval: '15min',
        candleTimes: candles,
        onToolPopover: jest.fn(),
      }),
    );
    return { env, ...hook };
  }

  it('is selected, double-clicked and opened by the text tool on the first candle of its date', () => {
    const { env, result } = setup();
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 260, clientY: 200 });
      dispatchPointer(window, 'pointerup', { clientX: 260, clientY: 200 });
    });
    expect(result.current.selectedId).toBe('note');
    act(() => {
      env.el.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, clientX: 260, clientY: 200 }));
    });
    expect(result.current.textDraft?.editId).toBe('note');
    act(() => { result.current.cancelTextDraft(); });
    act(() => { result.current.setDrawingTool('text'); });
    act(() => { env.click({ point: { x: 260, y: 200 } as never }); });
    expect(result.current.textDraft?.editId).toBe('note');
    expect(result.current.toX(note.points[0].time, '1D')).toBe(160);
  });

  it('is erased there', () => {
    const { env, result } = setup();
    act(() => { result.current.setDrawingTool('eraser'); });
    act(() => { env.click({ point: { x: 260, y: 200 } as never }); });
    expect(useDrawingStore.getState().drawings).toEqual([]);
  });

  it('dragged one candle right, it moves to the second candle of its date', () => {
    const { env } = setup();
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 260, clientY: 200 });
      dispatchPointer(window, 'pointermove', { clientX: 270, clientY: 200 });
      dispatchPointer(window, 'pointerup', { clientX: 270, clientY: 200 });
    });
    expect(useDrawingStore.getState().drawings[0].points).toEqual([{ time: candles[17], price: 200 }]);
  });
});

describe('useChartDrawings (Clear all and hide edge cases)', () => {
  const candles = [utcWallToUnix(2026, 12, 17, 0, 0), utcWallToUnix(2026, 12, 18, 0, 0)];
  const a: Drawing = {
    id: 'a', symbol: 'AAPL', interval: '1D', kind: 'hline', points: [{ time: candles[1], price: 200 }],
    color: '#fff', width: 1, createdAt: '2026-12-18T00:00:00Z',
  };

  beforeEach(() => {
    useDrawingStore.setState({ drawings: [a] });
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response),
    );
  });
  afterEach(() => { jest.restoreAllMocks(); });

  function setup() {
    const env = createMockChartEnv(candles);
    const hook = renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'AAPL',
        interval: '1D',
        candleTimes: candles,
        onToolPopover: jest.fn(),
      }),
    );
    const hide = () => act(() => { hook.result.current.toggleDrawingsHidden(); });
    const click = (x: number) => act(() => { env.click({ point: { x, y: 200 } as never }); });
    return { env, hide, click, ...hook };
  }

  it('a confirmation whose drawings are all gone does not come back with the next drawing', () => {
    const { result } = setup();
    act(() => { result.current.clearDrawings(); });
    act(() => { useDrawingStore.getState().removeDrawing('a'); });
    expect(result.current.clearConfirm).toBeNull();
    act(() => { useDrawingStore.getState().addDrawing({ ...a, id: 'b' }); });
    expect(result.current.clearConfirm).toBeNull();
  });

  it('Clear all with zero drawings leaves drawings hidden', () => {
    useDrawingStore.setState({ drawings: [] });
    const { result, hide } = setup();
    hide();
    act(() => { result.current.clearDrawings(); });
    expect(result.current.drawingsHidden).toBe(true);
    expect(result.current.clearConfirm).toBeNull();
  });

  it('hiding closes an open text draft', () => {
    const { result, hide, click } = setup();
    act(() => { result.current.setDrawingTool('text'); });
    click(10);
    expect(result.current.textDraft).not.toBeNull();
    hide();
    expect(result.current.textDraft).toBeNull();
  });

  it('hiding drops a pending first point and its preview', () => {
    const { env, hide, click, result } = setup();
    act(() => { result.current.setDrawingTool('trendline'); });
    click(10);
    hide();
    expect(env.getPreview()?.state.kind).toBeNull();
    click(30);
    expect(useDrawingStore.getState().drawings.map((d) => d.id)).toEqual(['a']);
  });

  it('hiding drops pending path points, so leaving the tool creates nothing', () => {
    const { hide, click, result } = setup();
    act(() => { result.current.setDrawingTool('path'); });
    click(10);
    click(30);
    hide();
    act(() => { result.current.setDrawingTool('cursor'); });
    expect(useDrawingStore.getState().drawings.map((d) => d.id)).toEqual(['a']);
  });
});

describe('useChartDrawings (edits never write an ambiguous 00:00 UTC time)', () => {
  const ny = (day: number, h: number) => nyWallToUnix(2025, 1, day, h, 0);
  const utcDay = (day: number) => utcWallToUnix(2025, 1, day, 0, 0);
  // Extended hours 04:00 .. 19:45 ET on 01-06 .. 01-08; candle i sits at x = i * 10.
  const quarters = [6, 7, 8].flatMap((d) => Array.from({ length: 64 }, (_, i) => ny(d, 4) + i * 900));
  const daily = [6, 7, 8].map(utcDay);

  const line = (interval: Interval, t0: number, t1: number, price0 = 200): Drawing => ({
    id: 'line', symbol: 'AAPL', interval, kind: 'trendline',
    points: [{ time: t0, price: price0 }, { time: t1, price: 200 }],
    color: '#fff', width: 1, createdAt: '2025-01-08T00:00:00Z',
  });

  beforeEach(() => {
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response),
    );
  });
  afterEach(() => { jest.restoreAllMocks(); });

  function drag(drawing: Drawing, candles: number[], interval: Interval, from: [number, number], to: [number, number]) {
    useDrawingStore.setState({ drawings: [drawing] });
    const env = createMockChartEnv(candles);
    renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'AAPL',
        interval,
        candleTimes: candles,
        onToolPopover: jest.fn(),
      }),
    );
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: from[0], clientY: from[1] });
      dispatchPointer(window, 'pointermove', { clientX: to[0], clientY: to[1] });
      dispatchPointer(window, 'pointerup', { clientX: to[0], clientY: to[1] });
    });
    return useDrawingStore.getState().drawings[0].points;
  }

  it('handle drag of a 1D point on 15min onto the 19:00 ET candle stores one second past it', () => {
    // p0 (01-07) sits on that day's first candle, x = 640.
    const points = drag(line('1D', utcDay(7), utcDay(8)), quarters, '15min', [640, 200], [1240, 200]);
    expect(points).toEqual([{ time: 1736294401, price: 200 }, { time: utcDay(8), price: 200 }]);
    expect(timeToLogical(points[0].time, quarters, '15min', '1D')).toBe(124);
  });

  it('handle drag of a 15min point on 1D stores New York midnight of the dropped date', () => {
    const points = drag(line('15min', ny(6, 10), ny(7, 10), 150), daily, '1D', [10, 200], [20, 200]);
    expect(points[1]).toEqual({ time: ny(8, 0), price: 200 });
    expect(timeToLogical(points[1].time, quarters, '15min', '15min')).toBe(128); // 01-08 04:00 ET
    expect(timeToLogical(points[1].time, daily, '1D', '15min')).toBe(2);
  });

  it('a price-only drag of a 1D drawing on 15min keeps its stored times', () => {
    const points = drag(line('1D', utcDay(7), utcDay(8)), quarters, '15min', [960, 200], [960, 190]);
    expect(points).toEqual([{ time: utcDay(7), price: 210 }, { time: utcDay(8), price: 210 }]);
  });
});

describe('useChartDrawings (parallel channel)', () => {
  // 25 daily candles; in the mock chart candle i is at x = 10 i and price p at y = 400 - p.
  const days = Array.from({ length: 25 }, (_, i) => utcWallToUnix(2026, 11, 2 + i, 0, 0));
  const channel: Drawing = {
    id: 'ch', symbol: 'SPY', interval: '1D', kind: 'channel',
    points: [{ time: days[10], price: 100 }, { time: days[20], price: 110 }, { time: days[10], price: 96 }],
    color: '#fff', width: 1, createdAt: '2026-12-18T00:00:00Z',
  };

  beforeEach(() => {
    localStorage.clear();
    useDrawingStore.setState({ drawings: [] });
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response),
    );
  });
  afterEach(() => { jest.restoreAllMocks(); });

  const stored = () => useDrawingStore.getState().drawings;
  const posts = () => (global.fetch as jest.Mock).mock.calls.filter(
    ([, init]) => (init as RequestInit | undefined)?.method === 'POST',
  );

  function setup(candleTimes: number[] = days, interval: Interval = '1D') {
    const env = createMockChartEnv(candleTimes);
    const hook = renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval,
        candleTimes,
        onToolPopover: jest.fn(),
      }),
    );
    return { env, ...hook };
  }

  function drag(env: MockChartEnv, from: [number, number], to: [number, number]) {
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: from[0], clientY: from[1] });
      dispatchPointer(window, 'pointermove', { clientX: to[0], clientY: to[1] });
      dispatchPointer(window, 'pointerup', { clientX: to[0], clientY: to[1] });
    });
  }

  const click = (env: MockChartEnv, x: number, y: number) =>
    act(() => { env.click({ point: { x, y } as never, time: undefined }); });

  it('is placed with three clicks', () => {
    const { env, result } = setup();
    act(() => { result.current.setDrawingTool('channel'); });
    click(env, 100, 300);
    click(env, 200, 290);
    expect(stored()).toEqual([]);
    click(env, 150, 299);
    expect(stored()).toHaveLength(1);
    expect(stored()[0].kind).toBe('channel');
    expect(stored()[0].points).toEqual(channel.points);
  });

  it('ignores a second click on the first click\'s candle', () => {
    const { env, result } = setup();
    act(() => { result.current.setDrawingTool('channel'); });
    click(env, 100, 300);
    click(env, 102, 250);
    click(env, 200, 290);
    expect(stored()).toEqual([]);
    click(env, 150, 299);
    expect(stored()[0].points).toEqual(channel.points);
  });

  it('dragging p0 keeps the offset and points[2] follows its time', () => {
    useDrawingStore.setState({ drawings: [channel] });
    const { env } = setup();
    drag(env, [100, 300], [80, 290]);
    expect(stored()[0].points).toEqual([
      { time: days[8], price: 110 }, channel.points[1], { time: days[8], price: 106 },
    ]);
  });

  it('dragging the width handle sets the offset from the cursor', () => {
    useDrawingStore.setState({ drawings: [channel] });
    const { env } = setup();
    drag(env, [150, 299], [200, 284]);
    expect(stored()[0].points).toEqual([
      channel.points[0], channel.points[1], { time: days[10], price: 106 },
    ]);
  });

  it('a whole-body drag moves all three points and keeps the offset', () => {
    useDrawingStore.setState({ drawings: [channel] });
    const { env } = setup();
    drag(env, [120, 298], [130, 288]);
    expect(stored()[0].points).toEqual([
      { time: days[11], price: 110 }, { time: days[21], price: 120 }, { time: days[11], price: 106 },
    ]);
  });

  it('dragging p1 onto p0\'s candle leaves the points unchanged', () => {
    useDrawingStore.setState({ drawings: [channel] });
    const { env } = setup();
    (global.fetch as jest.Mock).mockClear();
    drag(env, [200, 290], [100, 250]);
    expect(stored()[0].points).toEqual(channel.points);
    expect(posts()).toHaveLength(0);
  });

  it('keeps the extend-right switch through undo, a reload and a sync', async () => {
    useDrawingStore.setState({ drawings: [channel] });
    const { env, result } = setup();
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 120, clientY: 298 });
      dispatchPointer(window, 'pointerup', { clientX: 120, clientY: 298 });
    });
    act(() => { result.current.updateSelectedDrawing({ text: channelText(true) }); });
    expect(channelExtendsRight(stored()[0])).toBe(true);
    act(() => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'z', ctrlKey: true })); });
    expect(channelExtendsRight(stored()[0])).toBe(false);
    act(() => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'y', ctrlKey: true })); });
    expect(channelExtendsRight(stored()[0])).toBe(true);

    const saved = localStorage.getItem('bamendjou:drawings')!;
    useDrawingStore.setState({ drawings: [] });
    localStorage.setItem('bamendjou:drawings', saved);
    await act(async () => { await useDrawingStore.persist.rehydrate(); });
    expect(channelExtendsRight(stored()[0])).toBe(true);

    const sent = JSON.parse((posts().at(-1)![1] as RequestInit).body as string);
    useDrawingStore.setState({ drawings: [] });
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([sent]) } as Response),
    );
    await act(async () => { await useDrawingStore.getState().syncFromBackend('SPY'); });
    expect(channelExtendsRight(stored()[0])).toBe(true);

    act(() => { result.current.updateSelectedDrawing({ text: channelText(false) }); });
    expect(channelExtendsRight(stored()[0])).toBe(false);
  });

  it('a 15min channel on 1D: width drag and extend-right change no stored point', () => {
    const at = (h: number, m: number) => nyWallToUnix(2026, 11, 3, h, m);
    const intraday: Drawing = {
      ...channel, interval: '15min',
      points: [{ time: at(10, 15), price: 100 }, { time: at(12, 15), price: 140 }, { time: at(10, 15), price: 160 }],
    };
    useDrawingStore.setState({ drawings: [intraday] });
    const { env, result } = setup();
    // Both main points are on candle 1 (x = 10); the width handle is at price 180 (y = 220).
    drag(env, [10, 220], [60, 150]);
    expect(stored()[0].points).toEqual(intraday.points);
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 280 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 280 });
    });
    expect(result.current.selectedId).toBe('ch');
    act(() => { result.current.updateSelectedDrawing({ text: channelText(true) }); });
    expect(stored()[0].points).toEqual(intraday.points);
    expect(channelExtendsRight(stored()[0])).toBe(true);
  });

  it('refuses a handle drag onto the other end\'s candle when the stored times would differ', () => {
    // Drawn on 15min, viewed on 1D: p0 keeps 10:15, a dragged p1 would take the daily candle's time.
    const intraday: Drawing = {
      ...channel, interval: '15min',
      points: [
        { time: nyWallToUnix(2026, 11, 3, 10, 15), price: 100 },
        { time: nyWallToUnix(2026, 11, 5, 10, 15), price: 140 },
        { time: nyWallToUnix(2026, 11, 3, 10, 15), price: 60 },
      ],
    };
    useDrawingStore.setState({ drawings: [intraday] });
    const { env } = setup();
    (global.fetch as jest.Mock).mockClear();
    drag(env, [30, 260], [10, 250]);
    expect(env.chartApi.applyOptions).toHaveBeenCalledWith({ handleScroll: false, handleScale: false }); // it was hit
    expect(stored()).toEqual([intraday]);
    expect(posts()).toHaveLength(0);
  });

  describe('a whole-body move that would collapse the main line onto one time', () => {
    // Friday's last candle, then Monday's.
    const hourly = [nyWallToUnix(2026, 12, 18, 15, 30), ...[9, 10, 11].map((h) => nyWallToUnix(2026, 12, 21, h, 30))];
    const saturday = nyWallToUnix(2026, 12, 19, 12, 0); // maps to Monday's first candle
    // p0 and p1 are both on candle 1 (x = 10): prices 100, 140 and, offset +60, 160 to 200.
    const collapsing: Drawing = {
      ...channel, interval: '15min',
      points: [{ time: saturday, price: 100 }, { time: hourly[1], price: 140 }, { time: saturday, price: 160 }],
    };

    it('leaves a drag\'s points unchanged and sends no POST', () => {
      useDrawingStore.setState({ drawings: [collapsing] });
      const { env } = setup(hourly, '1h');
      (global.fetch as jest.Mock).mockClear();
      drag(env, [10, 280], [20, 280]);
      expect(env.chartApi.applyOptions).toHaveBeenCalledWith({ handleScroll: false, handleScale: false }); // it was hit
      expect(stored()).toEqual([collapsing]);
      expect(posts()).toHaveLength(0);
    });

    it('creates no duplicate and sends no POST', () => {
      useDrawingStore.setState({ drawings: [collapsing] });
      const { env, result } = setup(hourly, '1h');
      act(() => {
        dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 280 });
        dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 280 });
      });
      expect(result.current.selectedId).toBe('ch');
      (global.fetch as jest.Mock).mockClear();
      act(() => { result.current.duplicateSelectedDrawing(); });
      expect(stored()).toEqual([collapsing]);
      expect(posts()).toHaveLength(0);
    });
  });
});

describe('useChartDrawings (locked drawings, #1035)', () => {
  const day0 = utcWallToUnix(2026, 12, 16, 0, 0);
  const day1 = utcWallToUnix(2026, 12, 17, 0, 0);
  const day2 = utcWallToUnix(2026, 12, 18, 0, 0);
  const days = [day0, day1, day2];

  // hline at y = 300 - (price - 100)
  const line = (id: string, price: number, over: Partial<Drawing> = {}): Drawing => ({
    id, symbol: 'AAPL', interval: '1D', kind: 'hline', points: [{ time: day0, price }],
    color: '#fff', width: 1, createdAt: '2026-12-18T00:00:00Z', ...over,
  });
  const locked = (id: string, price: number) => line(id, price, { locked: true });
  const stored = () => useDrawingStore.getState().drawings;
  const byId = (id: string) => stored().find((d) => d.id === id);
  const key = (k: string, opts: KeyboardEventInit = {}) =>
    act(() => { window.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true, ...opts })); });
  const undo = () => key('z', { ctrlKey: true });
  const redo = () => key('y', { ctrlKey: true });

  beforeEach(() => {
    useDrawingStore.setState({ drawings: [] });
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response),
    );
  });
  afterEach(() => { jest.restoreAllMocks(); });

  function setup(initial: Drawing[]) {
    useDrawingStore.setState({ drawings: initial });
    const env = createMockChartEnv(days);
    const hook = renderHook(
      ({ interval }: { interval: Interval }) =>
        useChartDrawings({
          chartApi: env.chartApi,
          mainSeries: env.mainSeries,
          symbol: 'AAPL',
          interval,
          candleTimes: days,
          onToolPopover: jest.fn(),
        }),
      { initialProps: { interval: '1D' as Interval } },
    );
    const click = (x: number, y: number) => act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: x, clientY: y });
      dispatchPointer(window, 'pointerup', { clientX: x, clientY: y });
    });
    const drag = (x: number, y: number, toX: number, toY: number) => act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: x, clientY: y });
      dispatchPointer(window, 'pointermove', { clientX: toX, clientY: toY });
      dispatchPointer(window, 'pointerup', { clientX: toX, clientY: toY });
    });
    const toggleLock = () => act(() => {
      result.current.updateSelectedDrawing({ locked: !result.current.selectedDrawing?.locked });
    });
    const { result } = hook;
    return { env, click, drag, toggleLock, ...hook };
  }

  it('a click selects a locked drawing', () => {
    const { click, result } = setup([locked('a', 200)]);
    click(10, 200);
    expect(result.current.selectedDrawing?.id).toBe('a');
  });

  it('press-and-drag on a locked drawing leaves it and the chart scrolling alone', () => {
    const { env, drag, result } = setup([locked('a', 200)]);
    drag(10, 200, 30, 150);
    expect(byId('a')!.points).toEqual([{ time: day0, price: 200 }]);
    expect(env.chartApi.applyOptions).not.toHaveBeenCalledWith({ handleScroll: false, handleScale: false });
    expect(result.current.selectedId).toBeNull();
    expect((global.fetch as jest.Mock).mock.calls.filter((c) => c[1]?.method === 'POST')).toHaveLength(0);
  });

  it('no handle of a locked two-point drawing moves', () => {
    const trend = line('t', 200, {
      kind: 'trendline', locked: true, points: [{ time: day0, price: 200 }, { time: day2, price: 200 }],
    });
    const { click, drag } = setup([trend]);
    click(0, 200);
    drag(0, 200, 10, 150);
    expect(byId('t')!.points).toEqual(trend.points);
  });

  it('the eraser leaves a locked drawing', () => {
    const { env, result } = setup([locked('a', 200)]);
    act(() => { result.current.setDrawingTool('eraser'); });
    act(() => { env.click({ point: { x: 10, y: 200 } as never }); });
    expect(stored().map((d) => d.id)).toEqual(['a']);
  });

  it('the eraser removes nothing when its first hit is a locked drawing over an unlocked one', () => {
    const { env, result } = setup([locked('a', 200), line('b', 200)]);
    act(() => { result.current.setDrawingTool('eraser'); });
    act(() => { env.click({ point: { x: 10, y: 200 } as never }); });
    expect(stored().map((d) => d.id)).toEqual(['a', 'b']);
  });

  it.each(['Delete', 'Backspace'])('the %s key leaves a locked drawing selected and stored', (k) => {
    const { click, result } = setup([locked('a', 200)]);
    click(10, 200);
    key(k);
    expect(stored().map((d) => d.id)).toEqual(['a']);
    expect(result.current.selectedId).toBe('a');
  });

  it('the edit bar Delete leaves a locked drawing', () => {
    const { click, result } = setup([locked('a', 200)]);
    click(10, 200);
    act(() => { result.current.deleteSelectedDrawing(); });
    expect(stored().map((d) => d.id)).toEqual(['a']);
  });

  it('colour stays editable, and a duplicate starts unlocked', () => {
    const { click, result } = setup([locked('a', 200)]);
    click(10, 200);
    act(() => { result.current.updateSelectedDrawing({ color: '#ff0000' }); });
    expect(byId('a')).toMatchObject({ color: '#ff0000', locked: true });
    act(() => { result.current.duplicateSelectedDrawing(); });
    expect(stored()).toHaveLength(2);
    expect(stored()[1].locked ?? false).toBe(false);
  });

  it('Clear all removes only unlocked drawings and says how many locked ones are kept', () => {
    const { result } = setup([
      line('a', 200), line('b', 210), line('c', 220), line('d', 230), line('e', 240),
      locked('x', 250), locked('y', 260),
    ]);
    act(() => { result.current.clearDrawings(); });
    expect(result.current.clearConfirm?.title).toBe(
      'Remove 5 drawings on AAPL, on every interval? 2 locked drawings are kept.',
    );
    act(() => { result.current.confirmClearDrawings(); });
    expect(stored().map((d) => d.id)).toEqual(['x', 'y']);
    undo();
    expect(stored().map((d) => d.id).sort()).toEqual(['a', 'b', 'c', 'd', 'e', 'x', 'y']);
  });

  it('Clear all uses the singular for one of each', () => {
    const { result } = setup([line('a', 200), locked('x', 250)]);
    act(() => { result.current.clearDrawings(); });
    expect(result.current.clearConfirm?.title).toBe(
      'Remove 1 drawing on AAPL, on every interval? 1 locked drawing is kept.',
    );
  });

  it('Clear all with every drawing locked opens no dialog and removes nothing', () => {
    const { result } = setup([locked('x', 250), locked('y', 260)]);
    act(() => { result.current.clearDrawings(); });
    expect(result.current.clearConfirm).toBeNull();
    expect(stored()).toHaveLength(2);
  });

  it('undo of a lock is an unlock, and redo locks again', () => {
    const { click, toggleLock } = setup([line('a', 200)]);
    click(10, 200);
    toggleLock();
    expect(byId('a')!.locked).toBe(true);
    undo();
    expect(byId('a')!.locked).toBe(false);
    redo();
    expect(byId('a')!.locked).toBe(true);
  });

  it('undo of an unlock locks again', () => {
    const { click, toggleLock } = setup([locked('a', 200)]);
    click(10, 200);
    toggleLock();
    expect(byId('a')!.locked).toBe(false);
    undo();
    expect(byId('a')!.locked).toBe(true);
  });

  // A lock that is not in this undo history, e.g. one synced from another device.
  const lockOutsideHistory = (id: string) =>
    act(() => { useDrawingStore.getState().updateDrawing(id, { locked: true }); });

  it('undo skips a move of a locked drawing and undoes the entry before it', () => {
    const { drag, click, result } = setup([line('a', 200), line('b', 150)]);
    click(10, 250);
    act(() => { result.current.updateSelectedDrawing({ color: '#00ff00' }); });
    drag(10, 200, 10, 180);
    expect(byId('a')!.points[0].price).toBe(220);
    lockOutsideHistory('a');
    undo();
    expect(byId('a')).toMatchObject({ locked: true, points: [{ time: day0, price: 220 }] });
    expect(byId('b')!.color).toBe('#fff');
    redo();
    redo();
    expect(byId('b')!.color).toBe('#00ff00');
    expect(byId('a')!.points[0].price).toBe(220);
  });

  it('undo skips the removal of a locked drawing, and redo cannot add it twice', () => {
    const { env, result } = setup([]);
    act(() => { result.current.setDrawingTool('hline'); });
    act(() => { env.click({ point: { x: 10, y: 200 } as never }); });
    const id = stored()[0].id;
    lockOutsideHistory(id);
    undo();
    redo();
    expect(stored()).toHaveLength(1);
    expect(stored()[0]).toMatchObject({ id, locked: true });
  });

  it('undo of a colour change keeps a lock made outside this history', () => {
    const { click, result } = setup([line('a', 200)]);
    click(10, 200);
    act(() => { result.current.updateSelectedDrawing({ color: '#00ff00' }); });
    lockOutsideHistory('a');
    undo();
    expect(byId('a')).toMatchObject({ color: '#fff', locked: true });
  });

  it('redo skips a delete and a Clear all of drawings that are locked now', () => {
    const { click, result } = setup([line('a', 200), line('b', 150)]);
    click(10, 200);
    key('Delete');
    undo();
    lockOutsideHistory('a');
    redo();
    expect(byId('a')).toBeDefined();

    act(() => { result.current.clearDrawings(); });
    act(() => { result.current.confirmClearDrawings(); });
    undo();
    lockOutsideHistory('b');
    redo();
    expect(stored().map((d) => d.id).sort()).toEqual(['a', 'b']);
  });

  it('a lock made on 1D shows locked on 1h', () => {
    const { click, drag, toggleLock, rerender, result } = setup([line('a', 200)]);
    click(10, 200);
    toggleLock();
    rerender({ interval: '1h' });
    expect(result.current.filteredDrawings[0].locked).toBe(true);
    click(10, 200);
    expect(result.current.selectedDrawing?.locked).toBe(true);
    drag(10, 200, 10, 150);
    expect(byId('a')!.points).toEqual([{ time: day0, price: 200 }]);
  });
});

describe('useChartDrawings (clicks in the volume/RSI pane, #1052)', () => {
  const day0 = utcWallToUnix(2026, 12, 16, 0, 0);
  const day1 = utcWallToUnix(2026, 12, 17, 0, 0);
  const day2 = utcWallToUnix(2026, 12, 18, 0, 0);
  const candles = [day0, day1, day2];

  const at = (x: number, y: number, paneIndex: number) =>
    ({ point: { x, y } as never, time: undefined, paneIndex });

  function setup(drawings: Drawing[] = []) {
    useDrawingStore.setState({ drawings });
    const env = createMockChartEnv(candles);
    const onToolPopover = jest.fn();
    const { result } = renderHook(() =>
      useChartDrawings({
        chartApi: env.chartApi,
        mainSeries: env.mainSeries,
        symbol: 'SPY',
        interval: '1D',
        candleTimes: candles,
        onToolPopover,
      }),
    );
    return { env, result, onToolPopover };
  }

  function drawingAt(kind: 'hline' | 'text', price: number): Drawing {
    return {
      id: `d-${kind}`, symbol: 'SPY', interval: '1D', kind, points: [{ time: day1, price }],
      color: '#fff', width: 1, createdAt: '2026-12-18T00:00:00Z', locked: false,
      ...(kind === 'text' ? { text: 'note' } : {}),
    };
  }

  beforeEach(() => {
    global.fetch = jest.fn(() => new Promise<Response>(() => {}));
  });

  afterEach(() => {
    useDrawingStore.setState({ drawings: [] });
    jest.restoreAllMocks();
  });

  it.each([
    'trendline', 'hline', 'rect', 'arrow', 'arrow_up', 'arrow_down', 'circle', 'path', 'text',
    'measure', 'fib', 'channel',
  ] as const)('%s: clicks in a sub-pane place nothing', (tool) => {
    const { env, result } = setup();
    act(() => { result.current.setDrawingTool(tool); });
    act(() => {
      env.click(at(0, 60, 1));
      env.click(at(10, 40, 1));
      env.click(at(20, 20, 2));
    });
    expect(result.current.textDraft).toBeNull();
    expect(env.getPreview()?.state.origin).toBeNull();
    act(() => { result.current.setDrawingTool('cursor'); }); // a path is saved here
    expect(useDrawingStore.getState().drawings).toEqual([]);
  });

  it('keeps the first point when the second click misses into a sub-pane', () => {
    const { env, result } = setup();
    act(() => { result.current.setDrawingTool('measure'); });
    act(() => {
      env.click(at(0, 200, 0));
      env.click(at(10, 40, 1));
    });
    expect(useDrawingStore.getState().drawings).toEqual([]);
    act(() => { env.click(at(20, 180, 0)); });
    expect(useDrawingStore.getState().drawings.map((d) => d.points)).toEqual([
      [{ time: day0, price: 200 }, { time: day2, price: 220 }],
    ]);
  });

  it('hides the preview line while the crosshair is in a sub-pane', () => {
    const { env, result } = setup();
    act(() => { result.current.setDrawingTool('trendline'); });
    act(() => { env.click(at(0, 200, 0)); });
    act(() => { env.crosshairMove(at(10, 150, 0)); });
    expect(env.getPreview()?.state.cursor).toEqual({ x: 10, y: 150 });
    act(() => { env.crosshairMove(at(10, 40, 1)); });
    expect(env.getPreview()?.state.cursor).toBeNull();
    expect(env.getPreview()?.state.origin).toEqual({ x: 0, y: 200 });
  });

  it.each(['alert', 'buy'] as const)('%s: opens only for a click in the price pane', (tool) => {
    const { env, result, onToolPopover } = setup();
    act(() => { result.current.setDrawingTool(tool); });
    act(() => { env.click(at(10, 40, 1)); });
    expect(onToolPopover).not.toHaveBeenCalled();
    act(() => { env.click(at(10, 200, 0)); });
    expect(onToolPopover).toHaveBeenCalledWith({ kind: tool, price: 200, time: 0 });
  });

  it('eraser: a click in a sub-pane erases nothing', () => {
    const line = drawingAt('hline', 200); // y = 200 in the price pane
    const { env, result } = setup([line]);
    act(() => { result.current.setDrawingTool('eraser'); });
    act(() => { env.click(at(10, 200, 1)); });
    expect(useDrawingStore.getState().drawings).toEqual([line]);
    act(() => { env.click(at(10, 200, 0)); });
    expect(useDrawingStore.getState().drawings).toEqual([]);
  });

  // Price 80 is y = 320: below the price pane, so the line itself is not visible there.
  it('cursor: a press in a sub-pane does not grab a drawing that lies below the price pane', () => {
    const line = drawingAt('hline', 80);
    const { env, result } = setup([line]);
    act(() => {
      dispatchPointer(env.subPane, 'pointerdown', { clientX: 10, clientY: 320 });
      dispatchPointer(window, 'pointermove', { clientX: 10, clientY: 350 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 350 });
    });
    expect(useDrawingStore.getState().drawings).toEqual([line]);
    act(() => {
      dispatchPointer(env.subPane, 'pointerdown', { clientX: 10, clientY: 320 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 320 });
    });
    expect(result.current.selectedId).toBeNull();
  });

  // The separator's grab strip overlaps the last pixels of the price pane.
  it('cursor: resizing the panes does not move a drawing under the separator', () => {
    const line = drawingAt('hline', 200);
    const { env } = setup([line]);
    act(() => {
      dispatchPointer(env.separator, 'pointerdown', { clientX: 10, clientY: 199 });
      dispatchPointer(window, 'pointermove', { clientX: 10, clientY: 140 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 140 });
    });
    expect(useDrawingStore.getState().drawings).toEqual([line]);
  });

  it('cursor: a click in a sub-pane still clears the selection', () => {
    const { env, result } = setup([drawingAt('hline', 200)]);
    act(() => {
      dispatchPointer(env.el, 'pointerdown', { clientX: 10, clientY: 200 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 200 });
    });
    expect(result.current.selectedId).toBe('d-hline');
    act(() => {
      dispatchPointer(env.subPane, 'pointerdown', { clientX: 10, clientY: 320 });
      dispatchPointer(window, 'pointerup', { clientX: 10, clientY: 320 });
    });
    expect(result.current.selectedId).toBeNull();
  });

  it('cursor: a double-click in a sub-pane opens no text editor', () => {
    const { env, result } = setup([drawingAt('text', 80)]);
    act(() => { dispatchPointer(env.subPane, 'dblclick', { clientX: 10, clientY: 320 }); });
    expect(result.current.textDraft).toBeNull();
  });
});
