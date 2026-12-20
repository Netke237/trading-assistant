import {
  priceFromMultiple,
  validateTypedPrice,
  validateMultiple,
  priceInWindow,
  describeTarget,
  normalizeSymbolKey,
  buildTargetLines,
} from './chartTargets';
import { nameZones, selectVisible, markDrawn, type MarkedZone } from './chartLevels';
import type { DailyLevels } from './useDailyLevels';

const z = (low: number, high: number) => ({ low, high, pivotCount: 2, strength: 1 });
const drawnAll = (zs: ReturnType<typeof z>[], P: number) =>
  nameZones(zs, P).map(n => ({ ...n, drawn: true }));

describe('priceInWindow', () => {
  it('accepts 0.2x..5x of the last close inclusive and rejects others', () => {
    expect(priceInWindow(20, 100)).toBe(true);
    expect(priceInWindow(500, 100)).toBe(true);
    expect(priceInWindow(19.99, 100)).toBe(false);
    expect(priceInWindow(500.01, 100)).toBe(false);
    expect(priceInWindow(NaN, 100)).toBe(false);
    expect(priceInWindow(100, NaN)).toBe(false);
    expect(priceInWindow(100, 0)).toBe(false);
  });
});

describe('validateTypedPrice', () => {
  const ok = (v: string | number, p = 100) => validateTypedPrice(v, p);
  it('accepts a normal price and rounds to 0.01', () => {
    expect(ok('105.456')).toEqual({ ok: true, price: 105.46 });
    expect(ok(110)).toEqual({ ok: true, price: 110 });
  });
  it('rejects empty, blank, NaN, 0, negative, Infinity', () => {
    for (const v of ['', '   ', 'abc', 'NaN', '0', 0, '-5', -5, 'Infinity', Infinity, NaN]) {
      expect(ok(v).ok).toBe(false);
    }
  });
  it('rejects huge values and values outside 0.2-5x the last close', () => {
    expect(ok('1e12').ok).toBe(false);
    expect(ok('19.99').ok).toBe(false);
    expect(ok('500.01').ok).toBe(false);
    expect(ok('20').ok).toBe(true);
    expect(ok('500').ok).toBe(true);
  });
  it('rejects when the last close is unusable', () => {
    expect(validateTypedPrice('10', NaN).ok).toBe(false);
    expect(validateTypedPrice('10', 0).ok).toBe(false);
  });
  it('a price that rounds to 0 is rejected', () => {
    expect(validateTypedPrice('0.001', 0.005).ok).toBe(false);
  });
});

describe('validateMultiple', () => {
  it('accepts finite values above 0 up to 20', () => {
    for (const m of [0.5, 1, 3, 20]) expect(validateMultiple(m)).toBe(true);
  });
  it('rejects 0, negative, above 20, NaN, Infinity', () => {
    for (const m of [0, -1, 20.01, 21, NaN, Infinity]) expect(validateMultiple(m)).toBe(false);
  });
});

describe('priceFromMultiple', () => {
  it('up and down from the anchor, rounded to 0.01', () => {
    expect(priceFromMultiple(100, 2, 1.5, 'up', 100)).toBe(103);
    expect(priceFromMultiple(100, 2, 1.5, 'down', 100)).toBe(97);
  });
  it('is null when the result is not above 0 (close 8, ATR 3.5, 3x down = -2.5)', () => {
    expect(priceFromMultiple(8, 3.5, 3, 'down', 8)).toBeNull();
  });
  it('is null outside the 0.2-5x window', () => {
    expect(priceFromMultiple(100, 30, 20, 'up', 100)).toBeNull(); // 700
    expect(priceFromMultiple(100, 10, 9, 'down', 100)).toBeNull(); // 10
  });
  it('is null for ATR above price with a large multiple, 20x, bad ATR or bad multiple', () => {
    expect(priceFromMultiple(10, 12, 3, 'down', 10)).toBeNull();
    expect(priceFromMultiple(100, 5, 20, 'down', 100)).toBeNull(); // 0
    for (const atr of [0, -1, NaN, Infinity]) expect(priceFromMultiple(100, atr, 1, 'up', 100)).toBeNull();
    for (const m of [0, -1, NaN, 21]) expect(priceFromMultiple(100, 2, m, 'up', 100)).toBeNull();
    expect(priceFromMultiple(NaN, 2, 1, 'up', 100)).toBeNull();
  });
  it('the anchor may differ from the last close but the window uses the last close', () => {
    expect(priceFromMultiple(90, 2, 1, 'up', 100)).toBe(92);
    expect(priceFromMultiple(400, 2, 1, 'up', 100)).toBe(402);
    expect(priceFromMultiple(600, 2, 1, 'up', 100)).toBeNull();
  });
});

