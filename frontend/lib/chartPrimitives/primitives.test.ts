import { HorizontalLinePrimitive } from './HorizontalLinePrimitive';
import { TrendLinePrimitive } from './TrendLinePrimitive';
import { RectanglePrimitive } from './RectanglePrimitive';
import { TextPrimitive } from './TextPrimitive';
import { ArrowPrimitive } from './ArrowPrimitive';
import { ArrowUpPrimitive } from './ArrowUpPrimitive';
import { ArrowDownPrimitive } from './ArrowDownPrimitive';
import { CirclePrimitive } from './CirclePrimitive';
import { PathPrimitive } from './PathPrimitive';
import type { Drawing } from '@/types/overlays';

const baseDrawing = (price = 100): Drawing => ({
  id: 'test', symbol: 'SPY', interval: '1D' as const,
  kind: 'hline', points: [{ time: 1000, price }],
  color: '#fff', width: 1, createdAt: '',
});

const trendDrawing = (p0 = 100, p1 = 110): Drawing => ({
  id: 'test', symbol: 'SPY', interval: '1D' as const,
  kind: 'trendline',
  points: [{ time: 1000, price: p0 }, { time: 2000, price: p1 }],
  color: '#fff', width: 1, createdAt: '',
});

const mockParam = (requestUpdate: jest.Mock) => ({
  chart: { timeScale: () => ({ timeToCoordinate: jest.fn(() => null) }) },
  series: { priceToCoordinate: jest.fn(() => null) },
  requestUpdate,
  paneId: '0',
} as never);

describe('HorizontalLinePrimitive.update()', () => {
  it('calls requestUpdate on update after attach', () => {
    const req = jest.fn();
    const prim = new HorizontalLinePrimitive(baseDrawing());
    prim.attached(mockParam(req));
    req.mockClear();
    prim.update(baseDrawing(200));
    expect(req).toHaveBeenCalledTimes(1);
  });

  it('does not throw when called before attach', () => {
    const prim = new HorizontalLinePrimitive(baseDrawing());
    expect(() => prim.update(baseDrawing(200))).not.toThrow();
  });
});

describe('TrendLinePrimitive.update()', () => {
  it('calls requestUpdate on update after attach', () => {
    const req = jest.fn();
    const prim = new TrendLinePrimitive(trendDrawing());
    prim.attached(mockParam(req));
    req.mockClear();
    prim.update(trendDrawing(150, 160));
    expect(req).toHaveBeenCalledTimes(1);
  });
});

describe('RectanglePrimitive.update()', () => {
  it('calls requestUpdate on update after attach', () => {
    const req = jest.fn();
    const d: Drawing = { ...trendDrawing(), kind: 'rect' };
    const prim = new RectanglePrimitive(d);
    prim.attached(mockParam(req));
    req.mockClear();
    prim.update({ ...d, color: '#f00' });
    expect(req).toHaveBeenCalledTimes(1);
  });
});

describe('TextPrimitive.update()', () => {
  it('calls requestUpdate on update after attach', () => {
    const req = jest.fn();
    const d: Drawing = { ...baseDrawing(), kind: 'text', text: 'hello' };
    const prim = new TextPrimitive(d);
    prim.attached(mockParam(req));
    req.mockClear();
    prim.update({ ...d, text: 'world' });
    expect(req).toHaveBeenCalledTimes(1);
  });
});

const arrowDrawing = (): Drawing => ({
  id: 'a', symbol: 'SPY', interval: '1D' as const,
  kind: 'arrow',
  points: [{ time: 1000, price: 100 }, { time: 2000, price: 110 }],
  color: '#fff', width: 1, createdAt: '',
});

const onePointDrawing = (kind: Drawing['kind']): Drawing => ({
  id: 'b', symbol: 'SPY', interval: '1D' as const,
  kind,
  points: [{ time: 1000, price: 100 }],
  color: '#fff', width: 1, createdAt: '',
});

const pathDrawing = (): Drawing => ({
  id: 'c', symbol: 'SPY', interval: '1D' as const,
  kind: 'path',
  points: [{ time: 1000, price: 100 }, { time: 2000, price: 110 }, { time: 3000, price: 105 }],
  color: '#fff', width: 1, createdAt: '',
});

describe('ArrowPrimitive.update()', () => {
  it('calls requestUpdate after attach', () => {
    const req = jest.fn();
    const prim = new ArrowPrimitive(arrowDrawing());
    prim.attached(mockParam(req));
    req.mockClear();
    prim.update(arrowDrawing());
    expect(req).toHaveBeenCalledTimes(1);
  });
  it('does not throw before attach', () => {
    const prim = new ArrowPrimitive(arrowDrawing());
    expect(() => prim.update(arrowDrawing())).not.toThrow();
  });
});

