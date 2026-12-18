'use client';
/**
 * Draws daily support/resistance zones and ATR/target lines on the /chart main
 * series (CHART-LEVELS-ATR T3). Mirrors ChartOverlays: on every change it
 * detaches what it attached, then attaches fresh primitives; it detaches all
 * of them on unmount. Renders no DOM.
 *
 * Numbers come from `useDailyLevels` (zones, ATR, last daily close) and from
 * the caller (target prices). Labels use describeTarget (D12), measured from
 * the live price over ALL zones, so a verdict can name a zone that is not
 * drawn. When levels are unavailable no zone is drawn, multiple-based lines
 * are not drawn (their price needs the ATR), and a saved typed price is drawn
 * with "n/a" in place of its ATR distance and verdict (D14).
 */
import { useEffect, useMemo, useRef } from 'react';
import type { IChartApi, ISeriesApi, ISeriesPrimitive } from 'lightweight-charts';
import { describeTarget, priceInWindow } from '@/lib/chartTargets';
import type { DailyLevels } from '@/lib/useDailyLevels';
import { LevelZonePrimitive } from '@/lib/chartPrimitives/LevelZonePrimitive';
import { TargetLinePrimitive } from '@/lib/chartPrimitives/TargetLinePrimitive';

export interface TargetLineInput {
  id: string;
  /** Null when the price could not be computed (priceFromMultiple returned null). */
  price: number | null;
  /** 'saved' = remembered typed price (D8); 'multiple' = anchor +/- k x ATR. */
  source: 'saved' | 'multiple';
}

export interface TargetLine {
  id: string;
  price: number;
  source: 'saved' | 'multiple';
  label: string;
}

/**
 * Which target lines can be drawn and their labels. `hiddenCount` counts the
 * inputs that are not drawn (no price, outside 0.2-5x the last daily close,
 * or a multiple-based line while levels are unavailable), for the "hidden" note.
 */
export function buildTargetLines(
  levels: DailyLevels,
  livePrice: number | null,
  targets: TargetLineInput[],
): { lines: TargetLine[]; hiddenCount: number } {
  const lines: TargetLine[] = [];
  let hiddenCount = 0;
  for (const t of targets) {
    const price = t.price;
    if (price === null || !Number.isFinite(price) || price <= 0) { hiddenCount += 1; continue; }
    const savedMark = t.source === 'saved' ? ' · saved' : '';
    if (levels.status !== 'ok' || livePrice === null) {
      if (t.source !== 'saved') { hiddenCount += 1; continue; }
      lines.push({ id: t.id, price, source: t.source, label: `${price.toFixed(2)} · n/a${savedMark}` });
      continue;
    }
    if (!priceInWindow(price, levels.lastDailyClose)) { hiddenCount += 1; continue; }
    const d = describeTarget(livePrice, price, levels.atr, levels.zones);
    const middle = d.atrFromPrice === null
      ? 'n/a'
      : `${d.atrFromPrice >= 0 ? '+' : ''}${d.atrFromPrice.toFixed(1)} ATR · ${d.relation}`;
    lines.push({ id: t.id, price, source: t.source, label: `${price.toFixed(2)} · ${middle}${savedMark}` });
  }
  return { lines, hiddenCount };
}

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

    for (const p of attachedRef.current) {
      try { series.detachPrimitive(p); } catch { /* ignore */ }
    }
    attachedRef.current = [];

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
