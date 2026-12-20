import {
  completedDailyBars,
  todayEtString,
  dailyAtr,
  findPivots,
  buildZones,
  nameZones,
  selectVisible,
  markDrawn,
  checkScale,
  MIN_DAILY_BARS,
  type Pivot,
} from './chartLevels';
import type { Candle } from './indicators';

function addDays(date: string, n: number): string {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

function bar(time: string, o: number, h: number, l: number, c: number): Candle {
  return { time, open: o, high: h, low: l, close: c, volume: 1000 };
}

/** n flat-ish daily bars ending on `last`, close 100, range 98..102 (TR = 4 -> hmm) */
function series(n: number, last = '2026-12-11', close = 100, half = 1): Candle[] {
  const out: Candle[] = [];
  for (let i = 0; i < n; i++) {
    out.push(bar(addDays(last, i - (n - 1)), close, close + half, close - half, close));
  }
  return out;
}

/** Bars from explicit highs and lows (open/close in the middle). */
function fromHL(highs: number[], lows: number[]): Candle[] {
  return highs.map((h, i) => bar(addDays('2026-01-05', i), (h + lows[i]) / 2, h, lows[i], (h + lows[i]) / 2));
}

describe('todayEtString', () => {
  it('gives the same Eastern date at 10:15 and 17:00 and late evening', () => {
    expect(todayEtString(new Date('2026-12-14T15:15:00Z'))).toBe('2026-12-14');
    expect(todayEtString(new Date('2026-12-14T22:00:00Z'))).toBe('2026-12-14');
    expect(todayEtString(new Date('2026-12-15T02:30:00Z'))).toBe('2026-12-14');
  });
});

describe('completedDailyBars', () => {
  it('excludes the bar dated today at any hour (cache fetched 10:15, read at 17:00)', () => {
    const bars = [...series(5, '2026-12-11'), bar('2026-12-14', 100, 103, 99, 101)];
    const at1015 = todayEtString(new Date('2026-12-14T15:15:00Z'));
    const at1700 = todayEtString(new Date('2026-12-14T22:00:00Z'));
    expect(completedDailyBars(bars, at1015).map(b => b.time)).not.toContain('2026-12-14');
    expect(completedDailyBars(bars, at1700).map(b => b.time)).not.toContain('2026-12-14');
    expect(completedDailyBars(bars, at1700)).toHaveLength(5);
  });

  it('on a weekend keeps Friday, drops nothing it should keep', () => {
    const bars = series(5, '2026-12-11'); // Friday
    const out = completedDailyBars(bars, '2026-12-12'); // Saturday
    expect(out).toHaveLength(5);
    expect(out[out.length - 1].time).toBe('2026-12-11');
  });

  it('drops rows with a non-finite open/high/low/close and non-date times', () => {
    const bars = [
      bar('2026-12-07', 100, 101, 99, 100),
      bar('2026-12-08', NaN, 101, 99, 100),
      bar('2026-12-09', 100, Infinity, 99, 100),
      bar('2026-12-10', 100, 101, -Infinity, 100),
      { ...bar('2026-12-11', 100, 101, 99, 100), close: undefined as unknown as number },
      { ...bar('x', 100, 101, 99, 100), time: 1765000000 },
    ];
    const out = completedDailyBars(bars, '2026-12-14');
    expect(out.map(b => b.time)).toEqual(['2026-12-07']);
  });

  it('returns bars in ascending date order', () => {
    const bars = [bar('2026-12-09', 1, 2, 1, 1), bar('2026-12-08', 1, 2, 1, 1)];
    expect(completedDailyBars(bars, '2026-12-14').map(b => b.time)).toEqual(['2026-12-08', '2026-12-09']);
  });
});

describe('dailyAtr', () => {
  it('is null with fewer than 15 bars', () => {
    expect(dailyAtr(series(14))).toBeNull();
  });
  it('is the Wilder ATR(14) of constant ranges', () => {
    expect(dailyAtr(series(30))).toBeCloseTo(2, 10);
  });
  it('is null when the ATR is 0 (flat bars)', () => {
    expect(dailyAtr(series(30, '2026-12-11', 100, 0))).toBeNull();
  });
  it('is null when the result would be NaN or Infinity', () => {
    const bars = series(30);
    bars[10] = bar(String(bars[10].time), 100, NaN, 99, 100);
    expect(dailyAtr(bars)).toBeNull();
    const inf = series(30);
    inf[10] = bar(String(inf[10].time), 100, Infinity, 99, 100);
    expect(dailyAtr(inf)).toBeNull();
  });
});

describe('findPivots', () => {
  it('needs at least 11 bars', () => {
    expect(MIN_DAILY_BARS).toBe(11);
    expect(findPivots(fromHL([1, 2, 3, 4, 5, 10, 5, 4, 3, 2], [0, 1, 2, 3, 4, 9, 4, 3, 2, 1]))).toEqual([]);
  });

  it('finds a pivot high with 5 lower bars each side and its age', () => {
    const p = findPivots(fromHL([1, 2, 3, 4, 5, 10, 5, 4, 3, 2, 1], [0, 1, 2, 3, 4, 9, 4, 3, 2, 1, 0]));
    expect(p).toEqual([{ index: 5, kind: 'high', price: 10, ageInBars: 5 }]);
  });

  it('finds a pivot low (mirror)', () => {
    const lows = [9, 8, 7, 6, 5, 1, 5, 6, 7, 8, 9];
    const p = findPivots(fromHL(lows.map(x => x + 1), lows));
    expect(p).toEqual([{ index: 5, kind: 'low', price: 1, ageInBars: 5 }]);
  });

  it('a plateau gives exactly one pivot: the first of equal highs', () => {
    const highs = [1, 2, 3, 4, 5, 10, 10, 4, 3, 2, 1];
    const p = findPivots(fromHL(highs, highs.map(x => x - 1)));
    expect(p.filter(x => x.kind === 'high')).toEqual([{ index: 5, kind: 'high', price: 10, ageInBars: 5 }]);
  });

  it('the last 5 bars never hold a pivot', () => {
    const highs = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12];
    expect(findPivots(fromHL(highs, highs.map(x => x - 1)))).toEqual([]);
  });

  it('an equal high inside the 5 bars before blocks the pivot', () => {
    const highs = [1, 2, 3, 10, 5, 10, 4, 3, 2, 1, 0, 0];
    const p = findPivots(fromHL(highs, highs.map(x => x - 1)));
    expect(p.filter(x => x.kind === 'high')).toEqual([]);
  });
});

