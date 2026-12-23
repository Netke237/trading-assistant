/**
 * Maths of the parallel channel drawing. `points[0]` and `points[1]` are the main line;
 * `points[2]` is `points[0]`'s time with price `points[0].price + offset`, so the width
 * is the same on every interval. The main line is straight in logical (candle) units.
 */
import type { Interval } from '@/lib/chartStore';
import type { Drawing, DrawingPoint } from '@/types/overlays';
import { timeToLogical } from './futureTime';

// Below lightweight-charts' minimum bar spacing (0.5 px): the same candle.
const SAME_X_PX = 0.25;

/** The only shape a channel's `text` may have, or `null` for anything else. */
export function parseChannelText(text: string): { extendRight: boolean } | null {
  try {
    const value: unknown = JSON.parse(text);
    if (typeof value !== 'object' || value === null) return null;
    const keys = Object.keys(value);
    const { extendRight } = value as { extendRight?: unknown };
    return keys.length === 1 && typeof extendRight === 'boolean' ? { extendRight } : null;
  } catch {
    return null;
  }
}

export function channelExtendsRight(d: Drawing): boolean {
  return d.text != null && parseChannelText(d.text)?.extendRight === true;
}

/** The `text` to store for the switch; off is stored as no text. */
export function channelText(extendRight: boolean): string | undefined {
  return extendRight ? JSON.stringify({ extendRight }) : undefined;
}

export function channelThirdPoint(p0: DrawingPoint, offset: number): DrawingPoint {
  return { time: p0.time, price: p0.price + offset };
}

/**
 * The offset that puts the parallel line through (`logical`, `price`) on the viewed
 * grid. `null` when the main line has no slope there (both ends on one candle), an
 * end does not map, or the result is not finite.
 */
function offsetThrough(
  p0: DrawingPoint,
  p1: DrawingPoint,
  logical: number,
  price: number,
  candleTimes: readonly number[],
  interval: Interval,
  drawnOn: Interval,
): number | null {
  const x0 = timeToLogical(p0.time, candleTimes, interval, drawnOn);
  const x1 = timeToLogical(p1.time, candleTimes, interval, drawnOn);
  if (x0 == null || x1 == null || x0 === x1) return null;
  const onMain = p0.price + ((p1.price - p0.price) * (logical - x0)) / (x1 - x0);
  const offset = price - onMain;
  return Number.isFinite(offset) ? offset : null;
}

/** The three stored points from the three clicks, or `null` when they make no channel. */
export function channelFromClicks(
  p0: DrawingPoint,
  p1: DrawingPoint,
  third: DrawingPoint,
  candleTimes: readonly number[],
  interval: Interval,
): DrawingPoint[] | null {
  const logical = timeToLogical(third.time, candleTimes, interval, interval);
  if (logical == null) return null;
  const offset = offsetThrough(p0, p1, logical, third.price, candleTimes, interval, interval);
  return offset == null ? null : [p0, p1, channelThirdPoint(p0, offset)];
}

/** The points after the width handle is dragged to (`logical`, `price`), or `null`. */
export function channelWidthPoints(
  d: Drawing,
  logical: number,
  price: number,
  candleTimes: readonly number[],
  interval: Interval,
): DrawingPoint[] | null {
  const [p0, p1] = d.points;
  const offset = offsetThrough(p0, p1, logical, price, candleTimes, interval, d.interval);
  return offset == null ? null : [{ ...p0 }, { ...p1 }, channelThirdPoint(p0, offset)];
}

export interface Pixel { x: number; y: number; }
export interface ChannelPixels {
  main: [Pixel, Pixel];
  parallel: [Pixel, Pixel];
  middle: [Pixel, Pixel];
  widthHandle: Pixel;
}

/**
 * Screen geometry, shared by drawing, selection and hit-testing. With extend right on,
 * the later end of all three lines runs along the slope to `rightEdge`; with both main
 * points on one candle there is no slope, so nothing is extended.
 */
export function channelPixels(
  d: Drawing,
  toX: (time: number) => number | null,
  toY: (price: number) => number | null,
  rightEdge: number,
): ChannelPixels | null {
  const [p0, p1, p2] = d.points;
  if (!p0 || !p1 || !p2) return null;
  const x0 = toX(p0.time);
  const x1 = toX(p1.time);
  if (x0 == null || x1 == null) return null;
  const offset = p2.price - p0.price;

  const ends = [{ x: x0, price: p0.price }, { x: x1, price: p1.price }];
  if (channelExtendsRight(d) && Math.abs(x1 - x0) >= SAME_X_PX && rightEdge > Math.max(x0, x1)) {
    const price = p0.price + ((p1.price - p0.price) * (rightEdge - x0)) / (x1 - x0);
    ends[x1 > x0 ? 1 : 0] = { x: rightEdge, price };
  }

  const line = (shift: number): [Pixel, Pixel] | null => {
    const ya = toY(ends[0].price + shift);
    const yb = toY(ends[1].price + shift);
    return ya == null || yb == null ? null : [{ x: ends[0].x, y: ya }, { x: ends[1].x, y: yb }];
  };
  const main = line(0);
  const parallel = line(offset);
  const middle = line(offset / 2);
  const widthY = toY((p0.price + p1.price) / 2 + offset);
  if (!main || !parallel || !middle || widthY == null) return null;
  return { main, parallel, middle, widthHandle: { x: (x0 + x1) / 2, y: widthY } };
}
