import type { Interval } from '@/lib/chartStore';
import type { Drawing, DrawingPoint } from '@/types/overlays';
import { channelThirdPoint, parseChannelText } from './channel';
import {
  anchorTime,
  buildFutureSlots,
  logicalToTime,
  storedTimeFor,
  timeToLogical,
} from './futureTime';

export type DrawingHandle = 'p0' | 'p1' | 'c01' | 'c10' | `vertex:${number}` | 'width' | 'whole' | null;

/**
 * Shifts all drawing points by a single clamped logical bar delta so multi-point
 * shapes keep their bar width when dragged against the left edge or future reach cap.
 * A clamped delta of 0 returns the stored times untouched. Otherwise a point inside
 * its candle keeps its offset into the candle (unless that would map to another
 * candle); a point outside trading hours takes the target candle's time.
 * `drawnOn` is the drawing's interval: a 1D/1W date point on an intraday view counts
 * as outside trading hours (see `anchorTime`). A written candle time that would be
 * misread in this drawing is adjusted (see `storedTimeFor`).
 * Prices are returned unchanged (caller applies any price delta).
 * Returns `null` if any point cannot resolve its starting logical index.
 */
export function shiftDrawingPointsByLogicalDelta(
  points: readonly DrawingPoint[],
  deltaLogical: number,
  candleTimes: readonly number[],
  interval: Interval,
  drawnOn?: Interval,
): DrawingPoint[] | null {
  if (points.length === 0 || candleTimes.length === 0 || !Number.isFinite(deltaLogical)) {
    return null;
  }

  const starts: number[] = [];
  for (const p of points) {
    const logical = timeToLogical(p.time, candleTimes, interval, drawnOn);
    if (logical == null || !Number.isFinite(logical)) return null;
    starts.push(logical);
  }

  const minLogical = Math.min(...starts);
  const maxLogical = Math.max(...starts);
  const futureSlots = buildFutureSlots(candleTimes[candleTimes.length - 1], interval);
  const maxAllowed = candleTimes.length + futureSlots.length - 1;
  if (maxAllowed < 0) return null;

  const clampedDelta = Math.max(-minLogical, Math.min(deltaLogical, maxAllowed - maxLogical));

  if (clampedDelta === 0) return points.map((p) => ({ time: p.time, price: p.price }));

  const byKey = interval === '1D' || interval === '1W';
  const nextPoints: DrawingPoint[] = [];
  for (let i = 0; i < points.length; i += 1) {
    const baseTime = logicalToTime(starts[i], candleTimes, interval);
    const targetLogical = starts[i] + clampedDelta;
    let nextTime = logicalToTime(targetLogical, candleTimes, interval);
    if (baseTime == null || nextTime == null || !Number.isFinite(nextTime)) return null;
    const anchored = anchorTime(points[i].time, interval, drawnOn);
    let keptOffset = false;
    // Intraday: a point earlier than its candle was mapped by the next-candle rule.
    if (byKey || anchored >= baseTime) {
      const shifted = nextTime + (anchored - baseTime);
      if (timeToLogical(shifted, candleTimes, interval) === targetLogical) {
        nextTime = shifted;
        keptOffset = true;
      }
    }
    if (!byKey) nextTime = storedTimeFor(nextTime, drawnOn, 'moment');
    else if (!keptOffset) nextTime = storedTimeFor(nextTime, drawnOn, 'date');
    nextPoints.push({ time: nextTime, price: points[i].price });
  }

  return nextPoints;
}

const VERTEX_HANDLE_RE = /^vertex:(\d+)$/;

/**
 * Computes updated points for a handle drag (or `hline` whole-body price shift).
 * Non-`hline` `'whole'` drags return `null` because callers should use
 * `shiftDrawingPointsByLogicalDelta`. Fails closed on missing indices or non-finite values.
 */
