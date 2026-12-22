import type {
  ISeriesPrimitive,
  IPrimitivePaneView,
  IPrimitivePaneRenderer,
  ISeriesApi,
  SeriesAttachedParameter,
} from 'lightweight-charts';
import type { CanvasRenderingTarget2D } from 'fancy-canvas';

/**
 * One support/resistance zone as a full-width band (CHART-LEVELS-ATR T3, D3/D4).
 * `weight` (0..1, the zone's strength relative to the strongest zone) sets the
 * fill opacity: weaker zones are fainter. `side` picks the colour (R above
 * price, S below). Purely visual: the zone numbers come from lib/chartLevels.ts.
 */
export interface LevelZoneSpec {
  low: number;
  high: number;
  side: 'R' | 'S';
  weight: number;
}

const MIN_ALPHA = 0.06;
const MAX_ALPHA = 0.3;

/** Fill opacity for a weight; non-finite weights fall back to the faintest. */
export function zoneAlpha(weight: number): number {
  const w = Number.isFinite(weight) ? Math.min(1, Math.max(0, weight)) : 0;
  return MIN_ALPHA + (MAX_ALPHA - MIN_ALPHA) * w;
}

class LevelZoneRenderer implements IPrimitivePaneRenderer {
  constructor(
    private readonly z: LevelZoneSpec,
    private readonly series: ISeriesApi<'Candlestick'>,
  ) {}

  draw(target: CanvasRenderingTarget2D): void {
    target.useMediaCoordinateSpace(({ mediaSize, context: ctx }) => {
      const yHigh = this.series.priceToCoordinate(this.z.high);
      const yLow = this.series.priceToCoordinate(this.z.low);
      if (yHigh === null || yLow === null) return;
      const alpha = zoneAlpha(this.z.weight);
      const rgb = this.z.side === 'R' ? '224, 80, 80' : '76, 175, 80';
      const top = Math.min(yHigh, yLow);
      const height = Math.max(1, Math.abs(yLow - yHigh));
      ctx.fillStyle = `rgba(${rgb}, ${alpha.toFixed(3)})`;
      ctx.fillRect(0, top, mediaSize.width, height);
      ctx.strokeStyle = `rgba(${rgb}, ${Math.min(1, alpha * 2).toFixed(3)})`;
      ctx.lineWidth = 1;
      ctx.strokeRect(0, top, mediaSize.width, height);
    });
  }
}

class LevelZonePaneView implements IPrimitivePaneView {
  constructor(
    private readonly z: LevelZoneSpec,
    private readonly series: ISeriesApi<'Candlestick'>,
  ) {}

  zOrder(): 'bottom' {
    return 'bottom';
  }

  renderer(): IPrimitivePaneRenderer | null {
    return new LevelZoneRenderer(this.z, this.series);
  }
}

export class LevelZonePrimitive implements ISeriesPrimitive {
  private series: ISeriesApi<'Candlestick'> | null = null;

  constructor(private readonly z: LevelZoneSpec) {}

  attached(param: SeriesAttachedParameter): void {
    this.series = param.series as ISeriesApi<'Candlestick'>;
    param.requestUpdate();
  }

  detached(): void {
    this.series = null;
  }

  paneViews(): readonly IPrimitivePaneView[] {
    if (!this.series) return [];
    return [new LevelZonePaneView(this.z, this.series)];
  }
}