describe('ArrowUpPrimitive.update()', () => {
  it('calls requestUpdate after attach', () => {
    const req = jest.fn();
    const prim = new ArrowUpPrimitive(onePointDrawing('arrow_up'));
    prim.attached(mockParam(req));
    req.mockClear();
    prim.update(onePointDrawing('arrow_up'));
    expect(req).toHaveBeenCalledTimes(1);
  });
  it('does not throw before attach', () => {
    const prim = new ArrowUpPrimitive(onePointDrawing('arrow_up'));
    expect(() => prim.update(onePointDrawing('arrow_up'))).not.toThrow();
  });
});

describe('ArrowDownPrimitive.update()', () => {
  it('calls requestUpdate after attach', () => {
    const req = jest.fn();
    const prim = new ArrowDownPrimitive(onePointDrawing('arrow_down'));
    prim.attached(mockParam(req));
    req.mockClear();
    prim.update(onePointDrawing('arrow_down'));
    expect(req).toHaveBeenCalledTimes(1);
  });
  it('does not throw before attach', () => {
    const prim = new ArrowDownPrimitive(onePointDrawing('arrow_down'));
    expect(() => prim.update(onePointDrawing('arrow_down'))).not.toThrow();
  });
});

describe('CirclePrimitive.update()', () => {
  it('calls requestUpdate after attach', () => {
    const req = jest.fn();
    const d: Drawing = { ...arrowDrawing(), kind: 'circle' };
    const prim = new CirclePrimitive(d);
    prim.attached(mockParam(req));
    req.mockClear();
    prim.update(d);
    expect(req).toHaveBeenCalledTimes(1);
  });
  it('does not throw before attach', () => {
    const d: Drawing = { ...arrowDrawing(), kind: 'circle' };
    const prim = new CirclePrimitive(d);
    expect(() => prim.update(d)).not.toThrow();
  });
});

describe('PathPrimitive.update()', () => {
  it('calls requestUpdate after attach', () => {
    const req = jest.fn();
    const prim = new PathPrimitive(pathDrawing());
    prim.attached(mockParam(req));
    req.mockClear();
    prim.update(pathDrawing());
    expect(req).toHaveBeenCalledTimes(1);
  });
  it('does not throw with single point before attach', () => {
    const d: Drawing = { ...pathDrawing(), points: [{ time: 1000, price: 100 }] };
    const prim = new PathPrimitive(d);
    expect(() => prim.update(d)).not.toThrow();
  });
});

function makeMockCanvas() {
  const ctx = {
    strokeStyle: '',
    fillStyle: '',
    lineWidth: 0,
    font: '',
    beginPath: jest.fn(),
    moveTo: jest.fn(),
    lineTo: jest.fn(),
    stroke: jest.fn(),
    fill: jest.fn(),
    fillRect: jest.fn(),
    strokeRect: jest.fn(),
    arc: jest.fn(),
    closePath: jest.fn(),
    fillText: jest.fn(),
    measureText: jest.fn(() => ({ width: 40 })),
  };
  const target = {
    useMediaCoordinateSpace: (fn: (scope: { context: typeof ctx }) => void) => {
      fn({ context: ctx });
    },
  };
  return { ctx, target };
}

function makeRenderParam(
  timeToCoordinate: jest.Mock,
  priceToCoordinate: jest.Mock,
  requestUpdate = jest.fn(),
) {
  return {
    chart: { timeScale: () => ({ timeToCoordinate }) },
    series: { priceToCoordinate },
    requestUpdate,
    paneId: '0',
  } as never;
}

