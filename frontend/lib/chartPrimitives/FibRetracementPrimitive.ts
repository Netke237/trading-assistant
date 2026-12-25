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
import { FIB_ZONE_HIGH, FIB_ZONE_LOW, fibLabel, fibLevelPrice, fibLevels } from '@/lib/chart/fibRetracement';
import { useDrawingPrefsStore } from '@/lib/drawingPrefsStore';
import type { UpdatablePrimitive } from './types';

const BAND_ALPHA = 0.12;
const LABEL_GAP = 4;

class FibRetracementRenderer implements IPrimitivePaneRenderer {
  constructor(
    private readonly d: Drawing,
    private readonly chart: IChartApi,
    private readonly series: ISeriesApi<'Candlestick'>,
    private readonly customToX?: (time: number) => number | null,
  ) {}

  draw(target: CanvasRenderingTarget2D): void {
    target.useMediaCoordinateSpace(({ context: ctx }) => {
      const toX = (t: number) =>
        this.customToX ? this.customToX(t) : this.chart.timeScale().timeToCoordinate(t as unknown as Time);
      const toY = (p: number) => this.series.priceToCoordinate(p);
      const [start, end] = this.d.points;
      if (!start || !end) return;

      const x0 = toX(start.time);
      const x1 = toX(end.time);
      if (x0 == null || x1 == null || toY(start.price) == null || toY(end.price) == null) return;
      const left = Math.min(x0, x1);
      const right = Math.max(x0, x1);

      const { fibExtraLevels, fibZoneHighlight } = useDrawingPrefsStore.getState();

      ctx.save();
      ctx.fillStyle = this.d.color;
      ctx.strokeStyle = this.d.color;
      ctx.setLineDash([]);

      if (fibZoneHighlight) {
        const y50 = toY(fibLevelPrice(start.price, end.price, FIB_ZONE_LOW));
        const y618 = toY(fibLevelPrice(start.price, end.price, FIB_ZONE_HIGH));
        if (y50 != null && y618 != null) {
          ctx.globalAlpha = BAND_ALPHA;
          ctx.fillRect(left, Math.min(y50, y618), right - left, Math.abs(y618 - y50));
          ctx.globalAlpha = 1;
        }
      }

      ctx.font = '12px sans-serif';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'bottom';
      for (const level of fibLevels(fibExtraLevels)) {
        const price = fibLevelPrice(start.price, end.price, level);
        const y = toY(price);
        if (y == null) continue;
        ctx.lineWidth = level === FIB_ZONE_LOW || level === FIB_ZONE_HIGH ? this.d.width + 1 : this.d.width;
        ctx.beginPath();
        ctx.moveTo(left, y);
        ctx.lineTo(right, y);
        ctx.stroke();
        ctx.fillText(fibLabel(level, price), left + LABEL_GAP, y - 2);
      }
      ctx.restore();
    });
  }
}

class FibRetracementPaneView implements IPrimitivePaneView {
  constructor(
    private readonly d: Drawing,
    private readonly chart: IChartApi,
    private readonly series: ISeriesApi<'Candlestick'>,
    private readonly toX?: (time: number) => number | null,
  ) {}

  renderer(): IPrimitivePaneRenderer | null {
    return new FibRetracementRenderer(this.d, this.chart, this.series, this.toX);
  }
}

export class FibRetracementPrimitive implements UpdatablePrimitive {
  private chart: IChartApi | null = null;
  private series: ISeriesApi<'Candlestick'> | null = null;
  private requestUpdateFn?: () => void;
  private unsubscribe?: () => void;

  constructor(
    private d: Drawing,
    private readonly toX?: (time: number) => number | null,
  ) {}

  attached(param: SeriesAttachedParameter): void {
    this.chart = param.chart;
    this.series = param.series as ISeriesApi<'Candlestick'>;
    this.requestUpdateFn = param.requestUpdate;
    // The switches are not part of the drawing: redraw when one changes.
    this.unsubscribe = useDrawingPrefsStore.subscribe(() => param.requestUpdate());
    param.requestUpdate();
  }

  detached(): void {
    this.unsubscribe?.();
  }

  update(drawing: Drawing): void {
    this.d = drawing;
    this.requestUpdateFn?.();
  }

  paneViews(): readonly IPrimitivePaneView[] {
    if (!this.chart || !this.series) return [];
    return [new FibRetracementPaneView(this.d, this.chart, this.series, this.toX)];
  }
}
