import type { Logical, Time } from 'lightweight-charts';
import {
  FUTURE_REACH_CAPS,
  buildChartTimeMapper,
  buildFutureSlots,
  logicalToTime,
  nyWallToUnix,
  timeToLogical,
  unixToNyParts,
  utcDateKey,
  utcDateParts,
  utcIsoWeekKey,
  utcWallToUnix,
  type ChartTimeScaleLike,
} from './futureTime';
import { isUsTradingDay } from './marketHolidays';

const utc = (iso: string): number => Math.floor(Date.parse(iso) / 1000);

describe('futureTime helpers', () => {
  it('converts NY wall time to unix seconds and back across EST and EDT', () => {
    // Winter (EST, UTC-5)
    const estOpen = nyWallToUnix(2026, 12, 21, 9, 30, 0);
    expect(estOpen).toBe(utc('2026-12-21T14:30:00Z'));
    expect(unixToNyParts(estOpen)).toMatchObject({
      year: 2026,
      month: 12,
      day: 21,
      hour: 9,
      minute: 30,
      second: 0,
      ymd: '2026-12-21',
    });

    // Summer (EDT, UTC-4)
    const edtOpen = nyWallToUnix(2026, 7, 6, 9, 30, 0);
    expect(edtOpen).toBe(utc('2026-07-06T13:30:00Z'));
    expect(unixToNyParts(edtOpen)).toMatchObject({
      year: 2026,
      month: 7,
      day: 6,
      hour: 9,
      minute: 30,
      second: 0,
      ymd: '2026-07-06',
    });
  });

  it('handles DST spring-forward (2026-03-08) and fall-back (2026-11-01) cleanly', () => {
    // Spring-forward: Fri Mar 6 is EST, Mon Mar 9 is EDT
    expect(nyWallToUnix(2026, 3, 6, 9, 30, 0)).toBe(utc('2026-03-06T14:30:00Z'));
    expect(nyWallToUnix(2026, 3, 8, 3, 0, 0)).toBe(utc('2026-03-08T07:00:00Z'));
    expect(nyWallToUnix(2026, 3, 9, 9, 30, 0)).toBe(utc('2026-03-09T13:30:00Z'));
    expect(nyWallToUnix(2026, 3, 9, 16, 0, 0)).toBe(utc('2026-03-09T20:00:00Z'));

    // Fall-back: Fri Oct 30 is EDT, Mon Nov 2 is EST
    expect(nyWallToUnix(2026, 10, 30, 9, 30, 0)).toBe(utc('2026-10-30T13:30:00Z'));
    const fallBackAmbiguous = nyWallToUnix(2026, 11, 1, 1, 30, 0);
    expect(unixToNyParts(fallBackAmbiguous)).toMatchObject({
      year: 2026,
      month: 11,
      day: 1,
      hour: 1,
      minute: 30,
    });
    expect(nyWallToUnix(2026, 11, 2, 9, 30, 0)).toBe(utc('2026-11-02T14:30:00Z'));
    expect(nyWallToUnix(2026, 11, 2, 16, 0, 0)).toBe(utc('2026-11-02T21:00:00Z'));
  });

  it('computes UTC date keys, parts, wall timestamps, and ISO 8601 week keys across year boundaries', () => {
    const monUtc = utc('2026-12-21T00:00:00Z');
    const monNyOpen = utc('2026-12-21T14:30:00Z');

    expect(utcDateKey(monUtc)).toBe('2026-12-21');
    expect(utcDateParts(monUtc)).toMatchObject({
      year: 2026,
      month: 12,
      day: 21,
      hour: 0,
      minute: 0,
      second: 0,
      ymd: '2026-12-21',
    });
    expect(utcWallToUnix(2026, 12, 21, 0, 0, 0)).toBe(monUtc);

    // Plan R1-F1 example: both 00:00 UTC and 09:30 EST share UTC ISO week 2026-W52
    expect(utcIsoWeekKey(monUtc)).toBe('2026-W52');
    expect(utcIsoWeekKey(monNyOpen)).toBe('2026-W52');

    // Year-boundary ISO week rule (2026 has 53 ISO weeks; 2027-01-01 belongs to 2026-W53)
    expect(utcIsoWeekKey(utc('2026-12-31T00:00:00Z'))).toBe('2026-W53');
    expect(utcIsoWeekKey(utc('2027-01-01T00:00:00Z'))).toBe('2026-W53');
    expect(utcIsoWeekKey(utc('2027-01-04T00:00:00Z'))).toBe('2027-W01');
  });

  it('exposes the agreed FUTURE_REACH_CAPS', () => {
    expect(FUTURE_REACH_CAPS).toEqual({
      '1min': { kind: 'tradingDays', count: 5 },
      '5min': { kind: 'tradingDays', count: 5 },
      '15min': { kind: 'tradingDays', count: 5 },
      '1h': { kind: 'tradingDays', count: 20 },
      '4h': { kind: 'tradingDays', count: 20 },
      '1D': { kind: 'calendarYears', count: 1 },
      '1W': { kind: 'calendarYears', count: 2 },
    });
  });
});

