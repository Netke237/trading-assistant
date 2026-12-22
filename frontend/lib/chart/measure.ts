import type { Interval } from '@/lib/chartStore';
import type { DrawingPoint } from '@/types/overlays';
import { timeToLogical, utcDateKey } from './futureTime';

export type MeasureLabel = [priceLine: string, spanLine: string];

const MISSING = '—';
const MS_PER_DAY = 86_400_000;

function signed(value: number): string {
  if (!Number.isFinite(value)) return MISSING;
  const digits = Math.abs(value).toFixed(2);
  // A value that rounds to zero reads `+0.00`, never `-0.00`.
  return `${value < 0 && digits !== '0.00' ? '-' : '+'}${digits}`;
}

/** `+21.74 (+6.68%)`. The percent is missing when the start price is not a positive number. */
export function measurePriceLine(startPrice: number, endPrice: number): string {
  const delta = endPrice - startPrice;
  const pct = Number.isFinite(startPrice) && startPrice > 0 ? (delta / startPrice) * 100 : Number.NaN;
  const pctText = Number.isFinite(pct) ? `${signed(pct)}%` : MISSING;
  return `${signed(delta)} (${pctText})`;
}

export function measureColor(startPrice: number, endPrice: number, up: string, down: string): string {
  return endPrice < startPrice ? down : up;
}

function plural(n: number, unit: string): string {
  return `${n} ${unit}${n === 1 ? '' : 's'}`;
}

/**
 * The second label line. The candle count is taken on the viewed interval's grid
 * (`timeToLogical`); the days or elapsed time come from the stored times. `null`
 * when either time cannot be mapped.
 */
export function measureSpanLine(
  startTime: number,
  endTime: number,
  candleTimes: readonly number[],
  interval: Interval,
  drawnOn?: Interval,
): string | null {
  const from = timeToLogical(startTime, candleTimes, interval, drawnOn);
  const to = timeToLogical(endTime, candleTimes, interval, drawnOn);
  if (from == null || to == null) return null;
  const candles = plural(Math.abs(to - from), 'candle');

  if (interval === '1D' || interval === '1W') {
    const days = Math.abs(Date.parse(utcDateKey(endTime)) - Date.parse(utcDateKey(startTime))) / MS_PER_DAY;
    return `${candles}, ${plural(days, 'day')}`;
  }

  // Rounded: a stored time may carry an extra second (see `storedTimeFor`).
  const minutes = Math.round(Math.abs(endTime - startTime) / 60);
  const hours = Math.floor(minutes / 60);
  return `${candles}, ${hours > 0 ? `${hours}h ` : ''}${minutes % 60}m`;
}

/** Both label lines of a measure drawing (start point, end point), or `null` if it cannot be drawn. */
export function measureLabel(
  points: readonly DrawingPoint[],
  candleTimes: readonly number[],
  interval: Interval,
  drawnOn?: Interval,
): MeasureLabel | null {
  const [start, end] = points;
  if (!start || !end) return null;
  const span = measureSpanLine(start.time, end.time, candleTimes, interval, drawnOn);
  return span == null ? null : [measurePriceLine(start.price, end.price), span];
}
