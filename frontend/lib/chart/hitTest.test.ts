import { distToSegment, hitTestDrawing } from './hitTest';
import type { Drawing } from '@/types/overlays';

describe('hit-test geometry', () => {
  it('distToSegment is ~0 on the segment, large off it', () => {
    expect(distToSegment(5, 0, 0, 0, 10, 0)).toBeCloseTo(0);
    expect(distToSegment(5, 20, 0, 0, 10, 0)).toBeCloseTo(20);
  });
  it('hitTestDrawing flags an hline when cursor is near its y', () => {
    const d = { id: 'a', symbol: 'X', interval: '1D', kind: 'hline', points: [{ time: 0, price: 100 }], color: '#fff', width: 1, createdAt: '' } as Drawing;
    // toX irrelevant for hline; toY maps price 100 -> 50px
    const hit = hitTestDrawing(d, 200, 52, () => 0, () => 50, 6);
    expect(hit.hit).toBe(true);
  });
});

describe('hitTestDrawing — arrow', () => {
  const d: Drawing = {
    id: 'x', symbol: 'S', interval: '1D' as const,
    kind: 'arrow',
    points: [{ time: 0, price: 0 }, { time: 100, price: 0 }],
    color: '#fff', width: 1, createdAt: '',
  };
  const toX = (t: number) => t as number;
  const toY = (p: number) => p as number;
  it('hits near midpoint of line', () => {
    expect(hitTestDrawing(d, 50, 3, toX, toY, 8).hit).toBe(true);
  });
  it('misses far from line', () => {
    expect(hitTestDrawing(d, 50, 30, toX, toY, 8).hit).toBe(false);
  });
  it('handle p0 near first point', () => {
    expect(hitTestDrawing(d, 2, 2, toX, toY, 8).handle).toBe('p0');
  });
  it('handle p1 near second point', () => {
    expect(hitTestDrawing(d, 98, 2, toX, toY, 8).handle).toBe('p1');
  });
  it('returns { hit: false, handle: null } for degenerate arrow with only 1 point', () => {
    const single: Drawing = { ...d, points: [{ time: 0, price: 0 }] };
    expect(hitTestDrawing(single, 0, 0, toX, toY, 8)).toEqual({ hit: false, handle: null });
  });
});

describe('hitTestDrawing — trendline', () => {
  const toX = (t: number) => t as number;
  const toY = (p: number) => p as number;
  it('returns { hit: false, handle: null } for degenerate trendline with only 1 point', () => {
    const single: Drawing = {
      id: 'x', symbol: 'S', interval: '1D' as const,
      kind: 'trendline',
      points: [{ time: 0, price: 0 }],
      color: '#fff', width: 1, createdAt: '',
    };
    expect(hitTestDrawing(single, 0, 0, toX, toY, 8)).toEqual({ hit: false, handle: null });
  });
});

describe('hitTestDrawing — arrow_up', () => {
  const d: Drawing = {
    id: 'x', symbol: 'S', interval: '1D' as const,
    kind: 'arrow_up',
    points: [{ time: 50, price: 50 }],
    color: '#fff', width: 1, createdAt: '',
  };
  const toX = (t: number) => t as number;
  const toY = (p: number) => p as number;
  it('hits inside rendered triangle area (above price)', () => {
    expect(hitTestDrawing(d, 50, 38, toX, toY, 8).hit).toBe(true);
  });
  it('misses below price point (wrong direction)', () => {
    expect(hitTestDrawing(d, 50, 65, toX, toY, 8).hit).toBe(false);
  });
  it('misses far to the side', () => {
    expect(hitTestDrawing(d, 100, 38, toX, toY, 8).hit).toBe(false);
  });
});

describe('hitTestDrawing — arrow_down', () => {
  const d: Drawing = {
    id: 'x', symbol: 'S', interval: '1D' as const,
    kind: 'arrow_down',
    points: [{ time: 50, price: 50 }],
    color: '#fff', width: 1, createdAt: '',
  };
  const toX = (t: number) => t as number;
  const toY = (p: number) => p as number;
  it('hits inside rendered triangle area (below price)', () => {
    expect(hitTestDrawing(d, 50, 62, toX, toY, 8).hit).toBe(true);
  });
  it('misses above price point (wrong direction)', () => {
    expect(hitTestDrawing(d, 50, 35, toX, toY, 8).hit).toBe(false);
  });
  it('misses far to the side', () => {
    expect(hitTestDrawing(d, 100, 62, toX, toY, 8).hit).toBe(false);
  });
});

