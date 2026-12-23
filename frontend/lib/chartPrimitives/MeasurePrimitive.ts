import type {
  IPrimitivePaneView,
  IPrimitivePaneRenderer,
  IChartApi,
  ISeriesApi,
  SeriesAttachedParameter,
  Time,
} from 'lightweight-charts';
import type { CanvasRenderingTarget2D } from 'fancy-canvas';
import type { Drawing } from '@/types/overlays';
import { measureColor, type MeasureLabel } from '@/lib/chart/measure';
import type { UpdatablePrimitive } from './types';

const HEAD = 8; // arrowhead length in pixels
const LINE_HEIGHT = 15;
const PADDING = 6;

// The chart's own candle colours; a Line chart's series has none, so fall back to the tokens they come from.
function candleColors(series: ISeriesApi<'Candlestick'>): { up: string; down: string } {
  const options = series.options() as { upColor?: string; downColor?: string };
  const token = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return {
    up: options.upColor ?? (token('--pass') || '#4caf50'),
    down: options.downColor ?? (token('--reject') || '#e05050'),
  };
}

function drawArrow(ctx: CanvasRenderingContext2D, x0: number, y0: number, x1: number, y1: number): void {
  ctx.beginPath();
  ctx.moveTo(x0, y0);
  ctx.lineTo(x1, y1);
  ctx.stroke();
  if (x0 === x1 && y0 === y1) return;
  const angle = Math.atan2(y1 - y0, x1 - x0);
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x1 - HEAD * Math.cos(angle - Math.PI / 6), y1 - HEAD * Math.sin(angle - Math.PI / 6));
  ctx.lineTo(x1 - HEAD * Math.cos(angle + Math.PI / 6), y1 - HEAD * Math.sin(angle + Math.PI / 6));
  ctx.closePath();
  ctx.fill();
}

class MeasureRenderer implements IPrimitivePaneRenderer {
  constructor(
    private readonly d: Drawing,
    private readonly chart: IChartApi,
    private readonly series: ISeriesApi<'Candlestick'>,
    private readonly customToX?: (time: number) => number | null,
    private readonly labelFor?: (d: Drawing) => MeasureLabel | null,
  ) {}

  draw(target: CanvasRenderingTarget2D): void {
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const toX = (t: number) =>
        this.customToX ? this.customToX(t) : this.chart.timeScale().timeToCoordinate(t as unknown as Time);
      const toY = (p: number) => this.series.priceToCoordinate(p);
      const [start, end] = this.d.points;
      const label = this.labelFor?.(this.d);
      if (!label) return;

      const x0 = toX(start.time);
      const y0 = toY(start.price);
      const x1 = toX(end.time);
      const y1 = toY(end.price);
      if (x0 == null || y0 == null || x1 == null || y1 == null) return;

      const { up, down } = candleColors(this.series);
      const color = measureColor(start.price, end.price, up, down);
      const midX = (x0 + x1) / 2;
      const midY = (y0 + y1) / 2;

      ctx.save();
      ctx.fillStyle = color;
      ctx.strokeStyle = color;
      ctx.lineWidth = this.d.width;
      ctx.setLineDash([]);

      ctx.globalAlpha = 0.15;
      ctx.fillRect(Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0));
      ctx.globalAlpha = 1;
      drawArrow(ctx, midX, y0, midX, y1);
      drawArrow(ctx, x0, midY, x1, midY);

      // The label sits past the end price: above a rise, below a fall, kept inside the pane.
      ctx.font = '12px sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      const w = Math.max(...label.map((line) => ctx.measureText(line).width)) + 2 * PADDING;
      const h = label.length * LINE_HEIGHT + PADDING;
      const wanted = end.price < start.price ? Math.max(y0, y1) + PADDING : Math.min(y0, y1) - PADDING - h;
      const top = Math.max(0, Math.min(wanted, mediaSize.height - h));
      ctx.fillRect(midX - w / 2, top, w, h);
      ctx.fillStyle = '#fff';
      label.forEach((line, i) => {
        ctx.fillText(line, midX, top + PADDING / 2 + LINE_HEIGHT * (i + 0.5));
      });
      ctx.restore();
    });
  }
}

class MeasurePaneView implements IPrimitivePaneView {
  constructor(
    private readonly d: Drawing,
    private readonly chart: IChartApi,
    private readonly series: ISeriesApi<'Candlestick'>,
    private readonly toX?: (time: number) => number | null,
    private readonly labelFor?: (d: Drawing) => MeasureLabel | null,
  ) {}

  renderer(): IPrimitivePaneRenderer | null {
    return new MeasureRenderer(this.d, this.chart, this.series, this.toX, this.labelFor);
  }
}

export class MeasurePrimitive implements UpdatablePrimitive {
  private chart: IChartApi | null = null;
  private series: ISeriesApi<'Candlestick'> | null = null;
  private requestUpdateFn?: () => void;

  constructor(
    private d: Drawing,
    private readonly toX?: (time: number) => number | null,
    private readonly labelFor?: (d: Drawing) => MeasureLabel | null,
  ) {}

  attached(param: SeriesAttachedParameter): void {
    this.chart = param.chart;
    this.series = param.series as ISeriesApi<'Candlestick'>;
    this.requestUpdateFn = param.requestUpdate;
    param.requestUpdate();
  }

  update(drawing: Drawing): void {
    this.d = drawing;
    this.requestUpdateFn?.();
  }

  paneViews(): readonly IPrimitivePaneView[] {
    if (!this.chart || !this.series) return [];
    return [new MeasurePaneView(this.d, this.chart, this.series, this.toX, this.labelFor)];
  }
}
