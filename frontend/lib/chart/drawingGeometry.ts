import type { Interval } from '@/lib/chartStore';
import type { Drawing, DrawingPoint } from '@/types/overlays';
import { buildFutureSlots, logicalToTime, timeToLogical } from './futureTime';

export type DrawingHandle = 'p0' | 'p1' | 'c01' | 'c10' | `vertex:${number}` | 'whole' | null;

/**
 * Shifts all drawing points by a single clamped logical bar delta so multi-point
 * shapes keep their bar width when dragged against the left edge or future reach cap.
 * Prices are returned unchanged (caller applies any price delta).
 * Returns `null` if any point cannot resolve its starting logical index.
 */
export function shiftDrawingPointsByLogicalDelta(
  points: readonly DrawingPoint[],
  deltaLogical: number,
  candleTimes: readonly number[],
  interval: Interval,
): DrawingPoint[] | null {
  if (points.length === 0 || candleTimes.length === 0 || !Number.isFinite(deltaLogical)) {
    return null;
  }

  const starts: number[] = [];
  for (const p of points) {
    const logical = timeToLogical(p.time, candleTimes, interval);
    if (logical == null || !Number.isFinite(logical)) return null;
    starts.push(logical);
  }

  const minLogical = Math.min(...starts);
  const maxLogical = Math.max(...starts);
  const futureSlots = buildFutureSlots(candleTimes[candleTimes.length - 1], interval);
  const maxAllowed = candleTimes.length + futureSlots.length - 1;
  if (maxAllowed < 0) return null;

  const clampedDelta = Math.max(-minLogical, Math.min(deltaLogical, maxAllowed - maxLogical));

  const nextPoints: DrawingPoint[] = [];
  for (let i = 0; i < points.length; i += 1) {
    const nextTime = logicalToTime(starts[i] + clampedDelta, candleTimes, interval);
    if (nextTime == null || !Number.isFinite(nextTime)) return null;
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
