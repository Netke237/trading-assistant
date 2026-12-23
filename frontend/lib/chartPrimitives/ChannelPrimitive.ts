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
import { channelPixels, type Pixel } from '@/lib/chart/channel';
import type { UpdatablePrimitive } from './types';

const FILL_ALPHA = 0.1;
const MIDDLE_DASH = [4, 4];

class ChannelRenderer implements IPrimitivePaneRenderer {
  constructor(
    private readonly d: Drawing,
    private readonly chart: IChartApi,
    private readonly series: ISeriesApi<'Candlestick'>,
    private readonly customToX?: (time: number) => number | null,
  ) {}

  draw(target: CanvasRenderingTarget2D): void {
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const toX = (t: number) =>
        this.customToX ? this.customToX(t) : this.chart.timeScale().timeToCoordinate(t as unknown as Time);
      const toY = (p: number) => this.series.priceToCoordinate(p);
      const px = channelPixels(this.d, toX, toY, mediaSize.width);
      if (!px) return;

      const stroke = ([a, b]: [Pixel, Pixel], width: number, dash: number[]) => {
        ctx.lineWidth = width;
        ctx.setLineDash(dash);
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
      };

      ctx.save();
      ctx.fillStyle = this.d.color;
      ctx.strokeStyle = this.d.color;

      ctx.globalAlpha = FILL_ALPHA;
      ctx.beginPath();
      ctx.moveTo(px.main[0].x, px.main[0].y);
      ctx.lineTo(px.main[1].x, px.main[1].y);
      ctx.lineTo(px.parallel[1].x, px.parallel[1].y);
      ctx.lineTo(px.parallel[0].x, px.parallel[0].y);
      ctx.closePath();
      ctx.fill();
      ctx.globalAlpha = 1;

      stroke(px.main, this.d.width, []);
      stroke(px.parallel, this.d.width, []);
      stroke(px.middle, 1, MIDDLE_DASH);
      ctx.restore();
    });
  }
}

class ChannelPaneView implements IPrimitivePaneView {
  constructor(
    private readonly d: Drawing,
    private readonly chart: IChartApi,
    private readonly series: ISeriesApi<'Candlestick'>,
    private readonly toX?: (time: number) => number | null,
  ) {}

  renderer(): IPrimitivePaneRenderer | null {
    return new ChannelRenderer(this.d, this.chart, this.series, this.toX);
  }
}

export class ChannelPrimitive implements UpdatablePrimitive {
  private chart: IChartApi | null = null;
  private series: ISeriesApi<'Candlestick'> | null = null;
  private requestUpdateFn?: () => void;

  constructor(
    private d: Drawing,
    private readonly toX?: (time: number) => number | null,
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
    return [new ChannelPaneView(this.d, this.chart, this.series, this.toX)];
  }
}
