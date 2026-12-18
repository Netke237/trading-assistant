import type {
  ISeriesPrimitive,
  IPrimitivePaneView,
  IPrimitivePaneRenderer,
  ISeriesApi,
  SeriesAttachedParameter,
} from 'lightweight-charts';
import type { CanvasRenderingTarget2D } from 'fancy-canvas';

/**
 * One ATR/target line (CHART-LEVELS-ATR T3, D6/D7): a dashed horizontal line
 * at `price` with `label` drawn at its right end. The label text is built by
 * the caller (ChartLevels, from describeTarget); this primitive only draws it.
 */
export interface TargetLineSpec {
  price: number;
  label: string;
  /** A remembered typed price (D8) is drawn solid; a multiple-based line dashed. */
  saved?: boolean;
}

const LINE_RGB = '91, 141, 239';
const LABEL_PAD = 4;

class TargetLineRenderer implements IPrimitivePaneRenderer {
  constructor(
    private readonly t: TargetLineSpec,
    private readonly series: ISeriesApi<'Candlestick'>,
  ) {}

  draw(target: CanvasRenderingTarget2D): void {
    target.useMediaCoordinateSpace(({ mediaSize, context: ctx }) => {
      const y = this.series.priceToCoordinate(this.t.price);
      if (y === null) return;
      ctx.strokeStyle = `rgba(${LINE_RGB}, 0.9)`;
      ctx.lineWidth = 1;
      ctx.setLineDash(this.t.saved ? [] : [6, 4]);
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(mediaSize.width, y);
      ctx.stroke();
      ctx.setLineDash([]);

      if (!this.t.label) return;
      ctx.font = '11px sans-serif';
      ctx.textBaseline = 'bottom';
      ctx.textAlign = 'left';
      const w = ctx.measureText(this.t.label).width;
      const x = Math.max(LABEL_PAD, mediaSize.width - w - LABEL_PAD * 2);
      ctx.fillStyle = `rgba(${LINE_RGB}, 1)`;
      ctx.fillText(this.t.label, x, y - 2);
    });
  }
}

class TargetLinePaneView implements IPrimitivePaneView {
  constructor(
    private readonly t: TargetLineSpec,
    private readonly series: ISeriesApi<'Candlestick'>,
  ) {}

  renderer(): IPrimitivePaneRenderer | null {
    return new TargetLineRenderer(this.t, this.series);
  }
}

export class TargetLinePrimitive implements ISeriesPrimitive {
  private series: ISeriesApi<'Candlestick'> | null = null;

  constructor(private readonly t: TargetLineSpec) {}

  attached(param: SeriesAttachedParameter): void {
    this.series = param.series as ISeriesApi<'Candlestick'>;
    param.requestUpdate();
  }

  detached(): void {
    this.series = null;
  }

  paneViews(): readonly IPrimitivePaneView[] {
    if (!this.series) return [];
    return [new TargetLinePaneView(this.t, this.series)];
  }
}