describe('buildFutureSlots', () => {
  it('generates 1min slots strictly in [09:30, 16:00) ET for 5 trading days (1,950 slots from close)', () => {
    const lastBar = nyWallToUnix(2026, 12, 18, 16, 0, 0); // Friday close
    const slots = buildFutureSlots(lastBar, '1min');
    expect(slots).toHaveLength(5 * 390);
    expect(slots[0]).toBe(nyWallToUnix(2026, 12, 21, 9, 30, 0));
    expect(slots[389]).toBe(nyWallToUnix(2026, 12, 21, 15, 59, 0));
    // Day 5 is Mon 2026-12-28 (skips Christmas 2026-12-25)
    expect(slots[slots.length - 1]).toBe(nyWallToUnix(2026, 12, 28, 15, 59, 0));
    for (let i = 1; i < slots.length; i++) {
      expect(slots[i]).toBeGreaterThan(slots[i - 1]);
    }
  });

  it('skips weekends and MLK Jr. Day for 15min slots', () => {
    const friClose = nyWallToUnix(2026, 1, 16, 15, 45, 0); // Fri before MLK Day (2026-01-19)
    const slots = buildFutureSlots(friClose, '15min');
    expect(slots).toHaveLength(5 * 26);
    expect(slots[0]).toBe(nyWallToUnix(2026, 1, 20, 9, 30, 0)); // Tuesday!
    expect(slots[25]).toBe(nyWallToUnix(2026, 1, 20, 15, 45, 0));
  });

  it('skips weekends for 5min slots and includes remaining same-day slots', () => {
    const friMid = nyWallToUnix(2026, 12, 18, 15, 50, 0);
    const slots = buildFutureSlots(friMid, '5min');
    expect(slots[0]).toBe(nyWallToUnix(2026, 12, 18, 15, 55, 0));
    expect(slots[1]).toBe(nyWallToUnix(2026, 12, 21, 9, 30, 0));
    expect(slots).toHaveLength(1 + 5 * 78);
  });

  it('generates 1h slots at :30 ET from 09:30 through 15:30 for 20 trading days', () => {
    const friLast = nyWallToUnix(2026, 7, 10, 15, 30, 0);
    const slots = buildFutureSlots(friLast, '1h');
    expect(slots).toHaveLength(20 * 7);
    const firstDay = slots.slice(0, 7).map((t) => {
      const p = unixToNyParts(t);
      return `${String(p.hour).padStart(2, '0')}:${String(p.minute).padStart(2, '0')}`;
    });
    expect(firstDay).toEqual(['09:30', '10:30', '11:30', '12:30', '13:30', '14:30', '15:30']);
  });

  it('generates 4h UTC epoch-aligned buckets overlapping [09:30 ET, 16:00 ET): 2 in EDT, 3 in EST', () => {
    // Across fall-back weekend: Fri 2026-10-30 (EDT) -> Mon 2026-11-02 (EST)
    const thuLast = utc('2026-10-29T16:00:00Z');
    const slots = buildFutureSlots(thuLast, '4h');
    expect(slots.every((s) => s % 14400 === 0)).toBe(true);

    const friBuckets = slots
      .filter((s) => utcDateKey(s) === '2026-10-30')
      .map((s) => new Date(s * 1000).toISOString().slice(11, 16));
    expect(friBuckets).toEqual(['12:00', '16:00']); // EDT: 2 buckets

    const monBuckets = slots
      .filter((s) => utcDateKey(s) === '2026-11-02')
      .map((s) => new Date(s * 1000).toISOString().slice(11, 16));
    expect(monBuckets).toEqual(['12:00', '16:00', '20:00']); // EST: 3 buckets

    // Across spring-forward weekend: Fri 2026-03-06 (EST) -> Mon 2026-03-09 (EDT)
    const thuEstLast = utc('2026-03-05T20:00:00Z');
    const springSlots = buildFutureSlots(thuEstLast, '4h');
    expect(
      springSlots
        .filter((s) => utcDateKey(s) === '2026-03-06')
        .map((s) => new Date(s * 1000).toISOString().slice(11, 16)),
    ).toEqual(['12:00', '16:00', '20:00']);
    expect(
      springSlots
        .filter((s) => utcDateKey(s) === '2026-03-09')
        .map((s) => new Date(s * 1000).toISOString().slice(11, 16)),
    ).toEqual(['12:00', '16:00']);
  });

  it('generates 1D slots in UTC preserving 00:00 UTC and skipping weekends + Thanksgiving', () => {
    const fri = utc('2026-12-18T00:00:00Z');
    const friSlots = buildFutureSlots(fri, '1D');
    expect(utcDateKey(friSlots[0])).toBe('2026-12-21');
    expect(new Date(friSlots[0] * 1000).toISOString()).toBe('2026-12-21T00:00:00.000Z');
    expect(friSlots.every((t) => isUsTradingDay(utcDateKey(t)))).toBe(true);
    expect(utcDateKey(friSlots[friSlots.length - 1]) <= '2027-12-18').toBe(true);
    expect(utcDateKey(friSlots[friSlots.length - 1]) >= '2027-12-15').toBe(true);

    // Thanksgiving 2026-11-26 skipped
    const wed = utc('2026-11-25T00:00:00Z');
    const wedSlots = buildFutureSlots(wed, '1D');
    expect(new Date(wedSlots[0] * 1000).toISOString()).toBe('2026-11-27T00:00:00.000Z');
  });

  it('clamps leap-day 1D/1W cap cleanly (+1y/+2y from 2028-02-29)', () => {
    const leap = utc('2028-02-29T00:00:00Z');
    const dSlots = buildFutureSlots(leap, '1D');
    expect(dSlots.length).toBeGreaterThan(240);
    expect(utcDateKey(dSlots[dSlots.length - 1]) <= '2029-02-28').toBe(true);
  });

  it('generates 1W slots weekly in UTC up to +2 calendar years without duplicate ISO weeks', () => {
    const lastBar = utc('2026-12-21T00:00:00Z');
    const slots = buildFutureSlots(lastBar, '1W');
    expect(slots[0]).toBe(utc('2026-12-28T00:00:00Z'));
    expect(slots[1]).toBe(utc('2027-01-04T00:00:00Z'));
    expect(utcDateKey(slots[slots.length - 1]) <= '2028-12-21').toBe(true);
    expect(utcDateKey(slots[slots.length - 1]) >= '2028-12-14').toBe(true);

    const weeks = slots.map(utcIsoWeekKey);
    expect(new Set(weeks).size).toBe(weeks.length);
  });
});