describe('describeTarget (D12)', () => {
  // P = 100, ATR = 2: R1 105-106, R2 110-111, S1 94-95, S2 90-91
  const P = 100;
  const atr = 2;
  const zones = drawnAll([z(105, 106), z(110, 111), z(94, 95), z(90, 91)], P);

  it('up, blocked by the nearest zone with low <= T', () => {
    const r = describeTarget(P, 108, atr, zones);
    expect(r.atrFromPrice).toBe(4);
    expect(r.kind).toBe('blocked');
    expect(r.zone?.name).toBe('R1');
    expect(r.relation).toContain('blocked by');
    expect(r.relation).toContain('R1');
  });
  it('up, a far target is still blocked by the NEAREST zone', () => {
    expect(describeTarget(P, 120, atr, zones).zone?.name).toBe('R1');
  });
  it('up, clear when no zone lies between, with the gap to the next zone in ATR', () => {
    const r = describeTarget(P, 104, atr, zones);
    expect(r.kind).toBe('clear');
    expect(r.gapAtr).toBeCloseTo(0.5, 10);
    expect(r.zone?.name).toBe('R1');
  });
  it('up, clear with no zone above at all has no gap', () => {
    const r = describeTarget(P, 104, atr, drawnAll([z(94, 95)], P));
    expect(r.kind).toBe('clear');
    expect(r.gapAtr).toBeNull();
    expect(r.zone).toBeNull();
  });
  it('edge tie: target exactly on the zone edge counts as reaching it', () => {
    expect(describeTarget(P, 105, atr, zones).kind).toBe('blocked');
    expect(describeTarget(P, 95, atr, zones).kind).toBe('blocked');
  });
  it('down mirrors: blocked by S1, clear with gap', () => {
    const b = describeTarget(P, 92, atr, zones);
    expect(b.kind).toBe('blocked');
    expect(b.zone?.name).toBe('S1');
    expect(b.atrFromPrice).toBe(-4);
    const c = describeTarget(P, 96, atr, zones);
    expect(c.kind).toBe('clear');
    expect(c.gapAtr).toBeCloseTo(0.5, 10);
  });
  it('inside a zone: relation is inside whatever T is', () => {
    const inP = 105.5;
    const zs = drawnAll([z(105, 106), z(110, 111), z(94, 95)], inP);
    for (const T of [120, 80, 105.7]) {
      const r = describeTarget(inP, T, atr, zs);
      expect(r.kind).toBe('inside');
      expect(r.relation).toContain('inside');
    }
  });
  it('a zone behind price never blocks (flipped zone, short or long)', () => {
    const p = 108; // 105-106 is now below price
    const zs = drawnAll([z(105, 106), z(110, 111)], p);
    const r = describeTarget(p, 109, atr, zs);
    expect(r.kind).toBe('clear');
    expect(r.zone?.low).toBe(110);
    // going down, the flipped zone is the blocker
    const d = describeTarget(p, 104, atr, zs);
    expect(d.kind).toBe('blocked');
    expect(d.zone?.low).toBe(105);
  });
  it('T == P: at price', () => {
    const r = describeTarget(P, P, atr, zones);
    expect(r.kind).toBe('at-price');
    expect(r.relation).toBe('at price');
    expect(r.atrFromPrice).toBe(0);
  });
  it('no zones at all: clear, no gap', () => {
    const r = describeTarget(P, 110, atr, []);
    expect(r.kind).toBe('clear');
    expect(r.gapAtr).toBeNull();
  });
  it('a verdict zone beyond the 5 ATR display window says (not drawn)', () => {
    const named = nameZones([z(111, 112), z(97, 98)], P); // 111 is 11 away > 10
    const { shown } = selectVisible(named, P, atr);
    const marked = markDrawn(named, shown);
    const r = describeTarget(P, 115, atr, marked);
    expect(r.kind).toBe('blocked');
    expect(r.drawn).toBe(false);
    expect(r.relation).toContain('(not drawn)');
  });
  it('a drawn verdict zone has no (not drawn) note', () => {
    expect(describeTarget(P, 108, atr, zones).relation).not.toContain('not drawn');
  });
  it('bad inputs give unavailable and null, never 0/NaN/Infinity', () => {
    const cases: [number, number, number | null][] = [
      [P, 108, null],
      [P, 108, 0],
      [P, 108, NaN],
      [P, 108, Infinity],
      [P, NaN, atr],
      [NaN, 108, atr],
      [P, Infinity, atr],
    ];
    for (const [p, t, a] of cases) {
      const r = describeTarget(p, t, a, zones);
      expect(r.kind).toBe('unavailable');
      expect(r.atrFromPrice).toBeNull();
      expect(r.relation).toBe('unavailable');
    }
  });
});