describe('hitTestDrawing — circle', () => {
  const d: Drawing = {
    id: 'x', symbol: 'S', interval: '1D' as const,
    kind: 'circle',
    points: [{ time: 100, price: 100 }, { time: 100, price: 150 }],
    color: '#fff', width: 1, createdAt: '',
  };
  const toX = (t: number) => t as number;
  const toY = (p: number) => p as number;
  it('hits near circumference (right side, tol=8)', () => {
    const res = hitTestDrawing(d, 150, 100, toX, toY, 8);
    expect(res).toEqual({ hit: true, handle: 'whole' });
  });
  it('returns handle p1 at circle perimeter handle point', () => {
    expect(hitTestDrawing(d, 100, 150, toX, toY, 8)).toEqual({ hit: true, handle: 'p1' });
    expect(hitTestDrawing(d, 104, 148, toX, toY, 8)).toEqual({ hit: true, handle: 'p1' });
  });
  it('hits at centre (inside filled area) with handle whole', () => {
    expect(hitTestDrawing(d, 100, 100, toX, toY, 8)).toEqual({ hit: true, handle: 'whole' });
  });
  it('misses well outside', () => {
    expect(hitTestDrawing(d, 200, 100, toX, toY, 8).hit).toBe(false);
  });
  it('returns { hit: false, handle: null } for degenerate circle with only 1 point', () => {
    const single: Drawing = { ...d, points: [{ time: 100, price: 100 }] };
    expect(hitTestDrawing(single, 100, 100, toX, toY, 8)).toEqual({ hit: false, handle: null });
  });
});

describe('hitTestDrawing — path', () => {
  const d: Drawing = {
    id: 'x', symbol: 'S', interval: '1D' as const,
    kind: 'path',
    points: [{ time: 0, price: 0 }, { time: 50, price: 50 }, { time: 100, price: 0 }],
    color: '#fff', width: 1, createdAt: '',
  };
  const toX = (t: number) => t as number;
  const toY = (p: number) => p as number;
  it('hits near first segment', () => {
    expect(hitTestDrawing(d, 25, 28, toX, toY, 8).hit).toBe(true);
  });
  it('hits near second segment', () => {
    expect(hitTestDrawing(d, 75, 22, toX, toY, 8).hit).toBe(true);
  });
  it('misses far from all segments', () => {
    expect(hitTestDrawing(d, 50, 80, toX, toY, 8).hit).toBe(false);
  });
  it('returns vertex handles at each path vertex before segment hit', () => {
    expect(hitTestDrawing(d, 0, 0, toX, toY, 8)).toEqual({ hit: true, handle: 'vertex:0' });
    expect(hitTestDrawing(d, 50, 50, toX, toY, 8)).toEqual({ hit: true, handle: 'vertex:1' });
    expect(hitTestDrawing(d, 102, 2, toX, toY, 8)).toEqual({ hit: true, handle: 'vertex:2' });
  });
  it('returns false for single-point path', () => {
    const single: Drawing = { ...d, points: [{ time: 0, price: 0 }] };
    expect(hitTestDrawing(single, 0, 0, toX, toY, 8)).toEqual({ hit: false, handle: null });
  });
});

describe('hitTestDrawing — rect corners', () => {
  const d: Drawing = {
    id: 'r', symbol: 'S', interval: '1D' as const,
    kind: 'rect',
    points: [{ time: 10, price: 20 }, { time: 110, price: 120 }],
    color: '#fff', width: 1, createdAt: '',
  };
  const toX = (t: number) => t;
  const toY = (p: number) => p;

  it('returns p0, p1, c01, c10 at the 4 corners and whole on borders', () => {
    expect(hitTestDrawing(d, 10, 20, toX, toY, 8)).toEqual({ hit: true, handle: 'p0' });
    expect(hitTestDrawing(d, 110, 120, toX, toY, 8)).toEqual({ hit: true, handle: 'p1' });
    expect(hitTestDrawing(d, 10, 120, toX, toY, 8)).toEqual({ hit: true, handle: 'c01' });
    expect(hitTestDrawing(d, 110, 20, toX, toY, 8)).toEqual({ hit: true, handle: 'c10' });
    expect(hitTestDrawing(d, 60, 20, toX, toY, 8)).toEqual({ hit: true, handle: 'whole' });
  });

  it('returns { hit: false, handle: null } for degenerate rect with only 1 point', () => {
    const single: Drawing = { ...d, points: [{ time: 10, price: 20 }] };
    expect(hitTestDrawing(single, 10, 20, toX, toY, 8)).toEqual({ hit: false, handle: null });
  });
});