describe('logicalToTime and timeToLogical', () => {
  it('returns null for empty candleTimes or negative logical index', () => {
    expect(logicalToTime(0, [], '1D')).toBeNull();
    expect(logicalToTime(-1, [utc('2026-12-18T00:00:00Z')], '1D')).toBeNull();
    expect(timeToLogical(utc('2026-12-18T00:00:00Z'), [], '1D')).toBeNull();
  });

  it('snaps logical indices beyond the reach cap to the last future slot across all intervals', () => {
    const base = utc('2026-12-18T00:00:00Z');
    const intraday = nyWallToUnix(2026, 12, 18, 15, 45, 0);
    const intervals = ['1min', '5min', '15min', '1h', '4h', '1D', '1W'] as const;

    for (const iv of intervals) {
      const candles = iv === '1D' || iv === '1W' ? [base] : [intraday];
      const slots = buildFutureSlots(candles[0], iv);
      expect(logicalToTime(candles.length + 99999, candles, iv)).toBe(slots[slots.length - 1]);
    }
  });

  it('returns null (never 0) for unresolvable gap or out-of-cap times; an intraday weekend time maps to the next session (D8)', () => {
    const candles = [
      utc('2026-12-17T00:00:00Z'),
      utc('2026-12-18T00:00:00Z'),
    ];
    // Saturday after last bar (not a trading day)
    expect(timeToLogical(utc('2026-12-19T00:00:00Z'), candles, '1D')).toBeNull();
    // Before first bar
    expect(timeToLogical(utc('2026-12-10T00:00:00Z'), candles, '1D')).toBeNull();
    // Beyond 1-year cap
    expect(timeToLogical(utc('2028-06-01T00:00:00Z'), candles, '1D')).toBeNull();

    // Intraday past reach cap -> null
    const friClose = nyWallToUnix(2026, 12, 18, 15, 45, 0);
    const futureSlots = buildFutureSlots(friClose, '15min');
    const pastCap = futureSlots[futureSlots.length - 1] + 900;
    expect(timeToLogical(pastCap, [friClose], '15min')).toBeNull();

    // Intraday weekend gap -> next candle: Monday 09:30, the first future slot (D8)
    const satMorning = nyWallToUnix(2026, 12, 19, 10, 0, 0);
    expect(timeToLogical(satMorning, [friClose], '15min')).toBe(1);
  });

  it('matches 1D by UTC date key and 1W by UTC ISO week key across timestamp conventions', () => {
    const dCandles = [
      utc('2026-12-17T00:00:00Z'),
      utc('2026-12-18T00:00:00Z'),
    ];
    // 09:30 EST on 2026-12-18 matches last historical bar index 1 (not future!)
    expect(timeToLogical(utc('2026-12-18T14:30:00Z'), dCandles, '1D')).toBe(1);
    // 16:00 EST on 2026-12-21 matches future slot index 2 (Mon)
    expect(timeToLogical(utc('2026-12-21T21:00:00Z'), dCandles, '1D')).toBe(2);

    const wCandles = [
      utc('2026-12-14T00:00:00Z'),
      utc('2026-12-21T00:00:00Z'),
    ];
    // Mon 09:30 EST in 2026-W52 matches historical index 1
    expect(timeToLogical(utc('2026-12-21T14:30:00Z'), wCandles, '1W')).toBe(1);
    // Wed in 2026-W53 matches future slot index 2
    expect(timeToLogical(utc('2026-12-30T14:30:00Z'), wCandles, '1W')).toBe(2);
  });

  it('keeps a future drawing pinned to its original date/time as new candles arrive', () => {
    const initialCandles = [
      utc('2026-12-17T00:00:00Z'),
      utc('2026-12-18T00:00:00Z'),
    ];
    // Drawing placed 2 trading days in the future: Tue 2026-12-22
    const targetTime = logicalToTime(3, initialCandles, '1D')!;
    expect(utcDateKey(targetTime)).toBe('2026-12-22');
    expect(timeToLogical(targetTime, initialCandles, '1D')).toBe(3);

    // Mon 2026-12-21 and Tue 2026-12-22 bars arrive
    const updatedCandles = [
      ...initialCandles,
      utc('2026-12-21T00:00:00Z'),
      utc('2026-12-22T00:00:00Z'),
    ];
    expect(timeToLogical(targetTime, updatedCandles, '1D')).toBe(3);
  });

  it('matches minor second skew on intraday future slots without crossing session gaps', () => {
    const friClose = nyWallToUnix(2026, 12, 18, 15, 55, 0);
    const monFirst = nyWallToUnix(2026, 12, 21, 9, 30, 0);
    // +15s skew pins to Mon 09:30 slot (logical index 1)
    expect(timeToLogical(monFirst + 15, [friClose], '5min')).toBe(1);
    // 300s off reaches the next slot 09:35 (logical index 2)
    expect(timeToLogical(monFirst + 300, [friClose], '5min')).toBe(2);
  });

  it('maps Tradier extended-hours historical bars 1:1 while future slots follow RTH', () => {
    const preMarket = nyWallToUnix(2026, 12, 18, 7, 15, 0);
    const rthClose = nyWallToUnix(2026, 12, 18, 15, 55, 0);
    const afterHours = nyWallToUnix(2026, 12, 18, 17, 30, 0);
    const candles = [preMarket, rthClose, afterHours];

    expect(timeToLogical(preMarket, candles, '5min')).toBe(0);
    expect(timeToLogical(afterHours, candles, '5min')).toBe(2);
    // Next future slot skips after-hours & weekend, lands on Mon 09:30 ET
    expect(logicalToTime(3, candles, '5min')).toBe(nyWallToUnix(2026, 12, 21, 9, 30, 0));
  });
});

