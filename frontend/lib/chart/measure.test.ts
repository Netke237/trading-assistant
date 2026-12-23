import {
  measureColor,
  measureLabel,
  measurePriceLine,
  measureSpanLine,
} from './measure';
import { buildFutureSlots, nyWallToUnix, utcWallToUnix } from './futureTime';

const day = (y: number, m: number, d: number) => utcWallToUnix(y, m, d, 0, 0);

describe('measurePriceLine (line 1)', () => {
  it('shows a rise with a plus sign and 2 decimals', () => {
    expect(measurePriceLine(325.5, 347.24)).toBe('+21.74 (+6.68%)');
  });

  it('shows a change that rounds to zero as +0.00, never -0.00', () => {
    expect(measurePriceLine(100, 99.999)).toBe('+0.00 (+0.00%)');
  });

  it('shows a fall with an ASCII minus', () => {
    expect(measurePriceLine(347.24, 325.5)).toBe('-21.74 (-6.26%)');
  });

  it('shows the percent as missing when the start price is not positive or not finite', () => {
    expect(measurePriceLine(0, 5)).toBe('+5.00 (—)');
    expect(measurePriceLine(-10, -5)).toBe('+5.00 (—)');
    expect(measurePriceLine(Number.NaN, 5)).toBe('— (—)');
    expect(measurePriceLine(Number.POSITIVE_INFINITY, 5)).toBe('— (—)');
  });
});

describe('measureColor', () => {
  it('uses the up colour for a rise and for equal prices, the down colour for a fall', () => {
    expect(measureColor(325.5, 347.24, 'up', 'down')).toBe('up');
    expect(measureColor(100, 100, 'up', 'down')).toBe('up');
    expect(measureColor(347.24, 325.5, 'up', 'down')).toBe('down');
  });
});

describe('measureSpanLine (line 2)', () => {
  // Weekdays 2026-10-05 (Mon) .. 2026-11-06 (Fri); no NYSE holiday in between.
  const octGrid: number[] = [];
  for (let t = day(2026, 10, 5); t <= day(2026, 11, 6); t += 86400) {
    const weekday = new Date(t * 1000).getUTCDay();
    if (weekday !== 0 && weekday !== 6) octGrid.push(t);
  }

  it('on 1D counts 20 candles over 28 calendar days', () => {
    expect(measureSpanLine(day(2026, 10, 5), day(2026, 11, 2), octGrid, '1D')).toBe('20 candles, 28 days');
    // Direction does not matter.
    expect(measureSpanLine(day(2026, 11, 2), day(2026, 10, 5), octGrid, '1D')).toBe('20 candles, 28 days');
  });

  it('uses the singular for one candle and one day', () => {
    expect(measureSpanLine(day(2026, 10, 5), day(2026, 10, 6), octGrid, '1D')).toBe('1 candle, 1 day');
  });

  it('on 1h shows elapsed clock time, 9:30 to 16:00 the next day', () => {
    const grid: number[] = [];
    for (const d of [21, 22]) {
      for (let h = 9; h <= 15; h += 1) grid.push(nyWallToUnix(2026, 12, d, h, 30));
    }
    expect(
      measureSpanLine(nyWallToUnix(2026, 12, 21, 9, 30), nyWallToUnix(2026, 12, 22, 16, 0), grid, '1h'),
    ).toBe('13 candles, 30h 30m');
  });

  it('on intraday omits the hours under one hour and uses no days unit', () => {
    const grid = [0, 1, 2, 3].map((i) => nyWallToUnix(2026, 12, 21, 9, 30) + i * 900);
    expect(measureSpanLine(grid[0], grid[3], grid, '15min')).toBe('3 candles, 45m');
  });

  it('into the future counts sessions without the holiday and calendar days with it', () => {
    const last = day(2026, 12, 23);
    const grid = [day(2026, 12, 22), last];
    const end = day(2026, 12, 29);
    expect(buildFutureSlots(last, '1D')).not.toContain(day(2026, 12, 25));
    // Sessions 24, 28, 29; calendar days 23 -> 29.
    expect(measureSpanLine(last, end, grid, '1D')).toBe('3 candles, 6 days');
  });

  it('is null when a point cannot be mapped', () => {
    expect(measureSpanLine(day(2026, 1, 5), day(2026, 10, 6), octGrid, '1D')).toBeNull();
  });
});

describe('measureLabel', () => {
  const grid = [day(2026, 10, 5), day(2026, 10, 6)];
  const points = [
    { time: grid[0], price: 325.5 },
    { time: grid[1], price: 347.24 },
  ];

  it('returns both lines', () => {
    expect(measureLabel(points, grid, '1D')).toEqual(['+21.74 (+6.68%)', '1 candle, 1 day']);
  });

  it('is null when a point cannot be mapped or is missing', () => {
    expect(measureLabel([{ time: day(2026, 1, 5), price: 1 }, points[1]], grid, '1D')).toBeNull();
    expect(measureLabel([points[0]], grid, '1D')).toBeNull();
  });
});
