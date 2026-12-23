import { readFileSync } from 'fs';
import path from 'path';
import {
  channelExtendsRight,
  channelFromClicks,
  channelPixels,
  channelText,
  channelWidthPoints,
} from './channel';
import { isSavableDrawing, updateDrawingHandlePoint } from './drawingGeometry';
import { nyWallToUnix, timeToLogical, utcWallToUnix } from './futureTime';
import type { Drawing } from '@/types/overlays';

// 25 daily candles: only their order matters to the logical-unit maths.
const days = Array.from({ length: 25 }, (_, i) => utcWallToUnix(2026, 11, 2 + i, 0, 0));

const main = [{ time: days[10], price: 100 }, { time: days[20], price: 110 }];
const points = [...main, { time: days[10], price: 96 }];
const channel: Drawing = {
  id: 'c', symbol: 'SPY', interval: '1D', kind: 'channel', points,
  color: '#abcdef', width: 1, createdAt: '',
};

describe('channel offset', () => {
  it('click 3 at (15, 101) below a main line worth 105 there gives offset -4 as points[2]', () => {
    expect(channelFromClicks(main[0], main[1], { time: days[15], price: 101 }, days, '1D')).toEqual(points);
  });

  it('the middle line sits at half the offset', () => {
    const px = channelPixels(channel, (t) => timeToLogical(t, days, '1D')! * 10, (p) => 400 - p, 0)!;
    expect(px.middle).toEqual([{ x: 100, y: 302 }, { x: 200, y: 292 }]);
    expect(px.main).toEqual([{ x: 100, y: 300 }, { x: 200, y: 290 }]);
    expect(px.parallel).toEqual([{ x: 100, y: 304 }, { x: 200, y: 294 }]);
    expect(px.widthHandle).toEqual({ x: 150, y: 299 });
  });

  it('moving p0 keeps offset -4 and points[2].time follows', () => {
    expect(updateDrawingHandlePoint(channel, 'p0', days[8], 110, 0)).toEqual([
      { time: days[8], price: 110 }, main[1], { time: days[8], price: 106 },
    ]);
  });

  it('the width handle dragged to (20, 116) gives offset +6', () => {
    expect(channelWidthPoints(channel, 20, 116, days, '1D')).toEqual([
      ...main, { time: days[10], price: 106 },
    ]);
  });

  it('refuses a click 3 or a width drag that has no finite result', () => {
    expect(channelFromClicks(main[0], main[1], { time: days[15], price: NaN }, days, '1D')).toBeNull();
    expect(channelFromClicks(main[0], main[0], { time: days[15], price: 101 }, days, '1D')).toBeNull();
    expect(channelWidthPoints(channel, NaN, 116, days, '1D')).toBeNull();
  });
});

describe('channel extend right', () => {
  const toX = (t: number) => timeToLogical(t, days, '1D')! * 10;
  const toY = (p: number) => 400 - p;

  it('is off unless the text is exactly the switch', () => {
    expect(channelExtendsRight(channel)).toBe(false);
    expect(channelExtendsRight({ ...channel, text: 'nonsense' })).toBe(false);
    expect(channelExtendsRight({ ...channel, text: channelText(true) })).toBe(true);
    expect(channelText(true)).toBe('{"extendRight":true}');
    expect(channelText(false)).toBeUndefined();
  });

  it('runs all three lines to the right edge along the slope', () => {
    const px = channelPixels({ ...channel, text: channelText(true) }, toX, toY, 300)!;
    expect(px.main[1]).toEqual({ x: 300, y: 280 });
    expect(px.middle[1]).toEqual({ x: 300, y: 282 });
    expect(px.parallel[1]).toEqual({ x: 300, y: 284 });
    expect(px.widthHandle).toEqual({ x: 150, y: 299 });
  });
});

describe('channel on another interval', () => {
  // Thu 2026-12-17 and Fri 2026-12-18, 09:30 .. 15:30 ET
  const hourly = [17, 18].flatMap((d) => [9, 10, 11, 12, 13, 14, 15].map((h) => nyWallToUnix(2026, 12, d, h, 30)));
  const daily = [utcWallToUnix(2026, 12, 17, 0, 0), utcWallToUnix(2026, 12, 18, 0, 0)];

  it('a 1h channel viewed on 1D keeps the same price gap at the same dates', () => {
    const hourlyChannel: Drawing = {
      ...channel, interval: '1h',
      points: [{ time: hourly[1], price: 100 }, { time: hourly[9], price: 120 }, { time: hourly[1], price: 90 }],
    };
    const px = channelPixels(hourlyChannel, (t) => timeToLogical(t, daily, '1D', '1h')! * 10, (p) => 400 - p, 0)!;
    expect(px.main).toEqual([{ x: 0, y: 300 }, { x: 10, y: 280 }]);
    expect(px.parallel).toEqual([{ x: 0, y: 310 }, { x: 10, y: 290 }]);
  });

  it('with both main points on one candle there is no extension and the width cannot change', () => {
    const oneDay: Drawing = {
      ...channel, interval: '15min', text: channelText(true),
      points: [{ time: hourly[0], price: 100 }, { time: hourly[2], price: 120 }, { time: hourly[0], price: 90 }],
    };
    const px = channelPixels(oneDay, (t) => timeToLogical(t, daily, '1D', '15min')! * 10, (p) => 400 - p, 500)!;
    expect(px.main).toEqual([{ x: 0, y: 300 }, { x: 0, y: 280 }]);
    expect(px.parallel).toEqual([{ x: 0, y: 310 }, { x: 0, y: 290 }]);
    expect(channelWidthPoints(oneDay, 1, 150, daily, '1D')).toBeNull();
  });
});

describe('isSavableDrawing', () => {
  const cases: { name: string; accepted: boolean; drawing: Drawing }[] = JSON.parse(
    readFileSync(path.join(__dirname, '../../../backend/tests/fixtures/drawing_validation.json'), 'utf8'),
  );

  it.each(cases)('agrees with the backend validator: $name', ({ accepted, drawing }) => {
    expect(isSavableDrawing(drawing)).toBe(accepted);
  });

  it.each([NaN, Infinity, -Infinity])('refuses a %s price or time', (bad) => {
    expect(isSavableDrawing({ ...channel, points: [main[0], { time: days[20], price: bad }, points[2]] })).toBe(false);
    expect(isSavableDrawing({ ...channel, points: [main[0], { time: bad, price: 1 }, points[2]] })).toBe(false);
  });
});