describe('buildZones', () => {
  const pv = (price: number, ageInBars = 0, kind: 'high' | 'low' = 'high'): Pivot => ({
    index: 0,
    kind,
    price,
    ageInBars,
  });

  it('merges pivots within 0.5 ATR of the first pivot, anchored and never chained', () => {
    // atr 2 -> cluster reach 1.0 from the lowest unclustered price
    const zones = buildZones([pv(100), pv(100.8), pv(101.6)], 2);
    expect(zones).toHaveLength(1); // 101.6 is alone -> dropped by the 2-pivot rule
    expect(zones[0].low).toBe(100);
    expect(zones[0].high).toBe(100.8);
    expect(zones[0].pivotCount).toBe(2);
  });

  it('starts a second cluster at the next unclustered pivot', () => {
    const zones = buildZones([pv(100), pv(100.5), pv(101.6), pv(102.4)], 2);
    expect(zones.map(z => [z.low, z.high])).toEqual([
      [100, 100.5],
      [101.6, 102.4],
    ]);
  });

  it('a pivot exactly 0.5 ATR from the anchor joins', () => {
    const zones = buildZones([pv(100), pv(101)], 2);
    expect(zones).toHaveLength(1);
  });

  it('widens a zone narrower than 0.1 ATR symmetrically', () => {
    const [z] = buildZones([pv(100), pv(100)], 2);
    expect(z.low).toBeCloseTo(99.9, 10);
    expect(z.high).toBeCloseTo(100.1, 10);
  });

  it('needs at least 2 pivots per zone', () => {
    expect(buildZones([pv(100)], 2)).toEqual([]);
    expect(buildZones([pv(100), pv(110)], 2)).toEqual([]);
  });

  it('strength is the recency-weighted count 0.5^(age/126)', () => {
    const [z] = buildZones([pv(100, 0), pv(100.2, 126)], 2);
    expect(z.strength).toBeCloseTo(1.5, 10);
    const [old] = buildZones([pv(100, 252), pv(100.2, 252)], 2);
    expect(old.strength).toBeCloseTo(0.5, 10);
  });

  it('a zone of recent pivots is stronger than one of old pivots with the same count', () => {
    const zones = buildZones([pv(100, 200), pv(100.2, 210), pv(120, 3), pv(120.2, 5)], 2);
    const lowZone = zones.find(z => z.low < 110)!;
    const highZone = zones.find(z => z.low > 110)!;
    expect(highZone.strength).toBeGreaterThan(lowZone.strength);
  });

  it('mixes high and low pivots into one zone', () => {
    const zones = buildZones([pv(100, 0, 'high'), pv(100.4, 5, 'low')], 2);
    expect(zones).toHaveLength(1);
  });

  it('returns no zones for an invalid ATR', () => {
    for (const atr of [0, -1, NaN, Infinity]) {
      expect(buildZones([pv(100), pv(100.1)], atr)).toEqual([]);
    }
  });
});

