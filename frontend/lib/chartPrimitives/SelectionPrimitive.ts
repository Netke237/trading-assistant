import type {
  IPrimitivePaneView,
  IPrimitivePaneRenderer,
  IChartApi,
  ISeriesApi,
  ISeriesPrimitive,
  SeriesAttachedParameter,
  Time,
} from 'lightweight-charts';
import type { CanvasRenderingTarget2D } from 'fancy-canvas';
import type { Drawing } from '@/types/overlays';
import {
  ARROW_MARKER_H,
  ARROW_MARKER_OFFSET,
  ARROW_MARKER_S,
} from './ArrowUpPrimitive';
import { channelPixels } from '@/lib/chart/channel';

const OUTLINE_COLOR = 'rgba(88, 133, 255, 0.9)';
const HANDLE_FILL = '#1E2335';
const HANDLE_RADIUS = 4.5;
const CENTRE_DOT_RADIUS = 3;
const CIRCLE_HANDLE_RADIUS = 5.5;

function drawHandleDot(ctx: CanvasRenderingContext2D, x: number, y: number, radius: number): void {
  ctx.setLineDash([]);
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, Math.PI * 2);
  ctx.fillStyle = HANDLE_FILL;
  ctx.fill();
  ctx.strokeStyle = OUTLINE_COLOR;
  ctx.lineWidth = 1.5;
  ctx.stroke();
}

class SelectionRenderer implements IPrimitivePaneRenderer {
  constructor(
    private readonly d: Drawing,
    private readonly chart: IChartApi,
    private readonly series: ISeriesApi<'Candlestick'>,
    private readonly customToX?: (time: number) => number | null,
  ) {}