describe('normalizeSymbolKey (D14)', () => {
  it('upper-cases and accepts class shares, hyphens and index carets', () => {
    expect(normalizeSymbolKey('BRK.B')).toBe('BRK.B');
    expect(normalizeSymbolKey('brk.b')).toBe('BRK.B');
    expect(normalizeSymbolKey('BF-B')).toBe('BF-B');
    expect(normalizeSymbolKey('^SPX')).toBe('^SPX');
    expect(normalizeSymbolKey(' aapl ')).toBe('AAPL');
  });
  it('drops junk', () => {
    for (const s of ['', 'A B', '$$', '1AB', 'TOOLONGSYMBOL1', '^^SPX', '__proto__', 'A/B', '<b>', '^']) {
      expect(normalizeSymbolKey(s)).toBeNull();
    }
    expect(normalizeSymbolKey(null)).toBeNull();
    expect(normalizeSymbolKey(undefined)).toBeNull();
    expect(normalizeSymbolKey(5 as unknown as string)).toBeNull();
  });
  it('accepts a 10-character body and rejects 11', () => {
    expect(normalizeSymbolKey('ABCDEFGHIJ')).toBe('ABCDEFGHIJ');
    expect(normalizeSymbolKey('ABCDEFGHIJK')).toBeNull();
  });
});

describe('buildTargetLines', () => {
  const mkZone = (low: number, high: number, name: string, drawn: boolean, strength = 1): MarkedZone => {
    const side = name[0] as 'R' | 'S';
    return { low, high, name, side, distance: side === 'R' ? low - 100 : 100 - high, pivotCount: 2, strength, drawn };
  };
  const R1 = mkZone(104, 105, 'R1', true, 2);
  const R2 = mkZone(130, 131, 'R2', false, 0.5);
  const S1 = mkZone(95, 96, 'S1', true, 1);
  const OK: DailyLevels = {
    status: 'ok',
    zones: [S1, R1, R2],
    shown: [S1, R1],
    hiddenCount: 1,
    atr: 2,
    lastDailyClose: 100,
  };

  it('labels a target with its ATR distance and the D12 verdict over all zones', () => {
    const out = buildTargetLines(OK, 100, [
      { id: 'a', price: 106, source: 'multiple' },
      { id: 'b', price: 140, source: 'saved' },
      { id: 'c', price: 102, source: 'multiple' },
    ]);
    expect(out.hiddenCount).toBe(0);
    expect(out.lines.map(l => l.label)).toEqual([
      '106.00 · +3.0 ATR · blocked by R1 104-105',
      '140.00 · +20.0 ATR · blocked by R1 104-105 · saved',
      '102.00 · +1.0 ATR · clear, 1.0 ATR to R1 104-105',
    ]);
  });

  it('names a zone that is not drawn', () => {
    const levels: DailyLevels = { ...OK, zones: [S1, { ...R1, drawn: false }, R2], shown: [S1] };
    const out = buildTargetLines(levels, 100, [{ id: 'a', price: 106, source: 'multiple' }]);
    expect(out.lines[0].label).toBe('106.00 · +3.0 ATR · blocked by R1 104-105 (not drawn)');
  });

  it('hides a null price and a price outside 0.2-5x the last daily close', () => {
    const out = buildTargetLines(OK, 100, [
      { id: 'a', price: null, source: 'multiple' },
      { id: 'b', price: 501, source: 'saved' },
      { id: 'c', price: 19.99, source: 'saved' },
      { id: 'd', price: Number.NaN, source: 'saved' },
      { id: 'e', price: 120, source: 'saved' },
    ]);
    expect(out.lines.map(l => l.id)).toEqual(['e']);
    expect(out.hiddenCount).toBe(4);
  });

  it('when levels are unavailable with matched candles: saved prices show n/a, multiples are hidden', () => {
    const out = buildTargetLines({ status: 'unavailable', reason: 'no ATR' }, 100, [
      { id: 'a', price: 106, source: 'multiple' },
      { id: 'b', price: 112.5, source: 'saved' },
    ]);
    expect(out.lines).toEqual([{ id: 'b', price: 112.5, source: 'saved', label: '112.50 · n/a · saved' }]);
    expect(out.hiddenCount).toBe(1);
  });

  it.each(['symbol mismatch', 'loading'] as const)(
    'withholds saved lines while levels are %s so they never draw over stale candles',
    (reason) => {
      const out = buildTargetLines({ status: 'unavailable', reason }, 100, [
        { id: 'a', price: 106, source: 'multiple' },
        { id: 'b', price: 112.5, source: 'saved' },
      ]);
      expect(out.lines).toEqual([]);
      expect(out.hiddenCount).toBe(2);
    },
  );
});