describe('Positional primitives custom toX', () => {
  const coordsByTime = new Map<number, number>([
    [1000, 250],
    [2000, 350],
    [3000, 450],
  ]);

  const cases: Array<{
    name: string;
    build: (toX?: (time: number) => number | null) => {
      attached: (p: never) => void;
      paneViews: () => readonly { renderer: () => { draw: (t: never) => void } | null }[];
    };
    expectedDrawCall: (ctx: ReturnType<typeof makeMockCanvas>['ctx']) => void;
    expectedFallbackCall: (ctx: ReturnType<typeof makeMockCanvas>['ctx']) => void;
  }> = [
    {
      name: 'TrendLinePrimitive',
      build: (toX) => new TrendLinePrimitive(trendDrawing(), toX),
      expectedDrawCall: (ctx) => {
        expect(ctx.moveTo).toHaveBeenCalledWith(250, 100);
        expect(ctx.lineTo).toHaveBeenCalledWith(350, 110);
        expect(ctx.stroke).toHaveBeenCalled();
      },
      expectedFallbackCall: (ctx) => {
        expect(ctx.moveTo).toHaveBeenCalledWith(50, 100);
        expect(ctx.lineTo).toHaveBeenCalledWith(60, 110);
      },
    },
    {
      name: 'RectanglePrimitive',
      build: (toX) => new RectanglePrimitive({ ...trendDrawing(), kind: 'rect' }, toX),
      expectedDrawCall: (ctx) => {
        expect(ctx.fillRect).toHaveBeenCalledWith(250, 100, 100, 10);
        expect(ctx.strokeRect).toHaveBeenCalledWith(250, 100, 100, 10);
      },
      expectedFallbackCall: (ctx) => {
        expect(ctx.strokeRect).toHaveBeenCalledWith(50, 100, 10, 10);
      },
    },
    {
      name: 'ArrowPrimitive',
      build: (toX) => new ArrowPrimitive(arrowDrawing(), toX),
      expectedDrawCall: (ctx) => {
        expect(ctx.moveTo).toHaveBeenCalledWith(250, 100);
        expect(ctx.lineTo).toHaveBeenCalledWith(350, 110);
        expect(ctx.fill).toHaveBeenCalled();
      },
      expectedFallbackCall: (ctx) => {
        expect(ctx.moveTo).toHaveBeenCalledWith(50, 100);
        expect(ctx.lineTo).toHaveBeenCalledWith(60, 110);
      },
    },
    {
      name: 'ArrowUpPrimitive',
      build: (toX) => new ArrowUpPrimitive(onePointDrawing('arrow_up'), toX),
      expectedDrawCall: (ctx) => {
        expect(ctx.moveTo).toHaveBeenCalledWith(250, expect.any(Number));
        expect(ctx.fill).toHaveBeenCalled();
      },
      expectedFallbackCall: (ctx) => {
        expect(ctx.moveTo).toHaveBeenCalledWith(50, expect.any(Number));
      },
    },
    {
      name: 'ArrowDownPrimitive',
      build: (toX) => new ArrowDownPrimitive(onePointDrawing('arrow_down'), toX),
      expectedDrawCall: (ctx) => {
        expect(ctx.moveTo).toHaveBeenCalledWith(250, expect.any(Number));
        expect(ctx.fill).toHaveBeenCalled();
      },
      expectedFallbackCall: (ctx) => {
        expect(ctx.moveTo).toHaveBeenCalledWith(50, expect.any(Number));
      },
    },
    {
      name: 'CirclePrimitive',
      build: (toX) => new CirclePrimitive({ ...arrowDrawing(), kind: 'circle' }, toX),
      expectedDrawCall: (ctx) => {
        expect(ctx.arc).toHaveBeenCalledWith(250, 100, Math.hypot(100, 10), 0, 2 * Math.PI);
        expect(ctx.stroke).toHaveBeenCalled();
      },
      expectedFallbackCall: (ctx) => {
        expect(ctx.arc).toHaveBeenCalledWith(50, 100, Math.hypot(10, 10), 0, 2 * Math.PI);
      },
    },
    {
      name: 'TextPrimitive',
      build: (toX) => new TextPrimitive({ ...baseDrawing(), kind: 'text', text: 'hello' }, toX),
      expectedDrawCall: (ctx) => {
        expect(ctx.fillText).toHaveBeenCalledWith('hello', 255, 97);
      },
      expectedFallbackCall: (ctx) => {
        expect(ctx.fillText).toHaveBeenCalledWith('hello', 55, 97);
      },
    },
    {
      name: 'PathPrimitive',
      build: (toX) => new PathPrimitive(pathDrawing(), toX),
      expectedDrawCall: (ctx) => {
        expect(ctx.moveTo).toHaveBeenCalledWith(250, 100);
        expect(ctx.lineTo).toHaveBeenCalledWith(350, 110);
        expect(ctx.lineTo).toHaveBeenCalledWith(450, 105);
        expect(ctx.stroke).toHaveBeenCalled();
      },
      expectedFallbackCall: (ctx) => {
        expect(ctx.moveTo).toHaveBeenCalledWith(50, 100);
        expect(ctx.lineTo).toHaveBeenCalledWith(60, 110);
        expect(ctx.lineTo).toHaveBeenCalledWith(70, 105);
      },
    },
  ];

  describe.each(cases)('$name', ({ build, expectedDrawCall, expectedFallbackCall }) => {
    it('uses custom toX instead of timeToCoordinate when provided', () => {
      const timeToCoordinate = jest.fn(() => null);
      const priceToCoordinate = jest.fn((p: number) => p);
      const customToX = jest.fn((t: number) => coordsByTime.get(t) ?? null);
      const prim = build(customToX);
      prim.attached(makeRenderParam(timeToCoordinate, priceToCoordinate));

      const { ctx, target } = makeMockCanvas();
      prim.paneViews()[0].renderer()!.draw(target as never);

      expect(customToX).toHaveBeenCalled();
      expect(timeToCoordinate).not.toHaveBeenCalled();
      expectedDrawCall(ctx);
    });

    it('falls back to timeToCoordinate when toX is omitted', () => {
      const fallbackMap = new Map<number, number>([
        [1000, 50],
        [2000, 60],
        [3000, 70],
      ]);
      const timeToCoordinate = jest.fn((t: number) => fallbackMap.get(t) ?? null);
      const priceToCoordinate = jest.fn((p: number) => p);
      const prim = build();
      prim.attached(makeRenderParam(timeToCoordinate, priceToCoordinate));

      const { ctx, target } = makeMockCanvas();
      prim.paneViews()[0].renderer()!.draw(target as never);

      expect(timeToCoordinate).toHaveBeenCalled();
      expectedFallbackCall(ctx);
    });
  });
});
