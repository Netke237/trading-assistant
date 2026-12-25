import { ChannelPrimitive } from './ChannelPrimitive';
import { SelectionPrimitive } from './SelectionPrimitive';
import type { Drawing } from '@/types/overlays';

const channel: Drawing = {
  id: 'c', symbol: 'SPY', interval: '1D', kind: 'channel',
  points: [{ time: 10, price: 100 }, { time: 110, price: 200 }, { time: 10, price: 160 }],
  color: '#abcdef', width: 2, createdAt: '',
};

function draw(primitive: { attached: (p: never) => void; paneViews: () => readonly unknown[] }) {
  const lines: { points: number[][]; dash: number[]; width: number }[] = [];
  const fills: number[][][] = [];
  const arcs: number[][] = [];
  let path: number[][] = [];
  let dash: number[] = [];
  const ctx = {
    save: jest.fn(), restore: jest.fn(), closePath: jest.fn(), strokeRect: jest.fn(),
    setLineDash: (d: number[]) => { dash = d; },
    beginPath: () => { path = []; },
    moveTo: (x: number, y: number) => { path.push([x, y]); },
    lineTo: (x: number, y: number) => { path.push([x, y]); },
    arc: (x: number, y: number) => { arcs.push([x, y]); },
    fill: () => { if (path.length) fills.push(path); },
    fillStyle: '', strokeStyle: '', lineWidth: 1, globalAlpha: 1,
    stroke(this: { lineWidth: number }) {
      if (path.length) lines.push({ points: path, dash, width: this.lineWidth });
    },
  };
  primitive.attached({
    chart: {},
    series: { priceToCoordinate: (p: number) => 400 - p },
    requestUpdate: jest.fn(),
  } as never);
  (primitive.paneViews()[0] as { renderer: () => { draw: (t: never) => void } }).renderer().draw({
    useMediaCoordinateSpace: (fn: (scope: unknown) => void) =>
      fn({ context: ctx, mediaSize: { width: 800, height: 400 } }),
  } as never);
  return { lines, fills, arcs };
}

describe('ChannelPrimitive', () => {
  it('draws two solid outer lines, a thin dashed middle line and a fill between the outer lines', () => {
    const { lines, fills } = draw(new ChannelPrimitive(channel, (t) => t));
    expect(lines).toEqual([
      { points: [[10, 300], [110, 200]], dash: [], width: 2 },
      { points: [[10, 240], [110, 140]], dash: [], width: 2 },
      { points: [[10, 270], [110, 170]], dash: [4, 4], width: 1 },
    ]);
    expect(fills).toEqual([[[10, 300], [110, 200], [110, 140], [10, 240]]]);
  });

  it('extends all three lines to the right edge of the chart', () => {
    const { lines } = draw(new ChannelPrimitive({ ...channel, text: '{"extendRight":true}' }, (t) => t));
    expect(lines.map((l) => l.points[1])).toEqual([[800, -490], [800, -550], [800, -520]]);
  });

  it('is selected with handles on p0, p1 and the parallel line', () => {
    const { arcs } = draw(new SelectionPrimitive(channel, (t) => t));
    expect(arcs).toEqual([[10, 300], [110, 200], [60, 190]]);
  });
});
