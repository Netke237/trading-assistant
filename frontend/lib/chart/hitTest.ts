import type { Drawing } from '@/types/overlays';
import type { DrawingHandle } from './drawingGeometry';
import { channelPixels } from './channel';
import { fibLevelPrice, fibLevels } from './fibRetracement';
import { ARROW_MARKER_S, ARROW_MARKER_H, ARROW_MARKER_OFFSET } from '@/lib/chartPrimitives/ArrowUpPrimitive';

export function distToSegment(px: number, py: number, x1: number, y1: number, x2: number, y2: number): number {
  const dx = x2 - x1, dy = y2 - y1;
  const len2 = dx * dx + dy * dy;
  let t = len2 === 0 ? 0 : ((px - x1) * dx + (py - y1) * dy) / len2;
  t = Math.max(0, Math.min(1, t));
  const cx = x1 + t * dx, cy = y1 + t * dy;
  return Math.hypot(px - cx, py - cy);
}

export type Handle = DrawingHandle;
export interface HitResult { hit: boolean; handle: Handle; }

/** toX: time->pixel, toY: price->pixel. tol in pixels. `fibExtraLevels`: the extra Fibonacci lines are drawn. */
export function hitTestDrawing(
  d: Drawing, px: number, py: number,
  toX: (time: number) => number | null, toY: (price: number) => number | null, tol: number,
  { fibExtraLevels = false }: { fibExtraLevels?: boolean } = {},
): HitResult {
  const near = (x: number | null, y: number | null) => x != null && y != null && Math.hypot(px - x, py - y) <= tol;
  const p0 = d.points[0];

  if (d.kind === 'hline') {
    const y = toY(p0.price);
    return { hit: y != null && Math.abs(py - y) <= tol, handle: 'whole' };
  }
  if (d.kind === 'text') {
    const x = toX(p0.time), y = toY(p0.price);
    return { hit: x != null && y != null && px >= x - 4 && px <= x + 120 && py >= y - 18 && py <= y + 4, handle: 'whole' };
  }

  // 1-point directional markers — bounding rect matches rendered triangle area
  if (d.kind === 'arrow_up') {
    const x = toX(p0.time), y = toY(p0.price);
    if (x == null || y == null) return { hit: false, handle: null };
    const tipY  = y - ARROW_MARKER_OFFSET - ARROW_MARKER_H;
    const baseY = y - ARROW_MARKER_OFFSET;
    const hit = px >= x - ARROW_MARKER_S - tol && px <= x + ARROW_MARKER_S + tol && py >= tipY - tol && py <= baseY + tol;
    return { hit, handle: 'whole' };
  }
  if (d.kind === 'arrow_down') {
    const x = toX(p0.time), y = toY(p0.price);
    if (x == null || y == null) return { hit: false, handle: null };
    const tipY  = y + ARROW_MARKER_OFFSET + ARROW_MARKER_H;
    const baseY = y + ARROW_MARKER_OFFSET;
    const hit = px >= x - ARROW_MARKER_S - tol && px <= x + ARROW_MARKER_S + tol && py >= baseY - tol && py <= tipY + tol;
    return { hit, handle: 'whole' };
  }

  // path: check vertices first for resize handles, then segments
  if (d.kind === 'path') {
    if (d.points.length < 2) return { hit: false, handle: null };
    for (let i = 0; i < d.points.length; i++) {
      const vx = toX(d.points[i].time), vy = toY(d.points[i].price);
      if (near(vx, vy)) return { hit: true, handle: `vertex:${i}` };
    }
    for (let i = 0; i < d.points.length - 1; i++) {
      const ax = toX(d.points[i].time), ay = toY(d.points[i].price);
      const bx = toX(d.points[i + 1].time), by = toY(d.points[i + 1].price);
      if (ax == null || ay == null || bx == null || by == null) continue;
      if (distToSegment(px, py, ax, ay, bx, by) <= tol) return { hit: true, handle: 'whole' };
    }
    return { hit: false, handle: null };
  }

  // circle: check perimeter handle p1 first (keeps centre p0 fixed), otherwise filled area
  if (d.kind === 'circle') {
    const p1c = d.points[1];
    if (!p1c) return { hit: false, handle: null };
    const x0 = toX(p0.time), y0 = toY(p0.price);
    const x1 = toX(p1c.time), y1 = toY(p1c.price);
    if (x0 == null || y0 == null || x1 == null || y1 == null) return { hit: false, handle: null };
    if (near(x1, y1)) return { hit: true, handle: 'p1' };
    const radius = Math.hypot(x1 - x0, y1 - y0);
    const dist = Math.hypot(px - x0, py - y0);
    return { hit: dist <= radius + tol, handle: 'whole' };
  }

  // channel: the three handles, then any of its three lines
  if (d.kind === 'channel') {
    // Extended lines only need to reach the pointer.
    const c = channelPixels(d, toX, toY, px + tol);
    if (!c) return { hit: false, handle: null };
    const x0 = toX(p0.time), y0 = toY(p0.price), x1 = toX(d.points[1].time), y1 = toY(d.points[1].price);
    if (near(x0, y0)) return { hit: true, handle: 'p0' };
    if (near(x1, y1)) return { hit: true, handle: 'p1' };
    if (near(c.widthHandle.x, c.widthHandle.y)) return { hit: true, handle: 'width' };
    const onLine = [c.main, c.parallel, c.middle].some(
      ([a, b]) => distToSegment(px, py, a.x, a.y, b.x, b.y) <= tol,
    );
    return { hit: onLine, handle: 'whole' };
  }

  // 2-point kinds: arrow / trendline / rect
  const p1 = d.points[1];
  if (!p1) return { hit: false, handle: null };
  const x0 = toX(p0.time), y0 = toY(p0.price), x1 = toX(p1.time), y1 = toY(p1.price);
  if (x0 == null || y0 == null || x1 == null || y1 == null) return { hit: false, handle: null };
  if (near(x0, y0)) return { hit: true, handle: 'p0' };
  if (near(x1, y1)) return { hit: true, handle: 'p1' };
  // measure: the whole shaded box is its body
  if (d.kind === 'measure') {
    const inBox =
      px >= Math.min(x0, x1) - tol && px <= Math.max(x0, x1) + tol &&
      py >= Math.min(y0, y1) - tol && py <= Math.max(y0, y1) + tol;
    return { hit: inBox, handle: 'whole' };
  }
  // fib: any drawn level line, spanning the two points' x
  if (d.kind === 'fib') {
    const onLine = fibLevels(fibExtraLevels).some((level) => {
      const y = toY(fibLevelPrice(p0.price, p1.price, level));
      return y != null && distToSegment(px, py, x0, y, x1, y) <= tol;
    });
    return { hit: onLine, handle: 'whole' };
  }
  if (d.kind === 'trendline' || d.kind === 'arrow') {
    return { hit: distToSegment(px, py, x0, y0, x1, y1) <= tol, handle: 'whole' };
  }
  // rect: opposite corners (c01 = (x0, y1), c10 = (x1, y0)), then 4 borders
  if (near(x0, y1)) return { hit: true, handle: 'c01' };
  if (near(x1, y0)) return { hit: true, handle: 'c10' };
  const onBorder =
    distToSegment(px, py, x0, y0, x1, y0) <= tol || distToSegment(px, py, x1, y0, x1, y1) <= tol ||
    distToSegment(px, py, x1, y1, x0, y1) <= tol || distToSegment(px, py, x0, y1, x0, y0) <= tol;
  return { hit: onBorder, handle: 'whole' };
}
