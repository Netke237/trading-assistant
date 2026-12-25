import { FibRetracementPrimitive } from './FibRetracementPrimitive';
import { SelectionPrimitive } from './SelectionPrimitive';
import { useDrawingPrefsStore } from '@/lib/drawingPrefsStore';
import type { Drawing } from '@/types/overlays';

// price 100 (first click, 100%) at x=110, price 200 (second click, 0%) at x=10: the first click is on the right.
const fib: Drawing = {
  id: 'f', symbol: 'SPY', interval: '1D', kind: 'fib',
  points: [{ time: 110, price: 100 }, { time: 10, price: 200 }],
  color: '#abcdef', width: 1, createdAt: '',
};

function draw(toX: (t: number) => number | null = (t) => t, primitive?: { attached: (p: never) => void; paneViews: () => readonly unknown[] }) {
  const lines: { from: [number, number]; to: [number, number]; width: number; color: string }[] = [];
  const bands: number[][] = [];
  const texts: [string, number, number][] = [];
  const arcs: [number, number][] = [];
  let from: [number, number] = [0, 0];
  let to: [number, number] = [0, 0];
  const ctx = {
    save: jest.fn(), restore: jest.fn(), setLineDash: jest.fn(), closePath: jest.fn(), fill: jest.fn(), strokeRect: jest.fn(),
    beginPath: jest.fn(),
    moveTo: (x: number, y: number) => { from = [x, y]; },
    lineTo: (x: number, y: number) => { to = [x, y]; },
    arc: (x: number, y: number) => { arcs.push([x, y]); },
    fillStyle: '', strokeStyle: '', lineWidth: 1, globalAlpha: 1,
    font: '', textAlign: '', textBaseline: '',
    stroke(this: { lineWidth: number; strokeStyle: string }) {
      lines.push({ from, to, width: this.lineWidth, color: this.strokeStyle });
    },
    fillRect: (x: number, y: number, w: number, h: number) => { bands.push([x, y, w, h]); },
    fillText: (t: string, x: number, y: number) => { texts.push([t, x, y]); },
    measureText: (t: string) => ({ width: t.length * 6 }),
  };
  const prim = primitive ?? new FibRetracementPrimitive(fib, toX);
  prim.attached({
    chart: {},
    series: { priceToCoordinate: (p: number) => 400 - p },
    requestUpdate: jest.fn(),
  } as never);
  (prim.paneViews()[0] as { renderer: () => { draw: (t: never) => void } }).renderer().draw({
    useMediaCoordinateSpace: (fn: (scope: unknown) => void) =>
      fn({ context: ctx, mediaSize: { width: 800, height: 400 } }),
  } as never);
  return { lines, bands, texts, arcs };
}

beforeEach(() => {
  useDrawingPrefsStore.setState({ fibExtraLevels: false, fibZoneHighlight: true });
});

describe('FibRetracementPrimitive', () => {
  it('draws 7 lines from the left x to the right x in the drawing colour, 50% and 61.8% 1 px thicker', () => {
    const { lines } = draw();
    expect(lines).toHaveLength(7);
    expect(lines.map((l) => [l.from[0], l.to[0]])).toEqual(Array(7).fill([10, 110]));
    expect(new Set(lines.map((l) => l.color))).toEqual(new Set(['#abcdef']));
    expect(lines.map((l) => l.width)).toEqual([1, 1, 1, 2, 2, 1, 1]);
    expect(lines.map((l) => l.from[1].toFixed(1))).toEqual(['200.0', '223.6', '238.2', '250.0', '261.8', '278.6', '300.0']);
  });

  it('labels each line at its left end', () => {
    const { texts } = draw();
    expect(texts.map((t) => t[0])).toEqual([
      '0%  200.00', '23.6%  176.40', '38.2%  161.80', '50%  150.00', '61.8%  138.20', '78.6%  121.40', '100%  100.00',
    ]);
    expect(texts.every(([, x]) => x >= 10 && x < 20)).toBe(true);
  });

  it('draws 9 lines with extra levels on', () => {
    useDrawingPrefsStore.setState({ fibExtraLevels: true });
    const { texts, lines } = draw();
    expect(lines).toHaveLength(9);
    expect(texts.slice(7).map((t) => t[0])).toEqual(['127.2%  72.80', '161.8%  38.20']);
  });

  it('shades only between 50% and 61.8%, and only when zone highlight is on', () => {
    const on = draw();
    expect(on.bands).toHaveLength(1);
    const [x, y, w, h] = on.bands[0];
    expect([x, y, w, h].map((n) => n.toFixed(1))).toEqual(['10.0', '250.0', '100.0', '11.8']);

    useDrawingPrefsStore.setState({ fibZoneHighlight: false });
    expect(draw().bands).toEqual([]);
  });

  it('draws nothing when a point cannot be mapped', () => {
    const { lines, bands, texts } = draw((t) => (t === 110 ? null : t));
    expect([lines, bands, texts]).toEqual([[], [], []]);
  });

  it('asks for a redraw when a switch changes, until it is detached', () => {
    const requestUpdate = jest.fn();
    const prim = new FibRetracementPrimitive(fib);
    prim.attached({ chart: {}, series: {}, requestUpdate } as never);
    requestUpdate.mockClear();
    useDrawingPrefsStore.getState().setFibExtraLevels(true);
    expect(requestUpdate).toHaveBeenCalledTimes(1);
    prim.detached();
    useDrawingPrefsStore.getState().setFibExtraLevels(false);
    expect(requestUpdate).toHaveBeenCalledTimes(1);
  });
});

describe('SelectionPrimitive — fib', () => {
  it('shows a handle at each of the two points', () => {
    const { arcs } = draw((t) => t, new SelectionPrimitive(fib, (t) => t));
    expect(arcs).toEqual([[110, 300], [10, 200]]);
  });
});
