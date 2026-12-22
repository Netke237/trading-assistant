import {
  buildDuplicateDrawing,
  shiftDrawingPointsByLogicalDelta,
  updateDrawingHandlePoint,
} from './drawingGeometry';
import { buildFutureSlots, nyWallToUnix, timeToLogical, utcWallToUnix } from './futureTime';
import type { Drawing } from '@/types/overlays';

describe('drawingGeometry', () => {
  // 10 trading days ending Fri 2026-12-18 (00:00 UTC)
  const candles = [
    utcWallToUnix(2026, 12, 7, 0, 0),
    utcWallToUnix(2026, 12, 8, 0, 0),
    utcWallToUnix(2026, 12, 9, 0, 0),
    utcWallToUnix(2026, 12, 10, 0, 0),
    utcWallToUnix(2026, 12, 11, 0, 0),
    utcWallToUnix(2026, 12, 14, 0, 0),
    utcWallToUnix(2026, 12, 15, 0, 0),
    utcWallToUnix(2026, 12, 16, 0, 0),
    utcWallToUnix(2026, 12, 17, 0, 0),
    utcWallToUnix(2026, 12, 18, 0, 0),
  ];
  const lastCandle = candles[candles.length - 1];
  const futureSlots = buildFutureSlots(lastCandle, '1D');

  const baseRect: Drawing = {
    id: 'r1',
    symbol: 'SPY',
    interval: '1D',
    kind: 'rect',
    points: [
      { time: candles[5], price: 100 },
      { time: candles[9], price: 120 },
    ],
    color: '#ffffff',
    width: 1,
    createdAt: '2026-12-18T00:00:00Z',
  };

  describe('shiftDrawingPointsByLogicalDelta', () => {
    it('drags a 5-bar rect across the last candle onto valid future session timestamps preserving prices and bar width', () => {
      // Shift by +3 bars: index 5 -> index 8 (candles[8]), index 9 -> index 12 (futureSlots[2])
      const shifted = shiftDrawingPointsByLogicalDelta(baseRect.points, 3, candles, '1D');
      expect(shifted).not.toBeNull();
      expect(shifted).toEqual([
        { time: candles[8], price: 100 },
        { time: futureSlots[2], price: 120 },
      ]);
    });

    it('clamps deltaLogical at the right reach cap without collapsing width', () => {
      // Rect spans logical indices 5..9 (width 4 bars). Huge +9999 delta must clamp so max lands on last future slot
      // and min lands 4 bars before it.
      const shifted = shiftDrawingPointsByLogicalDelta(baseRect.points, 9999, candles, '1D');
      expect(shifted).not.toBeNull();
      const maxFutureIdx = futureSlots.length - 1;
      expect(shifted).toEqual([
        { time: futureSlots[maxFutureIdx - 4], price: 100 },
        { time: futureSlots[maxFutureIdx], price: 120 },
      ]);
    });

    it('clamps deltaLogical at the left edge (logical 0) without collapsing width', () => {
      const shifted = shiftDrawingPointsByLogicalDelta(baseRect.points, -100, candles, '1D');
      expect(shifted).not.toBeNull();
      expect(shifted).toEqual([
        { time: candles[0], price: 100 },
        { time: candles[4], price: 120 },
      ]);
    });

    it('fails closed (returns null) when any point cannot be resolved or inputs are invalid', () => {
      const unresolvable = [
        { time: utcWallToUnix(2020, 1, 2, 0, 0), price: 100 },
        { time: candles[9], price: 120 },
      ];
      expect(shiftDrawingPointsByLogicalDelta(unresolvable, 2, candles, '1D')).toBeNull();
      expect(shiftDrawingPointsByLogicalDelta([], 2, candles, '1D')).toBeNull();
      expect(shiftDrawingPointsByLogicalDelta(baseRect.points, 2, [], '1D')).toBeNull();
      expect(shiftDrawingPointsByLogicalDelta(baseRect.points, Number.NaN, candles, '1D')).toBeNull();
    });
  });

  describe('updateDrawingHandlePoint', () => {
    it('shifts price only for hline whole drag', () => {
      const hline: Drawing = {
        id: 'h1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'hline',
        points: [{ time: candles[3], price: 105 }],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      };
      expect(updateDrawingHandlePoint(hline, 'whole', 0, 120, 7.5)).toEqual([
        { time: candles[3], price: 112.5 },
      ]);
    });

    it('returns null for non-hline whole drag', () => {
      expect(updateDrawingHandlePoint(baseRect, 'whole', candles[8], 130, 5)).toBeNull();
    });

    it('updates p0 and p1 handles preserving the opposite endpoint and any tail', () => {
      expect(updateDrawingHandlePoint(baseRect, 'p0', candles[4], 95, -5)).toEqual([
        { time: candles[4], price: 95 },
        { time: candles[9], price: 120 },
      ]);
      expect(updateDrawingHandlePoint(baseRect, 'p1', futureSlots[1], 135, 15)).toEqual([
        { time: candles[5], price: 100 },
        { time: futureSlots[1], price: 135 },
      ]);
    });

    it('updates opposite rect corners c01 and c10 independently', () => {
      // c01: (p0.time, p1.price)
      expect(updateDrawingHandlePoint(baseRect, 'c01', candles[2], 140, 20)).toEqual([
        { time: candles[2], price: 100 },
        { time: candles[9], price: 140 },
      ]);
      // c10: (p1.time, p0.price)
      expect(updateDrawingHandlePoint(baseRect, 'c10', futureSlots[2], 90, -10)).toEqual([
        { time: candles[5], price: 90 },
        { time: futureSlots[2], price: 120 },
      ]);
    });

    it('updates only the targeted path vertex for vertex:<i>', () => {
      const path: Drawing = {
        id: 'p1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'path',
        points: [
          { time: candles[1], price: 100 },
          { time: candles[3], price: 110 },
          { time: candles[5], price: 105 },
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      };
      expect(updateDrawingHandlePoint(path, 'vertex:1', futureSlots[0], 125, 15)).toEqual([
        { time: candles[1], price: 100 },
        { time: futureSlots[0], price: 125 },
        { time: candles[5], price: 105 },
      ]);
      expect(updateDrawingHandlePoint(path, 'vertex:9', futureSlots[0], 125, 15)).toBeNull();
    });

    it('updates circle p1 perimeter handle while keeping centre p0 unchanged', () => {
      const circle: Drawing = {
        id: 'c1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'circle',
        points: [
          { time: candles[2], price: 100 },
          { time: candles[4], price: 110 },
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      };
      expect(updateDrawingHandlePoint(circle, 'p1', futureSlots[1], 125, 15)).toEqual([
        { time: candles[2], price: 100 },
        { time: futureSlots[1], price: 125 },
      ]);
    });

    it('returns null for null handle or non-finite inputs', () => {
      expect(updateDrawingHandlePoint(baseRect, null, candles[2], 100, 0)).toBeNull();
      expect(updateDrawingHandlePoint(baseRect, 'p0', Number.NaN, 100, 0)).toBeNull();
      expect(updateDrawingHandlePoint(baseRect, 'p1', candles[2], Number.POSITIVE_INFINITY, 0)).toBeNull();
    });
  });

  describe('buildDuplicateDrawing', () => {
    it('preserves attributes, assigns a distinct id and createdAt, and shifts +1 logical slot when room exists', () => {
      const styledRect: Drawing = {
        ...baseRect,
        color: '#ff3366',
        width: 3,
      };
      const dup = buildDuplicateDrawing(styledRect, candles, '1D', 'dup-1', '2026-12-21T10:00:00Z');
      expect(dup).toEqual({
        ...styledRect,
        id: 'dup-1',
        createdAt: '2026-12-21T10:00:00Z',
        points: [
          { time: candles[6], price: 100 },
          { time: futureSlots[0], price: 120 },
        ],
      });
      expect(dup.id).not.toBe(styledRect.id);
    });

    it('shifts -1 logical slot when already at the right reach cap', () => {
      const maxFutureIdx = futureSlots.length - 1;
      const atCap: Drawing = {
        ...baseRect,
        points: [
          { time: futureSlots[maxFutureIdx - 2], price: 100 },
          { time: futureSlots[maxFutureIdx], price: 120 },
        ],
      };
      const dup = buildDuplicateDrawing(atCap, candles, '1D', 'dup-cap', '2026-12-21T10:00:00Z');
      expect(dup.points).toEqual([
        { time: futureSlots[maxFutureIdx - 3], price: 100 },
        { time: futureSlots[maxFutureIdx - 1], price: 120 },
      ]);
    });

    it('keeps time and shifts price slightly for hline', () => {
      const hline: Drawing = {
        id: 'h1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'hline',
        points: [{ time: candles[4], price: 200 }],
        color: '#00ffaa',
        width: 2,
        createdAt: '2026-12-18T00:00:00Z',
      };
      const dup = buildDuplicateDrawing(hline, candles, '1D', 'dup-h', '2026-12-21T10:00:00Z');
      expect(dup.id).toBe('dup-h');
      expect(dup.color).toBe('#00ffaa');
      expect(dup.width).toBe(2);
      expect(dup.points[0].time).toBe(candles[4]);
      expect(dup.points[0].price).toBeGreaterThan(200);
    });

    it('falls back to slight price offset when neither +1 nor -1 can shift time', () => {
      const singleBar = [candles[0]];
      const singleBarSlots = buildFutureSlots(candles[0], '1D');
      // Unresolvable timestamp forces shiftDrawingPointsByLogicalDelta to return null.
      const unresolvable: Drawing = {
        ...baseRect,
        points: [
          { time: utcWallToUnix(2020, 1, 2, 0, 0), price: 100 },
          { time: singleBarSlots[0], price: 120 },
        ],
      };
      const dup = buildDuplicateDrawing(unresolvable, singleBar, '1D', 'dup-fallback', '2026-12-21T10:00:00Z');
      expect(dup.points[0].time).toBe(unresolvable.points[0].time);
      expect(dup.points[0].price).toBeGreaterThan(100);
      expect(dup.points[1].price).toBeGreaterThan(120);
    });
  });
});

describe('drawingGeometry across intervals (D8)', () => {
  // Week of Mon 2026-12-14 .. Fri 2026-12-18
  const daily = [14, 15, 16, 17, 18].map((d) => utcWallToUnix(2026, 12, d, 0, 0));
  const ny = (day: number, h: number, m: number) => nyWallToUnix(2026, 12, day, h, m, 0);
  const hourly = [14, 15].flatMap((d) => [9, 10, 11, 12, 13, 14, 15].map((h) => ny(d, h, 30)));
  const drawn1h = [
    { time: ny(14, 10, 30), price: 100 },
    { time: ny(16, 14, 30), price: 120 },
  ];

  it('a price-only nudge on 1D keeps both stored 1h times exactly', () => {
    expect(shiftDrawingPointsByLogicalDelta(drawn1h, 0, daily, '1D')).toEqual(drawn1h);
  });

  it('one candle right on 1D keeps the offset into the day: Tue 10:30 to Thu 14:30', () => {
    expect(shiftDrawingPointsByLogicalDelta(drawn1h, 1, daily, '1D')).toEqual([
      { time: ny(15, 10, 30), price: 100 },
      { time: ny(17, 14, 30), price: 120 },
    ]);
  });

  it('a 15min point at 10:15 dragged one candle right on 1h lands at 11:15', () => {
    expect(shiftDrawingPointsByLogicalDelta([{ time: ny(14, 10, 15), price: 100 }], 1, hourly, '1h')).toEqual([
      { time: ny(14, 11, 15), price: 100 },
    ]);
  });

  it('a daily point dragged one candle right on 1h lands on the second 1h candle of that day', () => {
    const point = [{ time: utcWallToUnix(2026, 12, 15, 0, 0), price: 100 }];
    expect(shiftDrawingPointsByLogicalDelta(point, 1, hourly, '1h')).toEqual([
      { time: ny(15, 10, 30), price: 100 },
    ]);
  });

  it('falls back to the target candle time when the kept offset would map to another candle', () => {
    // a short candle: 10:30 is followed by 11:00
    const irregular = [ny(14, 9, 30), ny(14, 10, 30), ny(14, 11, 0), ny(14, 12, 0)];
    expect(shiftDrawingPointsByLogicalDelta([{ time: ny(14, 10, 15), price: 100 }], 1, irregular, '1h')).toEqual([
      { time: ny(14, 10, 30), price: 100 },
    ]);
  });

  const trend: Drawing = {
    id: 't1', symbol: 'SPY', interval: '1h', kind: 'trendline', points: drawn1h,
    color: '#fff', width: 1, createdAt: '2026-12-18T00:00:00Z',
  };

  it('a resize on 1D changes only the dragged point', () => {
    expect(updateDrawingHandlePoint(trend, 'p1', daily[4], 130, 0)).toEqual([
      drawn1h[0],
      { time: daily[4], price: 130 },
    ]);
  });

  it('duplicate records the viewed interval as drawn on', () => {
    expect(buildDuplicateDrawing(trend, daily, '1D', 'dup').interval).toBe('1D');
  });
});

describe('drawingGeometry: date points on intraday extended-hours bars', () => {
  const ny = (day: number, h: number, m: number) => nyWallToUnix(2026, 12, day, h, m, 0);
  const quarters = (day: number, fromH: number, count: number) =>
    Array.from({ length: count }, (_, i) => ny(day, fromH, 0) + i * 900);
  const candles = [...quarters(17, 16, 16), ...quarters(18, 4, 4)];
  const friday = utcWallToUnix(2026, 12, 18, 0, 0);

  it('a 1D point dragged one candle right lands on the second candle of its date', () => {
    expect(shiftDrawingPointsByLogicalDelta([{ time: friday, price: 100 }], 1, candles, '15min', '1D')).toEqual([
      { time: ny(18, 4, 15), price: 100 },
    ]);
  });

  it('duplicating a 1D drawing on 15min starts from its own date', () => {
    const note: Drawing = {
      id: 'n', symbol: 'SPY', interval: '1D', kind: 'text', text: 'x', points: [{ time: friday, price: 100 }],
      color: '#fff', width: 1, createdAt: '2026-12-18T00:00:00Z',
    };
    expect(buildDuplicateDrawing(note, candles, '15min', 'dup').points).toEqual([{ time: ny(18, 4, 15), price: 100 }]);
  });
});

describe('drawingGeometry: edits never write an ambiguous 00:00 UTC time', () => {
  const ny = (day: number, h: number) => nyWallToUnix(2025, 1, day, h, 0);
  const utcDay = (day: number) => utcWallToUnix(2025, 1, day, 0, 0);
  // Extended hours 04:00 .. 19:45 ET on Mon 01-06 .. Wed 01-08 (64 candles a day).
  const quarters = [6, 7, 8].flatMap((d) => Array.from({ length: 64 }, (_, i) => ny(d, 4) + i * 900));
  const daily = [6, 7, 8].map(utcDay);
  const EVENING = 1736294400; // Tue 01-07 19:00 ET, also 00:00 UTC of 01-08 (candle 124)

  const hline = (interval: Drawing['interval'], time: number): Drawing => ({
    id: 'h', symbol: 'SPY', interval, kind: 'hline', points: [{ time, price: 100 }],
    color: '#fff', width: 1, createdAt: '2025-01-08T00:00:00Z',
  });

  it('a 1D point dragged on 15min onto the 19:00 ET candle reads back as that candle', () => {
    expect(quarters[124]).toBe(EVENING);
    const moved = shiftDrawingPointsByLogicalDelta([{ time: utcDay(7), price: 100 }], 60, quarters, '15min', '1D');
    expect(moved).toEqual([{ time: 1736294401, price: 100 }]);
    expect(timeToLogical(1736294401, quarters, '15min', '1D')).toBe(124);
    expect(timeToLogical(1736294401, daily, '1D', '1D')).toBe(2); // UTC date 01-08
  });

  it('a delta of 0 returns the stored times of a 1D drawing untouched on 15min', () => {
    const points = [{ time: utcDay(7), price: 100 }, { time: utcDay(8), price: 120 }];
    expect(shiftDrawingPointsByLogicalDelta(points, 0, quarters, '15min', '1D')).toEqual(points);
  });

  it('a 15min point that falls back to the bare 1W candle time is stored as New York midnight', () => {
    const weekly = [utcDay(6), utcDay(17)]; // second bar stamped on a Friday
    const moved = shiftDrawingPointsByLogicalDelta([{ time: ny(9, 10), price: 100 }], 1, weekly, '1W', '15min');
    expect(moved).toEqual([{ time: ny(17, 0), price: 100 }]);
  });

  it('duplicating a 15min drawing on 1D keeps a 19:00 ET moment a moment', () => {
    expect(buildDuplicateDrawing(hline('15min', EVENING), daily, '1D', 'dup').points[0].time).toBe(EVENING + 1);
  });

  it('duplicating a 1D drawing on 15min keeps an unmoved date point on its date', () => {
    const time = buildDuplicateDrawing(hline('1D', utcDay(7)), quarters, '15min', 'dup').points[0].time;
    expect(time).toBe(ny(7, 0));
    expect(timeToLogical(time, quarters, '15min', '15min')).toBe(64);
  });
});