describe('buildChartTimeMapper', () => {
  it('uses native timeScale coordinate calls first and falls back to logical mapping for future coordinates', () => {
    const candles = [
      utc('2026-12-17T00:00:00Z'),
      utc('2026-12-18T00:00:00Z'),
    ];
    const monFuture = utc('2026-12-21T00:00:00Z');

    const timeScale: ChartTimeScaleLike = {
      timeToCoordinate: jest.fn((t: Time) => (t === candles[1] ? 200 : null)),
      coordinateToTime: jest.fn((x: number) => (x === 200 ? (candles[1] as Time) : null)),
      logicalToCoordinate: jest.fn((l: Logical) => (l === 2 ? 250 : null)),
      coordinateToLogical: jest.fn((x: number) => (x === 250 ? (2 as Logical) : x === 999 ? (9999 as Logical) : null)),
    };

    const mapper = buildChartTimeMapper(timeScale, candles, '1D');

    // Historical direct hit
    expect(mapper.toX(candles[1])).toBe(200);
    expect(mapper.toTime(200)).toBe(candles[1]);

    // Future fallback via logical mapping
    expect(mapper.toX(monFuture)).toBe(250);
    expect(mapper.toTime(250)).toBe(monFuture);
    expect(mapper.toLogical(monFuture)).toBe(2);

    // Beyond cap snaps to last future slot
    const slots = buildFutureSlots(candles[1], '1D');
    expect(mapper.toTime(999)).toBe(slots[slots.length - 1]);
  });
});

