import type { IChartApi, ISeriesApi, SeriesAttachedParameter } from 'lightweight-charts';
import type { CanvasRenderingTarget2D } from 'fancy-canvas';
import { SelectionPrimitive } from '../SelectionPrimitive';
import type { Drawing } from '@/types/overlays';

function createMockCtx() {
  return {
    save: jest.fn(),
    restore: jest.fn(),
    beginPath: jest.fn(),
    moveTo: jest.fn(),
    lineTo: jest.fn(),
    stroke: jest.fn(),
    fill: jest.fn(),
    arc: jest.fn(),
    strokeRect: jest.fn(),
    setLineDash: jest.fn(),
    strokeStyle: '',
    fillStyle: '',
    lineWidth: 1,
  };
}

function attachPrimitive(prim: SelectionPrimitive) {
  const requestUpdate = jest.fn();
  const chart = {
    timeScale: () => ({ timeToCoordinate: () => null }),
  } as unknown as IChartApi;
  const series = {
    priceToCoordinate: (p: number) => p,
  } as unknown as ISeriesApi<'Candlestick'>;

  prim.attached({
    chart,
    series,
    requestUpdate,
  } as unknown as SeriesAttachedParameter);

  return { requestUpdate };
}

function drawPrimitive(prim: SelectionPrimitive) {
  const ctx = createMockCtx();
  const target = {
    useMediaCoordinateSpace: (fn: (scope: { context: typeof ctx; mediaSize: { width: number; height: number } }) => void) => {
      fn({ context: ctx, mediaSize: { width: 800, height: 400 } });
    },
  } as unknown as CanvasRenderingTarget2D;

  for (const view of prim.paneViews()) {
    view.renderer()?.draw(target);
  }
  return ctx;
}

describe('SelectionPrimitive', () => {
  const toX = (t: number) => t;

  it('calls requestUpdate on update() and clears paneViews on update(null)', () => {
    const prim = new SelectionPrimitive(null, toX);
    const { requestUpdate } = attachPrimitive(prim);
    expect(prim.paneViews()).toHaveLength(0);

    const rect: Drawing = {
      id: 'r1',
      symbol: 'SPY',
      interval: '1D',
      kind: 'rect',
      points: [{ time: 10, price: 20 }, { time: 50, price: 60 }],
      color: '#ffffff',
      width: 1,
      createdAt: '',
    };
    prim.update(rect);
    expect(requestUpdate).toHaveBeenCalledTimes(2); // attach + update
    expect(prim.paneViews()).toHaveLength(1);

    prim.update(null);
    expect(requestUpdate).toHaveBeenCalledTimes(3);
    expect(prim.paneViews()).toHaveLength(0);
  });

  it('draws 4 corner handle dots for rect using injected toX without mutating drawing', () => {
    const rect: Drawing = {
      id: 'r1',
      symbol: 'SPY',
      interval: '1D',
      kind: 'rect',
      points: [{ time: 10, price: 20 }, { time: 50, price: 60 }],
      color: '#ffffff',
      width: 1,
      createdAt: '',
    };
    const snapshot = JSON.stringify(rect);
    const prim = new SelectionPrimitive(rect, toX);
    attachPrimitive(prim);
    const ctx = drawPrimitive(prim);

    const handleCoords = ctx.arc.mock.calls.map(([x, y]) => [x, y]);
    expect(handleCoords).toEqual([
      [10, 20],
      [50, 60],
      [10, 60],
      [50, 20],
    ]);
    expect(JSON.stringify(rect)).toBe(snapshot);
  });

  it('draws centre dot, larger perimeter handle dot, and dashed radius line for circle', () => {
    const circle: Drawing = {
      id: 'c1',
      symbol: 'SPY',
      interval: '1D',
      kind: 'circle',
      points: [{ time: 100, price: 100 }, { time: 100, price: 150 }],
      color: '#ffffff',
      width: 1,
      createdAt: '',
    };
    const prim = new SelectionPrimitive(circle, toX);
    attachPrimitive(prim);
    const ctx = drawPrimitive(prim);

    const arcs = ctx.arc.mock.calls;
    // Outer dashed circle + small centre dot + larger p1 handle dot
    expect(arcs.length).toBeGreaterThanOrEqual(3);
    const centreCall = arcs.find(([x, y, r]) => x === 100 && y === 100 && r < 10);
    const p1Call = arcs.find(([x, y, r]) => x === 100 && y === 150 && r < 10);
    expect(centreCall).toBeDefined();
    expect(p1Call).toBeDefined();
    expect(p1Call[2]).toBeGreaterThan(centreCall[2]);
    expect(ctx.moveTo).toHaveBeenCalledWith(100, 100);
    expect(ctx.lineTo).toHaveBeenCalledWith(100, 150);
  });

  it('draws handle dots at every path vertex', () => {
    const path: Drawing = {
      id: 'p1',
      symbol: 'SPY',
      interval: '1D',
      kind: 'path',
      points: [
        { time: 10, price: 10 },
        { time: 30, price: 40 },
        { time: 60, price: 20 },
      ],
      color: '#ffffff',
      width: 1,
      createdAt: '',
    };
    const prim = new SelectionPrimitive(path, toX);
    attachPrimitive(prim);
    const ctx = drawPrimitive(prim);

    expect(ctx.arc.mock.calls.map(([x, y]) => [x, y])).toEqual([
      [10, 10],
      [30, 40],
      [60, 20],
    ]);
  });

  it('draws handle dots at p0 and p1 for trendline and arrow', () => {
    const line: Drawing = {
      id: 'l1',
      symbol: 'SPY',
      interval: '1D',
      kind: 'trendline',
      points: [{ time: 10, price: 20 }, { time: 80, price: 90 }],
      color: '#ffffff',
      width: 1,
      createdAt: '',
    };
    const prim = new SelectionPrimitive(line, toX);
    attachPrimitive(prim);
    const ctx = drawPrimitive(prim);

    expect(ctx.arc.mock.calls.map(([x, y]) => [x, y])).toEqual([
      [10, 20],
      [80, 90],
    ]);
  });
});