export function updateDrawingHandlePoint(
  startDrawing: Drawing,
  handle: DrawingHandle,
  targetTime: number,
  targetPrice: number,
  priceDelta: number,
): DrawingPoint[] | null {
  if (handle == null) return null;
  const { points } = startDrawing;

  if (handle === 'whole') {
    if (startDrawing.kind !== 'hline') return null;
    if (points.length === 0 || !Number.isFinite(priceDelta)) return null;
    const nextPoints: DrawingPoint[] = [];
    for (const p of points) {
      if (!Number.isFinite(p.price)) return null;
      nextPoints.push({ time: p.time, price: p.price + priceDelta });
    }
    return nextPoints;
  }

  if (!Number.isFinite(targetTime) || !Number.isFinite(targetPrice)) return null;

  if (handle === 'p0') {
    if (points.length < 1) return null;
    if (startDrawing.kind === 'channel') {
      // `points[2]` follows `points[0]`'s time and keeps the offset.
      const moved = { time: targetTime, price: targetPrice };
      const offset = points[2].price - points[0].price;
      return [moved, { ...points[1] }, channelThirdPoint(moved, offset)];
    }
    return [{ time: targetTime, price: targetPrice }, ...points.slice(1).map((p) => ({ ...p }))];
  }

  if (handle === 'p1') {
    if (points.length < 2) return null;
    return [
      { ...points[0] },
      { time: targetTime, price: targetPrice },
      ...points.slice(2).map((p) => ({ ...p })),
    ];
  }

  if (handle === 'c01') {
    if (points.length < 2) return null;
    const [p0, p1] = points;
    if (!Number.isFinite(p0.price) || !Number.isFinite(p1.time)) return null;
    return [
      { time: targetTime, price: p0.price },
      { time: p1.time, price: targetPrice },
      ...points.slice(2).map((p) => ({ ...p })),
    ];
  }

  if (handle === 'c10') {
    if (points.length < 2) return null;
    const [p0, p1] = points;
    if (!Number.isFinite(p0.time) || !Number.isFinite(p1.price)) return null;
    return [
      { time: p0.time, price: targetPrice },
      { time: targetTime, price: p1.price },
      ...points.slice(2).map((p) => ({ ...p })),
    ];
  }

  const vertexMatch = VERTEX_HANDLE_RE.exec(handle);
  if (vertexMatch) {
    const idx = Number(vertexMatch[1]);
    if (!Number.isInteger(idx) || idx < 0 || idx >= points.length) return null;
    return points.map((p, i) => (i === idx ? { time: targetTime, price: targetPrice } : { ...p }));
  }

  return null;
}

// `sharedDelta` moves every point by the first point's step, so a channel keeps its width.
function shiftPricesUp(points: readonly DrawingPoint[], sharedDelta = false): DrawingPoint[] {
  return points.map((p) => {
    const delta = Math.max(Math.abs((sharedDelta ? points[0] : p).price) * 0.005, 0.01);
    return { time: p.time, price: Number((p.price + delta).toFixed(6)) };
  });
}

const POINT_COUNT: Record<Exclude<Drawing['kind'], 'path'>, number> = {
  hline: 1, text: 1, arrow_up: 1, arrow_down: 1,
  trendline: 2, rect: 2, arrow: 2, circle: 2, measure: 2, fib: 2,
  channel: 3,
};

/**
 * Whether the backend would accept this drawing: mirrors the validator of
 * `DrawingIn` in `backend/app/routers/chart_drawings.py`. Every write of a drawing
 * checks it first, so nothing the backend rejects is saved locally.
 */
export function isSavableDrawing(d: Drawing): boolean {
  const { kind, points, text } = d;
  if (kind === 'path' ? points.length < 2 : points.length !== POINT_COUNT[kind]) return false;
  if (!points.every((p) => Number.isInteger(p.time) && Number.isFinite(p.price))) return false;
  if (kind !== 'channel') return true;
  const [p0, p1, p2] = points;
  return p0.time !== p1.time && p2.time === p0.time && (text == null || parseChannelText(text) != null);
}

function timesEqual(a: readonly DrawingPoint[], b: readonly DrawingPoint[]): boolean {
  return a.length === b.length && a.every((p, i) => p.time === b[i].time);
}

/**
 * Builds a duplicate of `drawing` with a new `id` and `createdAt`, preserving
 * `symbol`, `kind`, `color`, `width`, and optional `text`. `interval` ("drawn on")
 * is the interval it was duplicated on.
 * Shifts +1 logical slot when within the reach cap, else -1; `hline` (and any
 * fallback where neither time shift moves) keeps timestamps and shifts price slightly.
 * Times are then re-expressed for the duplicate's "drawn on" interval, so they stand
 * for the same candle as in the source.
 */
export function buildDuplicateDrawing(
  drawing: Drawing,
  candleTimes: readonly number[],
  interval: Interval,
  newId: string,
  createdAt?: string,
): Drawing {
  let nextPoints: DrawingPoint[];
  if (drawing.kind === 'hline') {
    nextPoints = shiftPricesUp(drawing.points);
  } else {
    const forward = shiftDrawingPointsByLogicalDelta(drawing.points, 1, candleTimes, interval, drawing.interval);
    if (forward && !timesEqual(forward, drawing.points)) {
      nextPoints = forward;
    } else {
      const backward = shiftDrawingPointsByLogicalDelta(drawing.points, -1, candleTimes, interval, drawing.interval);
      if (backward && !timesEqual(backward, drawing.points)) {
        nextPoints = backward;
      } else {
        nextPoints = shiftPricesUp(drawing.points, drawing.kind === 'channel');
      }
    }
  }

  const fromIntraday = drawing.interval !== '1D' && drawing.interval !== '1W';
  nextPoints = nextPoints.map((p) => {
    // A source date point left unmoved, seen on an intraday view.
    let time = anchorTime(p.time, interval, drawing.interval);
    if (fromIntraday) time = storedTimeFor(time, interval, 'moment');
    return { time, price: p.price };
  });

  return {
    id: newId,
    symbol: drawing.symbol,
    interval,
    kind: drawing.kind,
    points: nextPoints,
    color: drawing.color,
    width: drawing.width,
    ...(drawing.text !== undefined ? { text: drawing.text } : {}),
    createdAt: createdAt ?? new Date().toISOString(),
  };
}