describe('nameZones and flip naming', () => {
  const z = (low: number, high: number) => ({ low, high, pivotCount: 2, strength: 1 });

  it('names zones above price R1, R2... and below S1, S2... by distance', () => {
    const named = nameZones([z(90, 91), z(94, 95), z(105, 106), z(110, 111)], 100);
    const by = (low: number) => named.find(n => n.low === low)!.name;
    expect(by(105)).toBe('R1');
    expect(by(110)).toBe('R2');
    expect(by(94)).toBe('S1');
    expect(by(90)).toBe('S2');
  });

  it('a zone containing the price is R or S by its midpoint', () => {
    expect(nameZones([z(99, 102)], 100)[0].name).toBe('R1'); // mid 100.5 > 100
    expect(nameZones([z(98, 101)], 100)[0].name).toBe('S1'); // mid 99.5 < 100... mid 99.5
  });

  it('a crossed zone is still present and changes name from R to S', () => {
    const zone = z(105, 106);
    expect(nameZones([zone], 100)[0].name).toBe('R1');
    const after = nameZones([zone], 110);
    expect(after).toHaveLength(1);
    expect(after[0].name).toBe('S1');
  });
});

describe('selectVisible', () => {
  const z = (low: number, high: number) => ({ low, high, pivotCount: 2, strength: 1 });
  const P = 100;
  const atr = 2; // window 10

  it('shows the 2 nearest above and 2 nearest below within 5 ATR and counts the rest hidden', () => {
    const named = nameZones(
      [z(102, 103), z(104, 105), z(106, 107), z(108, 109), z(111, 112), z(97, 98), z(95, 96), z(92, 93), z(80, 81)],
      P,
    );
    const { shown, hiddenCount } = selectVisible(named, P, atr);
    expect(shown.map(s => s.name).sort()).toEqual(['R1', 'R2', 'S1', 'S2']);
    expect(hiddenCount).toBe(named.length - 4);
  });

  it('a zone exactly 5 ATR away is inside the window, one just beyond is not', () => {
    const named = nameZones([z(110, 111), z(110.5, 111)], P);
    const { shown } = selectVisible(named, P, atr);
    expect(shown.map(s => s.low)).toEqual([110]);
  });

  it('shows everything when there are few zones', () => {
    const named = nameZones([z(102, 103), z(97, 98)], P);
    const { shown, hiddenCount } = selectVisible(named, P, atr);
    expect(shown).toHaveLength(2);
    expect(hiddenCount).toBe(0);
  });

  it('shows nothing and hides nothing for no zones', () => {
    expect(selectVisible([], P, atr)).toEqual({ shown: [], hiddenCount: 0 });
  });

  it('markDrawn flags exactly the shown zones', () => {
    const named = nameZones([z(102, 103), z(150, 151)], P);
    const { shown } = selectVisible(named, P, atr);
    const marked = markDrawn(named, shown);
    expect(marked.find(m => m.low === 102)!.drawn).toBe(true);
    expect(marked.find(m => m.low === 150)!.drawn).toBe(false);
  });
});

describe('checkScale (D16)', () => {
  const closes = (xs: number[]) => xs.map((c, i) => bar(addDays('2026-01-05', i), c, c, c, c));

  it('passes a normal series with a matching live price', () => {
    expect(checkScale(closes([100, 101, 99, 100]), 100.5)).toEqual({ ok: true });
  });
  it('catches a 2:1 split inside the series', () => {
    expect(checkScale(closes([100, 100, 50, 50]), 50)).toEqual({ ok: false, reason: 'scale break' });
  });
  it('catches a bad tick', () => {
    expect(checkScale(closes([100, 100, 1000, 100]), 100)).toEqual({ ok: false, reason: 'scale break' });
  });
  it('catches a reverse split (ratio above 1.6)', () => {
    expect(checkScale(closes([50, 100, 100]), 100)).toEqual({ ok: false, reason: 'scale break' });
  });
  it('records that a 3:2 split (ratio 0.667) passes - known limit', () => {
    expect(checkScale(closes([100, 100, 66.67, 66.67]), 66.67)).toEqual({ ok: true });
  });
  it('flags a live price more than 25% from the last completed close', () => {
    expect(checkScale(closes([100, 100]), 130)).toEqual({ ok: false, reason: 'price scale mismatch' });
    expect(checkScale(closes([100, 100]), 70)).toEqual({ ok: false, reason: 'price scale mismatch' });
    expect(checkScale(closes([100, 100]), 125)).toEqual({ ok: true });
  });
  it('flags a non-finite or non-positive live price', () => {
    for (const live of [NaN, Infinity, 0, -5]) {
      expect(checkScale(closes([100, 100]), live).ok).toBe(false);
    }
  });
  it('flags an empty series', () => {
    expect(checkScale([], 100).ok).toBe(false);
  });
});