describe('hitTestDrawing — measure', () => {
  const d: Drawing = {
    id: 'm', symbol: 'S', interval: '1D' as const,
    kind: 'measure',
    points: [{ time: 10, price: 20 }, { time: 110, price: 120 }],
    color: '#fff', width: 1, createdAt: '',
  };
  const toX = (t: number) => t;
  const toY = (p: number) => p;

  it('returns a handle at each point, whole inside the box, and nothing elsewhere', () => {
    expect(hitTestDrawing(d, 10, 20, toX, toY, 8)).toEqual({ hit: true, handle: 'p0' });
    expect(hitTestDrawing(d, 110, 120, toX, toY, 8)).toEqual({ hit: true, handle: 'p1' });
    expect(hitTestDrawing(d, 60, 70, toX, toY, 8)).toEqual({ hit: true, handle: 'whole' });
    // No corner handles, unlike a rectangle.
    expect(hitTestDrawing(d, 10, 120, toX, toY, 8)).toEqual({ hit: true, handle: 'whole' });
    expect(hitTestDrawing(d, 200, 70, toX, toY, 8).hit).toBe(false);
  });
});

describe('hitTestDrawing — fib', () => {
  // 100% at (10, 100), 0% at (110, 200): the level lines sit at y = 200 - 100 * level.
  const d: Drawing = {
    id: 'f', symbol: 'S', interval: '1D' as const,
    kind: 'fib',
    points: [{ time: 10, price: 100 }, { time: 110, price: 200 }],
    color: '#fff', width: 1, createdAt: '',
  };
  const toX = (t: number) => t;
  const toY = (p: number) => p;

  it('returns a handle at each point, whole on a level line, and misses between and beyond lines', () => {
    expect(hitTestDrawing(d, 10, 100, toX, toY, 4)).toEqual({ hit: true, handle: 'p0' });
    expect(hitTestDrawing(d, 110, 200, toX, toY, 4)).toEqual({ hit: true, handle: 'p1' });
    expect(hitTestDrawing(d, 60, 161.8, toX, toY, 4)).toEqual({ hit: true, handle: 'whole' });
    expect(hitTestDrawing(d, 60, 100, toX, toY, 4)).toEqual({ hit: true, handle: 'whole' });
    expect(hitTestDrawing(d, 60, 169, toX, toY, 4).hit).toBe(false);
    expect(hitTestDrawing(d, 130, 150, toX, toY, 4).hit).toBe(false);
  });

  it('hits an extra level only when extra levels are drawn', () => {
    expect(hitTestDrawing(d, 60, 38.2, toX, toY, 4).hit).toBe(false);
    expect(hitTestDrawing(d, 60, 38.2, toX, toY, 4, { fibExtraLevels: true })).toEqual({ hit: true, handle: 'whole' });
  });
});

describe('hitTestDrawing — channel', () => {
  // Main line (10, 100)->(110, 200), parallel 60 above it, middle 30 above.
  const d: Drawing = {
    id: 'c', symbol: 'S', interval: '1D' as const,
    kind: 'channel',
    points: [{ time: 10, price: 100 }, { time: 110, price: 200 }, { time: 10, price: 160 }],
    color: '#fff', width: 1, createdAt: '',
  };
  const toX = (t: number) => t;
  const toY = (p: number) => p;
  const hit = (x: number, y: number) => hitTestDrawing(d, x, y, toX, toY, 4);

  it('returns the three handles and whole on each of the three lines', () => {
    expect(hit(10, 100)).toEqual({ hit: true, handle: 'p0' });
    expect(hit(110, 200)).toEqual({ hit: true, handle: 'p1' });
    expect(hit(60, 210)).toEqual({ hit: true, handle: 'width' });
    expect(hit(30, 120)).toEqual({ hit: true, handle: 'whole' });
    expect(hit(30, 150)).toEqual({ hit: true, handle: 'whole' });
    expect(hit(30, 180)).toEqual({ hit: true, handle: 'whole' });
    expect(hit(30, 135).hit).toBe(false);
  });

  it('hits past p1 only when the channel extends right', () => {
    expect(hit(210, 300).hit).toBe(false);
    expect(hitTestDrawing({ ...d, text: '{"extendRight":true}' }, 210, 300, toX, toY, 4))
      .toEqual({ hit: true, handle: 'whole' });
  });
});
