/**
 * Pure target-line logic for the /chart page (CHART-LEVELS-ATR, ticket T1).
 * Decisions D12 and D14 of docs/superpowers/plans/2026-12-09-chart-levels-atr-targets-plan.md.
 */
import type { MarkedZone } from './chartLevels';
import type { DailyLevels } from './useDailyLevels';

export const MIN_PRICE_FACTOR = 0.2;
export const MAX_PRICE_FACTOR = 5;
export const MAX_MULTIPLE = 20;

const SYMBOL_RE = /^\^?[A-Z][A-Z0-9.\-]{0,9}$/;

/** Rounds a price to 0.01. */
export function round2(x: number): number {
  return Math.round(x * 100) / 100;
}

/** D14: finite, above 0, and 0.2-5x the last close. */
export function priceInWindow(price: number, lastClose: number): boolean {
  if (!Number.isFinite(price) || !Number.isFinite(lastClose) || price <= 0 || lastClose <= 0) return false;
  return price >= MIN_PRICE_FACTOR * lastClose && price <= MAX_PRICE_FACTOR * lastClose;
}

export function validateMultiple(m: number): boolean {
  return Number.isFinite(m) && m > 0 && m <= MAX_MULTIPLE;
}

export type TypedPrice = { ok: true; price: number } | { ok: false; reason: string };

export function validateTypedPrice(input: string | number, lastClose: number): TypedPrice {
  if (typeof input === 'string' && input.trim() === '') return { ok: false, reason: 'enter a price' };
  const n = typeof input === 'number' ? input : Number(input.trim());
  if (!Number.isFinite(n) || n <= 0) return { ok: false, reason: 'enter a price above 0' };
  const price = round2(n);
  if (price <= 0 || !priceInWindow(price, lastClose)) {
    return { ok: false, reason: 'price must be between 0.2 and 5 times the last close' };
  }
  return { ok: true, price };
}

/** D6/D14: anchor +/- multiple x ATR; null unless every input and the result are valid. */
export function priceFromMultiple(
  anchor: number,
  atr: number | null,
  multiple: number,
  direction: 'up' | 'down',
  lastClose: number,
): number | null {
  if (atr === null || !Number.isFinite(atr) || atr <= 0) return null;
  if (!Number.isFinite(anchor) || anchor <= 0 || !validateMultiple(multiple)) return null;
  const raw = direction === 'up' ? anchor + multiple * atr : anchor - multiple * atr;
  if (!Number.isFinite(raw)) return null;
  const price = round2(raw);
  return price > 0 && priceInWindow(price, lastClose) ? price : null;
}

export type TargetKind = 'blocked' | 'clear' | 'inside' | 'at-price' | 'unavailable';

export interface TargetDescription {
  /** Signed (T - P) / ATR; null when it cannot be computed. */
  atrFromPrice: number | null;
  kind: TargetKind;
  relation: string;
  /** The zone named in the verdict (blocker, container, or next zone for "clear"). */
  zone: MarkedZone | null;
  /** For "clear": ATR gap from T to the nearest zone beyond it, else null. */
  gapAtr: number | null;
  /** Whether `zone` is drawn on the chart (true when there is no zone). */
  drawn: boolean;
}

const UNAVAILABLE: TargetDescription = {
  atrFromPrice: null,
  kind: 'unavailable',
  relation: 'unavailable',
  zone: null,
  gapAtr: null,
  drawn: true,
};

function fmt(x: number): string {
  return x.toFixed(2).replace(/\.?0+$/, '');
}

function zoneText(z: MarkedZone): string {
  return `${z.name} ${fmt(z.low)}-${fmt(z.high)}${z.drawn ? '' : ' (not drawn)'}`;
}

