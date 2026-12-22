'use client';
/**
 * Draws daily support/resistance zones and ATR/target lines on the /chart main
 * series (CHART-LEVELS-ATR T3). Mirrors ChartOverlays: the effect cleanup
 * detaches what it attached, so every change detaches and then attaches fresh
 * primitives, and unmount detaches all of them. Renders no DOM.
 *
 * Numbers come from `useDailyLevels` (zones, ATR, last daily close) and from
 * the caller (target prices). Lines and labels come from buildTargetLines
 * (lib/chartTargets.ts); labels use describeTarget (D12), measured from
 * the live price over ALL zones, so a verdict can name a zone that is not
 * When levels are unavailable no zone is drawn, multiple-based lines are not
 * drawn (their price needs the ATR), and a saved typed price is drawn with
 * "n/a" in place of its ATR distance and verdict (D14) — except while
 * 'symbol mismatch' or 'loading', when saved lines are withheld so they do
 * not draw over the previous symbol's candles (D13).
 */
import { useEffect, useMemo, useRef } from 'react';
import type { IChartApi, ISeriesApi, ISeriesPrimitive } from 'lightweight-charts';
import { buildTargetLines, type TargetLineInput } from '@/lib/chartTargets';
import type { DailyLevels } from '@/lib/useDailyLevels';
import { LevelZonePrimitive } from '@/lib/chartPrimitives/LevelZonePrimitive';
import { TargetLinePrimitive } from '@/lib/chartPrimitives/TargetLinePrimitive';

interface Props {
  chart: IChartApi | null;
  mainSeries: ISeriesApi<'Candlestick'> | null;
  levels: DailyLevels;
  livePrice: number | null;
  targets: TargetLineInput[];
  visible: boolean;
}

export function ChartLevels({ chart, mainSeries, levels, livePrice, targets, visible }: Props) {
  const attachedRef = useRef<ISeriesPrimitive[]>([]);
  const { lines } = useMemo(() => buildTargetLines(levels, livePrice, targets), [levels, livePrice, targets]);

  useEffect(() => {
    if (!chart || !mainSeries) return;
    const series = mainSeries;
    if (!visible) return;

    const attach = (p: ISeriesPrimitive) => {
      series.attachPrimitive(p);
      attachedRef.current.push(p);
    };

    if (levels.status === 'ok') {
      const maxStrength = levels.zones.reduce((m, z) => Math.max(m, z.strength), 0);
      for (const z of levels.shown) {
        const weight = maxStrength > 0 ? z.strength / maxStrength : 0;
        attach(new LevelZonePrimitive({ low: z.low, high: z.high, side: z.side, weight }));
      }
    }
    for (const l of lines) {
      attach(new TargetLinePrimitive({ price: l.price, label: l.label, saved: l.source === 'saved' }));
    }

    return () => {
      for (const p of attachedRef.current) {
        try { series.detachPrimitive(p); } catch { /* ignore */ }
      }
      attachedRef.current = [];
    };
  }, [chart, mainSeries, levels, lines, visible]);

  return null;
}
