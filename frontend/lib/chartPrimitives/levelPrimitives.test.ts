import { LevelZonePrimitive } from './LevelZonePrimitive';
import { TargetLinePrimitive } from './TargetLinePrimitive';

/** price -> y: 10 px per price unit, 200 at the top (price 0 at y = 2000). */
const toY = (p: number) => 2000 - p * 10;

function mockParam(requestUpdate = jest.fn(), priceToCoordinate: (p: number) => number | null = toY) {
  return {
    chart: { timeScale: () => ({ timeToCoordinate: jest.fn(() => null) }) },
    series: { priceToCoordinate: jest.fn(priceToCoordinate) },
    requestUpdate,
    paneId: '0',
  } as never;
}

function mockCtx() {
  return {
    fillStyle: '' as string,
    strokeStyle: '' as string,
    lineWidth: 0,
    font: '',
    textAlign: '',
    textBaseline: '',
    fillRect: jest.fn(),
    strokeRect: jest.fn(),
    beginPath: jest.fn(),
    moveTo: jest.fn(),
    lineTo: jest.fn(),
    stroke: jest.fn(),
    fillText: jest.fn(),
    setLineDash: jest.fn(),
    measureText: jest.fn((t: string) => ({ width: t.length * 6 })),
  };
}

function draw(prim: { paneViews(): readonly { renderer(): { draw(t: unknown): void } | null }[] }) {
  const ctx = mockCtx();
  const fills: string[] = [];
  const origFillRect = ctx.fillRect;
  ctx.fillRect = jest.fn((...args: number[]) => { fills.push(ctx.fillStyle); origFillRect(...args); });
  const target = {
    useMediaCoordinateSpace: (cb: (s: { mediaSize: { width: number; height: number }; context: unknown }) => void) =>
      cb({ mediaSize: { width: 800, height: 400 }, context: ctx }),
  };
  for (const view of prim.paneViews()) view.renderer()?.draw(target);
  return { ctx, fills };
}

function alphaOf(rgba: string): number {
  const m = rgba.match(/rgba\([^)]*,\s*([0-9.]+)\)/);
  if (!m) throw new Error(`not rgba: ${rgba}`);
  return Number(m[1]);
}

describe('LevelZonePrimitive', () => {
  it('draws nothing before attach', () => {
    const prim = new LevelZonePrimitive({ low: 105, high: 107, side: 'R', weight: 1 });
    expect(prim.paneViews()).toEqual([]);
  });

  it('draws a full-width band between the zone low and high', () => {
    const prim = new LevelZonePrimitive({ low: 105, high: 107, side: 'R', weight: 1 });
    const req = jest.fn();
    prim.attached(mockParam(req));
    expect(req).toHaveBeenCalled();
    const { ctx } = draw(prim);
    // y(107) = 930, y(105) = 950 -> top 930, height 20, x 0..800
    expect(ctx.fillRect).toHaveBeenCalledWith(0, 930, 800, 20);
  });

  it('a weaker zone is fainter than a stronger one', () => {
    const strong = new LevelZonePrimitive({ low: 94, high: 95, side: 'S', weight: 1 });
    const weak = new LevelZonePrimitive({ low: 94, high: 95, side: 'S', weight: 0.2 });
    strong.attached(mockParam());
    weak.attached(mockParam());
    const a = alphaOf(draw(strong).fills[0]);
    const b = alphaOf(draw(weak).fills[0]);
    expect(b).toBeLessThan(a);
    expect(b).toBeGreaterThan(0);
  });

  it('draws nothing when the price is off scale', () => {
    const prim = new LevelZonePrimitive({ low: 105, high: 107, side: 'R', weight: 1 });
    prim.attached(mockParam(jest.fn(), () => null));
    const { ctx } = draw(prim);
    expect(ctx.fillRect).not.toHaveBeenCalled();
  });

  it('stops drawing after detach', () => {
    const prim = new LevelZonePrimitive({ low: 105, high: 107, side: 'R', weight: 1 });
    prim.attached(mockParam());
    prim.detached();
    expect(prim.paneViews()).toEqual([]);
  });
});

describe('TargetLinePrimitive', () => {
  it('draws nothing before attach', () => {
    expect(new TargetLinePrimitive({ price: 110, label: 'x' }).paneViews()).toEqual([]);
  });

  it('draws a horizontal line at the target price with the given label', () => {
    const prim = new TargetLinePrimitive({ price: 110, label: '110 · +1.0 ATR · clear' });
    prim.attached(mockParam());
    const { ctx } = draw(prim);
    expect(ctx.moveTo).toHaveBeenCalledWith(0, 900);
    expect(ctx.lineTo).toHaveBeenCalledWith(800, 900);
    expect(ctx.stroke).toHaveBeenCalled();
    expect(ctx.fillText).toHaveBeenCalledWith('110 · +1.0 ATR · clear', expect.any(Number), expect.any(Number));
  });

  it('draws nothing when the price is off scale', () => {
    const prim = new TargetLinePrimitive({ price: 110, label: 'x' });
    prim.attached(mockParam(jest.fn(), () => null));
    const { ctx } = draw(prim);
    expect(ctx.stroke).not.toHaveBeenCalled();
    expect(ctx.fillText).not.toHaveBeenCalled();
  });

  it('stops drawing after detach', () => {
    const prim = new TargetLinePrimitive({ price: 110, label: 'x' });
    prim.attached(mockParam());
    prim.detached();
    expect(prim.paneViews()).toEqual([]);
  });
});
