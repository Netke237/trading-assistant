import { MeasurePrimitive } from './MeasurePrimitive';
import type { Drawing } from '@/types/overlays';

const measure = (start: number, end: number): Drawing => ({
  id: 'm', symbol: 'SPY', interval: '1D', kind: 'measure',
  points: [{ time: 10, price: start }, { time: 110, price: end }],
  color: '#abcdef', width: 1, createdAt: '',
});

function draw(d: Drawing, label: [string, string] | null) {
  const fills: string[] = [];
  const strokes: string[] = [];
  const texts: string[] = [];
  const ctx = {
    save: jest.fn(), restore: jest.fn(), beginPath: jest.fn(), closePath: jest.fn(),
    moveTo: jest.fn(), lineTo: jest.fn(), setLineDash: jest.fn(),
    fillStyle: '', strokeStyle: '', lineWidth: 1, globalAlpha: 1,
    font: '', textAlign: '', textBaseline: '',
    fillRect(this: { fillStyle: string }) { fills.push(this.fillStyle); },
    fill(this: { fillStyle: string }) { fills.push(this.fillStyle); },
    stroke(this: { strokeStyle: string }) { strokes.push(this.strokeStyle); },
    fillText: (t: string) => { texts.push(t); },
    measureText: (t: string) => ({ width: t.length * 6 }),
  };
  const prim = new MeasurePrimitive(d, (t) => t, () => label);
  prim.attached({
    chart: {},
    series: {
      priceToCoordinate: (p: number) => 400 - p,
      options: () => ({ upColor: '#00aa00', downColor: '#aa0000' }),
    },
    requestUpdate: jest.fn(),
  } as never);
  prim.paneViews()[0].renderer()!.draw({
    useMediaCoordinateSpace: (fn: (scope: unknown) => void) =>
      fn({ context: ctx, mediaSize: { width: 800, height: 400 } }),
  } as never);
  return { fills, strokes, texts };
}

describe('MeasurePrimitive', () => {
  it('draws both label lines in the candle up colour for a rise, ignoring the stored colour', () => {
    const { fills, strokes, texts } = draw(measure(100, 120), ['line one', 'line two']);
    expect(texts).toEqual(['line one', 'line two']);
    expect(strokes).toContain('#00aa00');
    expect(fills).toContain('#00aa00');
    expect([...fills, ...strokes]).not.toContain('#abcdef');
    expect([...fills, ...strokes]).not.toContain('#aa0000');
  });

  it('uses the candle down colour for a fall', () => {
    const { fills, strokes } = draw(measure(347.24, 325.5), ['a', 'b']);
    expect(strokes).toContain('#aa0000');
    expect([...fills, ...strokes]).not.toContain('#00aa00');
  });

  it('draws nothing when a point cannot be mapped', () => {
    const { fills, strokes, texts } = draw(measure(100, 120), null);
    expect([fills, strokes, texts]).toEqual([[], [], []]);
  });
});