describe('timeToLogical snapping rule (D8: a point drawn on one interval, viewed on another)', () => {
  const ny = (day: number, h: number, m: number) => nyWallToUnix(2026, 12, day, h, m, 0);
  // Fri 2026-12-18 and Mon 2026-12-21, 1h candles 09:30 .. 15:30
  const session = (day: number) => [9, 10, 11, 12, 13, 14, 15].map((h) => ny(day, h, 30));
  const hourly = [...session(18), ...session(21)];

  it('15min point at 10:15 viewed on 1h maps to the 09:30 candle', () => {
    expect(timeToLogical(ny(18, 10, 15), hourly, '1h')).toBe(0);
  });

  it('1h point at 10:30 viewed on 15min maps to its exact candle', () => {
    const quarter = [ny(18, 10, 0), ny(18, 10, 15), ny(18, 10, 30), ny(18, 10, 45)];
    expect(timeToLogical(ny(18, 10, 30), quarter, '15min')).toBe(2);
  });

  it('daily point dated D viewed on 1h maps to the first 1h candle of D', () => {
    expect(timeToLogical(utc('2026-12-21T00:00:00Z'), hourly, '1h')).toBe(7);
  });

  it('Saturday time viewed on 1h maps to the first candle of Monday', () => {
    expect(timeToLogical(ny(19, 10, 0), hourly, '1h')).toBe(7);
  });

  it('a future off-grid 15min time viewed on 1h maps to the future slot that contains it', () => {
    // History ends Fri 15:30; future slots are Mon 09:30 (7), 10:30 (8), 11:30 (9)
    expect(timeToLogical(ny(21, 11, 15), session(18), '1h')).toBe(8);
  });

  it('a time before the first candle is not mappable', () => {
    expect(timeToLogical(ny(18, 9, 15), hourly, '1h')).toBeNull();
  });
});

