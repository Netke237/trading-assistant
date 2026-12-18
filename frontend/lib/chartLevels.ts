/**
 * Pure level logic for the /chart page (CHART-LEVELS-ATR, ticket T1).
 * Decisions D2, D3, D5, D9, D10, D11, D16 of
 * docs/superpowers/plans/2026-12-09-chart-levels-atr-targets-plan.md.
 * No React, no store, no API calls, no drawing.
 */
import { calcATR, type Candle } from './indicators';

export const MIN_DAILY_BARS = 11;
export const PIVOT_SIDE = 5;
export const ATR_PERIOD = 14;
export const CLUSTER_ATR = 0.5;
export const MIN_ZONE_WIDTH_ATR = 0.1;
export const MIN_PIVOTS_PER_ZONE = 2;
export const HALF_LIFE_BARS = 126;
export const DISPLAY_WINDOW_ATR = 5;
export const SHOWN_PER_SIDE = 2;

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const etFmt = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'America/New_York',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
});

/** Calendar date (YYYY-MM-DD) in US Eastern for an instant. */
export function todayEtString(now: Date): string {
  return etFmt.format(now);
}

function finiteOhlc(b: Candle): boolean {
  return (
    Number.isFinite(b.open) && Number.isFinite(b.high) && Number.isFinite(b.low) && Number.isFinite(b.close)
  );
}

/** D9: daily bars with the bar dated today (ET) always excluded, non-finite rows dropped, ascending. */
export function completedDailyBars(bars: Candle[], todayEt: string): Candle[] {
  return bars
    .filter(b => typeof b.time === 'string' && DATE_RE.test(b.time) && b.time < todayEt && finiteOhlc(b))
    .sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0));
}

/** D5/D14: daily ATR(14), Wilder; null unless finite and above 0. */
export function dailyAtr(bars: Candle[]): number | null {
  const series = calcATR(bars, ATR_PERIOD);
  if (series.length === 0) return null;
  const v = series[series.length - 1].value;
  return Number.isFinite(v) && v > 0 ? v : null;
}

export interface Pivot {
  index: number;
  kind: 'high' | 'low';
  price: number;
  ageInBars: number;
}

/** D10: strict on the 5 bars before, non-strict on the 5 after (first of equals wins).
 *  `side` (default 5) is the levels-store setting; fewer than 11 bars never give a pivot. */
export function findPivots(bars: Candle[], side: number = PIVOT_SIDE): Pivot[] {
  const n = bars.length;
  if (n < MIN_DAILY_BARS) return [];
  const out: Pivot[] = [];
  for (let i = side; i < n - side; i++) {
    let isHigh = true;
    let isLow = true;
    for (let k = 1; k <= side; k++) {
      if (!(bars[i].high > bars[i - k].high) || !(bars[i].high >= bars[i + k].high)) isHigh = false;
      if (!(bars[i].low < bars[i - k].low) || !(bars[i].low <= bars[i + k].low)) isLow = false;
    }
    if (isHigh) out.push({ index: i, kind: 'high', price: bars[i].high, ageInBars: n - 1 - i });
    if (isLow) out.push({ index: i, kind: 'low', price: bars[i].low, ageInBars: n - 1 - i });
  }
  return out;
}

export interface Zone {
  low: number;
  high: number;
  pivotCount: number;
  strength: number;
}

export interface NamedZone extends Zone {
  /** R1, R2 ... above price, S1, S2 ... below (D12); recomputed from the current price. */
  name: string;
  side: 'R' | 'S';
  /** Distance from price to the zone in price units (0 when price is inside). */
  distance: number;
}

export interface MarkedZone extends NamedZone {
  drawn: boolean;
}

export interface ZoneOptions {
  /** Cluster reach in ATR (default CLUSTER_ATR). */
  clusterAtr?: number;
  /** Member pivots a zone needs (default MIN_PIVOTS_PER_ZONE). */
  minPivots?: number;
  /** Strength half-life in bars (default HALF_LIFE_BARS). */
  halfLifeBars?: number;
}