/** D12: verdict measured from the current price P over ALL zones. */
export function describeTarget(
  P: number,
  T: number,
  atr: number | null,
  zones: MarkedZone[],
): TargetDescription {
  if (
    !Number.isFinite(P) || !Number.isFinite(T) || P <= 0 || T <= 0 ||
    atr === null || !Number.isFinite(atr) || atr <= 0
  ) {
    return UNAVAILABLE;
  }
  const atrFromPrice = (T - P) / atr;
  if (!Number.isFinite(atrFromPrice)) return UNAVAILABLE;

  const containing = zones.find(z => z.low <= P && P <= z.high);
  if (containing) {
    return {
      atrFromPrice, kind: 'inside', relation: `inside ${zoneText(containing)}`,
      zone: containing, gapAtr: null, drawn: containing.drawn,
    };
  }
  if (T === P) {
    return { atrFromPrice, kind: 'at-price', relation: 'at price', zone: null, gapAtr: null, drawn: true };
  }
  const up = T > P;
  const ahead = zones
    .filter(z => (up ? z.low > P : z.high < P))
    .sort((a, b) => (up ? a.low - b.low : b.high - a.high));
  const blocker = ahead.find(z => (up ? z.low <= T : z.high >= T));
  if (blocker) {
    return {
      atrFromPrice, kind: 'blocked', relation: `blocked by ${zoneText(blocker)}`,
      zone: blocker, gapAtr: null, drawn: blocker.drawn,
    };
  }
  const next = ahead.find(z => (up ? z.low > T : z.high < T)) ?? null;
  if (!next) {
    return { atrFromPrice, kind: 'clear', relation: 'clear', zone: null, gapAtr: null, drawn: true };
  }
  const gap = up ? (next.low - T) / atr : (T - next.high) / atr;
  return {
    atrFromPrice, kind: 'clear',
    relation: `clear, ${gap.toFixed(1)} ATR to ${zoneText(next)}`,
    zone: next, gapAtr: gap, drawn: next.drawn,
  };
}

/** D14: upper-cased plain ticker, or null. */
export function normalizeSymbolKey(s: unknown): string | null {
  if (typeof s !== 'string') return null;
  const u = s.trim().toUpperCase();
  return SYMBOL_RE.test(u) ? u : null;
}

/** Where a target line comes from: 'saved' = remembered typed price (D8); 'multiple' = anchor +/- k x ATR (D6). */
export type TargetSource = 'saved' | 'multiple';

/** One target-line input for ChartLevels and LevelsPanel. */
export interface TargetLineInput {
  id: string;
  /** Null when the price could not be computed (priceFromMultiple returned null). */
  price: number | null;
  source: TargetSource;
}

export interface TargetLine {
  id: string;
  price: number;
  source: TargetSource;
  label: string;
}

/**
 * Which target lines can be drawn and their labels (D12, D14). `hiddenCount`
 * counts the inputs that are not drawn (no price, outside 0.2-5x the last
 * daily close, a multiple-based line while levels are unavailable, or any
 * line while candles are still loading / belong to another symbol), for the
 * "hidden" note. Saved lines are withheld on 'symbol mismatch' and 'loading'
 * so they never draw over the previous symbol's candles (D13).
 */
export function buildTargetLines(
  levels: DailyLevels,
  livePrice: number | null,
  targets: TargetLineInput[],
): { lines: TargetLine[]; hiddenCount: number } {
  const lines: TargetLine[] = [];
  let hiddenCount = 0;
  const withholdSaved =
    levels.status === 'unavailable' &&
    (levels.reason === 'symbol mismatch' || levels.reason === 'loading');
  for (const t of targets) {
    const price = t.price;
    if (price === null || !Number.isFinite(price) || price <= 0) { hiddenCount += 1; continue; }
    const savedMark = t.source === 'saved' ? ' · saved' : '';
    if (levels.status !== 'ok' || livePrice === null) {
      if (t.source !== 'saved' || withholdSaved) { hiddenCount += 1; continue; }
      lines.push({ id: t.id, price, source: t.source, label: `${price.toFixed(2)} · n/a${savedMark}` });
      continue;
    }
    if (!priceInWindow(price, levels.lastDailyClose)) { hiddenCount += 1; continue; }
    const d = describeTarget(livePrice, price, levels.atr, levels.zones);
    const middle = d.atrFromPrice === null
      ? 'n/a'
      : `${d.atrFromPrice >= 0 ? '+' : ''}${d.atrFromPrice.toFixed(1)} ATR · ${d.relation}`;
    lines.push({ id: t.id, price, source: t.source, label: `${price.toFixed(2)} · ${middle}${savedMark}` });
  }
  return { lines, hiddenCount };
}