describe('buildChartTimeMapper off-grid times (D8)', () => {
  it('does not take the library coordinate for a time that is not an exact candle time', () => {
    const candles = [nyWallToUnix(2026, 12, 18, 9, 30), nyWallToUnix(2026, 12, 18, 10, 30)];
    const timeScale: ChartTimeScaleLike = {
      // the library may know the time point from another series
      timeToCoordinate: () => 999,
      coordinateToTime: () => null,
      logicalToCoordinate: (l: Logical) => (l as number) * 100,
      coordinateToLogical: () => null,
    };
    const mapper = buildChartTimeMapper(timeScale, candles, '1h');
    expect(mapper.toX(nyWallToUnix(2026, 12, 18, 10, 45))).toBe(100);
  });
});

describe('date points (drawn on 1D/1W) on intraday views with extended-hours bars', () => {
  const ny = (day: number, h: number, m: number) => nyWallToUnix(2026, 12, day, h, m, 0);
  const quarters = (day: number, fromH: number, count: number) =>
    Array.from({ length: count }, (_, i) => ny(day, fromH, 0) + i * 900);
  // Thu 12-17 after hours 16:00 .. 19:45 (indices 0..15), Fri 12-18 from 04:00 (index 16)
  const candles = [...quarters(17, 16, 16), ...quarters(18, 4, 4)];
  const friday = utc('2026-12-18T00:00:00Z'); // 19:00 ET on Thursday

  it('a 1D point maps to the first candle of its own date', () => {
    expect(timeToLogical(friday, candles, '15min', '1D')).toBe(16);
  });

  it('without the drawn-on interval the same time is the 19:00 candle of the evening before', () => {
    expect(timeToLogical(friday, candles, '15min')).toBe(12);
  });

  it('a 1W point maps to the first candle of its week Monday', () => {
    const week = [...quarters(18, 16, 16), ...quarters(21, 4, 4)];
    expect(timeToLogical(utc('2026-12-21T00:00:00Z'), week, '15min', '1W')).toBe(16);
  });

  it('a 15min-drawn point is unaffected', () => {
    expect(timeToLogical(friday, candles, '15min', '15min')).toBe(12);
  });

  it('a 1D drawing whose point was since moved to an intraday time keeps that time', () => {
    expect(timeToLogical(ny(18, 4, 30), candles, '15min', '1D')).toBe(18);
  });

  it('the mapper uses the same rule, also when the stored time is an exact candle time', () => {
    const timeScale: ChartTimeScaleLike = {
      timeToCoordinate: (t: Time) => candles.indexOf(t as unknown as number) * 10,
      coordinateToTime: () => null,
      logicalToCoordinate: (l: Logical) => (l as number) * 10,
      coordinateToLogical: () => null,
    };
    const mapper = buildChartTimeMapper(timeScale, candles, '15min');
    expect(mapper.toX(friday, '1D')).toBe(160);
    expect(mapper.toLogical(friday, '1D')).toBe(16);
    expect(mapper.toX(friday)).toBe(120);
  });
});