/** D10: anchored clustering, 2-pivot rule, minimum width, recency-weighted strength. Ascending by price. */
export function buildZones(pivots: Pivot[], atr: number | null, opts: ZoneOptions = {}): Zone[] {
  const clusterAtr = opts.clusterAtr ?? CLUSTER_ATR;
  const minPivots = opts.minPivots ?? MIN_PIVOTS_PER_ZONE;
  const halfLife = opts.halfLifeBars ?? HALF_LIFE_BARS;
  if (atr === null || !Number.isFinite(atr) || atr <= 0) return [];
  const sorted = pivots.filter(p => Number.isFinite(p.price)).sort((a, b) => a.price - b.price);
  const zones: Zone[] = [];
  let i = 0;
  while (i < sorted.length) {
    const p0 = sorted[i].price;
    const reach = p0 + clusterAtr * atr;
    let j = i;
    while (j < sorted.length && sorted[j].price <= reach) j++;
    const members = sorted.slice(i, j);
    i = j;
    if (members.length < minPivots) continue;
    let low = members[0].price;
    let high = members[members.length - 1].price;
    const minWidth = MIN_ZONE_WIDTH_ATR * atr;
    if (high - low < minWidth) {
      const mid = (low + high) / 2;
      low = mid - minWidth / 2;
      high = mid + minWidth / 2;
    }
    const strength = members.reduce((s, m) => s + Math.pow(0.5, m.ageInBars / halfLife), 0);
    zones.push({ low, high, pivotCount: members.length, strength });
  }
  return zones;
}

/** D10/D11/D12: name every zone against the current price. Nothing is dropped. */
export function nameZones(zones: Zone[], price: number): NamedZone[] {
  if (!Number.isFinite(price)) return [];
  const tagged = zones.map(z => {
    let side: 'R' | 'S';
    let distance: number;
    if (z.low <= price && price <= z.high) {
      side = (z.low + z.high) / 2 > price ? 'R' : 'S';
      distance = 0;
    } else if (z.low > price) {
      side = 'R';
      distance = z.low - price;
    } else {
      side = 'S';
      distance = price - z.high;
    }
    return { z, side, distance };
  });
  const counters = { R: 0, S: 0 };
  const named = new Map<(typeof tagged)[number], NamedZone>();
  for (const side of ['R', 'S'] as const) {
    tagged
      .filter(t => t.side === side)
      .sort((a, b) => a.distance - b.distance)
      .forEach(t => {
        counters[side] += 1;
        named.set(t, { ...t.z, name: `${side}${counters[side]}`, side, distance: t.distance });
      });
  }
  return tagged.map(t => named.get(t)!).sort((a, b) => a.low - b.low);
}

export interface DisplayOptions {
  /** Display window in ATR (default DISPLAY_WINDOW_ATR). */
  windowAtr?: number;
  /** Zones drawn per side (default SHOWN_PER_SIDE). */
  shownPerSide?: number;
}

/** D4: the 2 nearest per side within 5 ATR. hiddenCount counts every other zone. */
export function selectVisible(
  named: NamedZone[],
  _price: number,
  atr: number | null,
  opts: DisplayOptions = {},
): { shown: NamedZone[]; hiddenCount: number } {
  if (atr === null || !Number.isFinite(atr) || atr <= 0) return { shown: [], hiddenCount: named.length };
  const window = (opts.windowAtr ?? DISPLAY_WINDOW_ATR) * atr;
  const perSide = opts.shownPerSide ?? SHOWN_PER_SIDE;
  const shown: NamedZone[] = [];
  for (const side of ['R', 'S'] as const) {
    shown.push(
      ...named
        .filter(z => z.side === side && z.distance <= window)
        .sort((a, b) => a.distance - b.distance)
        .slice(0, perSide),
    );
  }
  shown.sort((a, b) => a.low - b.low);
  return { shown, hiddenCount: named.length - shown.length };
}

/** Flags which of all named zones are drawn, so D12's verdict can say "(not drawn)". */
export function markDrawn(all: NamedZone[], shown: NamedZone[]): MarkedZone[] {
  const keys = new Set(shown.map(z => `${z.low}|${z.high}`));
  return all.map(z => ({ ...z, drawn: keys.has(`${z.low}|${z.high}`) }));
}

export type ScaleCheck = { ok: true } | { ok: false; reason: 'scale break' | 'price scale mismatch' };

/** D16: in-series close ratios inside 0.6..1.6, and live price within 25% of the last completed close. */
export function checkScale(bars: Candle[], live: number): ScaleCheck {
  if (bars.length === 0) return { ok: false, reason: 'price scale mismatch' };
  for (let i = 1; i < bars.length; i++) {
    const r = bars[i].close / bars[i - 1].close;
    if (!Number.isFinite(r) || r < 0.6 || r > 1.6) return { ok: false, reason: 'scale break' };
  }
  const last = bars[bars.length - 1].close;
  if (!Number.isFinite(live) || live <= 0 || !Number.isFinite(last) || last <= 0) {
    return { ok: false, reason: 'price scale mismatch' };
  }
  if (Math.abs(live / last - 1) > 0.25) return { ok: false, reason: 'price scale mismatch' };
  return { ok: true };
}