  draw(target: CanvasRenderingTarget2D): void {
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const toX = (t: number) =>
        this.customToX
          ? this.customToX(t)
          : this.chart.timeScale().timeToCoordinate(t as unknown as Time);
      const toY = (p: number): number | null => {
        const coord = this.series.priceToCoordinate(p);
        return coord == null ? null : (coord as number);
      };

      const p0 = this.d.points[0];
      if (!p0) return;

      ctx.save();
      ctx.strokeStyle = OUTLINE_COLOR;
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 3]);

      if (this.d.kind === 'hline') {
        const y = toY(p0.price);
        if (y != null) {
          ctx.beginPath();
          ctx.moveTo(0, y);
          ctx.lineTo(mediaSize.width, y);
          ctx.stroke();
        }
      } else if (this.d.kind === 'text') {
        const x = toX(p0.time);
        const y = toY(p0.price);
        if (x != null && y != null) {
          ctx.strokeRect(x - 4, y - 18, 124, 22);
        }
      } else if (this.d.kind === 'arrow_up') {
        const x = toX(p0.time);
        const y = toY(p0.price);
        if (x != null && y != null) {
          const tipY = y - ARROW_MARKER_OFFSET - ARROW_MARKER_H;
          ctx.strokeRect(
            x - ARROW_MARKER_S - 2,
            tipY - 2,
            ARROW_MARKER_S * 2 + 4,
            ARROW_MARKER_H + 4,
          );
        }
      } else if (this.d.kind === 'arrow_down') {
        const x = toX(p0.time);
        const y = toY(p0.price);
        if (x != null && y != null) {
          const baseY = y + ARROW_MARKER_OFFSET;
          ctx.strokeRect(
            x - ARROW_MARKER_S - 2,
            baseY - 2,
            ARROW_MARKER_S * 2 + 4,
            ARROW_MARKER_H + 4,
          );
        }
      } else if (this.d.kind === 'circle') {
        const p1 = this.d.points[1];
        if (p1) {
          const x0 = toX(p0.time);
          const y0 = toY(p0.price);
          const x1 = toX(p1.time);
          const y1 = toY(p1.price);
          if (x0 != null && y0 != null && x1 != null && y1 != null) {
            const radius = Math.hypot(x1 - x0, y1 - y0);
            ctx.beginPath();
            ctx.arc(x0, y0, radius + 2, 0, Math.PI * 2);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(x0, y0);
            ctx.lineTo(x1, y1);
            ctx.stroke();
            drawHandleDot(ctx, x0, y0, CENTRE_DOT_RADIUS);
            drawHandleDot(ctx, x1, y1, CIRCLE_HANDLE_RADIUS);
          }
        }
      } else if (this.d.kind === 'channel') {
        // Outline without the extension (right edge 0).
        const c = channelPixels(this.d, toX, toY, 0);
        const p1 = this.d.points[1];
        if (c && p1) {
          for (const [a, b] of [c.main, c.parallel]) {
            ctx.beginPath();
            ctx.moveTo(a.x, a.y);
            ctx.lineTo(b.x, b.y);
            ctx.stroke();
          }
          for (const h of [c.main[0], c.main[1], c.widthHandle]) drawHandleDot(ctx, h.x, h.y, HANDLE_RADIUS);
        }
      } else if (this.d.kind === 'path') {
        const pts = this.d.points
          .map((pt) => ({ x: toX(pt.time), y: toY(pt.price) }))
          .filter((pt): pt is { x: number; y: number } => pt.x != null && pt.y != null);
        if (pts.length >= 2) {
          ctx.beginPath();
          ctx.moveTo(pts[0].x, pts[0].y);
          for (let i = 1; i < pts.length; i += 1) {
            ctx.lineTo(pts[i].x, pts[i].y);
          }
          ctx.stroke();
        }
        for (const pt of pts) {
          drawHandleDot(ctx, pt.x, pt.y, HANDLE_RADIUS);
        }
      } else if (this.d.kind === 'measure') {
        const p1 = this.d.points[1];
        if (p1) {
          const x0 = toX(p0.time);
          const y0 = toY(p0.price);
          const x1 = toX(p1.time);
          const y1 = toY(p1.price);
          if (x0 != null && y0 != null && x1 != null && y1 != null) {
            ctx.strokeRect(
              Math.min(x0, x1) - 2,
              Math.min(y0, y1) - 2,
              Math.abs(x1 - x0) + 4,
              Math.abs(y1 - y0) + 4,
            );
            drawHandleDot(ctx, x0, y0, HANDLE_RADIUS);
            drawHandleDot(ctx, x1, y1, HANDLE_RADIUS);
          }
        }
      } else if (this.d.kind === 'rect') {
        const p1 = this.d.points[1];
        if (p1) {
          const x0 = toX(p0.time);
          const y0 = toY(p0.price);
          const x1 = toX(p1.time);
          const y1 = toY(p1.price);
          if (x0 != null && y0 != null && x1 != null && y1 != null) {
            ctx.strokeRect(
              Math.min(x0, x1) - 2,
              Math.min(y0, y1) - 2,
              Math.abs(x1 - x0) + 4,
              Math.abs(y1 - y0) + 4,
            );
            drawHandleDot(ctx, x0, y0, HANDLE_RADIUS);
            drawHandleDot(ctx, x1, y1, HANDLE_RADIUS);
            drawHandleDot(ctx, x0, y1, HANDLE_RADIUS);
            drawHandleDot(ctx, x1, y0, HANDLE_RADIUS);
          }
        }
      } else if (this.d.kind === 'trendline' || this.d.kind === 'arrow' || this.d.kind === 'fib') {
        const p1 = this.d.points[1];
        if (p1) {
          const x0 = toX(p0.time);
          const y0 = toY(p0.price);
          const x1 = toX(p1.time);
          const y1 = toY(p1.price);
          if (x0 != null && y0 != null && x1 != null && y1 != null) {
            ctx.beginPath();
            ctx.moveTo(x0, y0);
            ctx.lineTo(x1, y1);
            ctx.stroke();
            drawHandleDot(ctx, x0, y0, HANDLE_RADIUS);
            drawHandleDot(ctx, x1, y1, HANDLE_RADIUS);
          }
        }
      }

      ctx.restore();
    });
  }
}

class SelectionPaneView implements IPrimitivePaneView {
  constructor(
    private readonly d: Drawing,
    private readonly chart: IChartApi,
    private readonly series: ISeriesApi<'Candlestick'>,
    private readonly toX?: (time: number) => number | null,
  ) {}

  renderer(): IPrimitivePaneRenderer | null {
    return new SelectionRenderer(this.d, this.chart, this.series, this.toX);
  }
}

export class SelectionPrimitive implements ISeriesPrimitive {
  private chart: IChartApi | null = null;
  private series: ISeriesApi<'Candlestick'> | null = null;
  private requestUpdateFn?: () => void;

  constructor(
    private d: Drawing | null = null,
    private toX?: (time: number) => number | null,
  ) {}

  attached(param: SeriesAttachedParameter): void {
    this.chart = param.chart;
    this.series = param.series as ISeriesApi<'Candlestick'>;
    this.requestUpdateFn = param.requestUpdate;
    param.requestUpdate();
  }

  update(drawing: Drawing | null, toX?: (time: number) => number | null): void {
    this.d = drawing;
    if (toX !== undefined) {
      this.toX = toX;
    }
    this.requestUpdateFn?.();
  }

  paneViews(): readonly IPrimitivePaneView[] {
    if (!this.chart || !this.series || !this.d) return [];
    return [new SelectionPaneView(this.d, this.chart, this.series, this.toX)];
  }
}
