'use client';

/*
 * CandlestickChart — thin wrapper around TradingView Lightweight Charts v5.
 *
 * - Pane 0: candles (OHLC)
 * - Additional panes managed by IndicatorPanel for Volume / RSI / MACD
 *
 * Colors are read from tokens at mount and re-applied on theme change
 * (subscribed to useThemeStore). Drift log G8.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import {
  createChart,
  CandlestickSeries,
  LineSeries,
  LineStyle,
  LineType,
  type IPaneApi,
  type IPriceLine,
  type IChartApi,
  type ISeriesApi,
  type Time,
} from 'lightweight-charts';
import { useThemeStore } from '@/lib/theme';
import { IndicatorPanel } from '@/components/molecules/IndicatorPanel';
import { calculateRSI, calculateMACD, calculateVolume } from '@/lib/chart/indicators';
import type { Valuation, ValuationWindow } from '@/lib/api';
import type { Candle, IndicatorType } from '@/types/chart';
import styles from './CandlestickChart.module.css';

interface CandlestickChartProps {
  data: Candle[];
  /**
   * Fixed pixel height. Omit (or pass `'auto'`) to make the chart fill its
   * container — the wrapper uses ResizeObserver to track parent size.
   */
  height?: number | 'auto';
  className?: string;
  showToggles?: boolean;
  defaultIndicators?: IndicatorType[];
  /** Optional scan/display evidence. Non-finite prices are skipped. */
  priceLines?: { price: number; title: string }[];
  /**
   * Optional valuation overlay (ANALYSIS-REDESIGN-P1 T9). When given, a
   * Valuation button appears next to Volume/RSI/MACD. Omitted = the chart is
   * exactly as before. `direction` only changes the legend's wording.
   */
  valuation?: Valuation | null;
  valuationDirection?: 'Bullish' | 'Bearish';
}

/** Whitespace item (no value) = a gap in a line series; never a zero. */
type LinePoint = { time: Time; value?: number };

function pickWindow(v: Valuation, years: number | null): ValuationWindow | null {
  return v.windows.find((w) => w.years === years) ?? null;
}

/** One value per bar; a bar with no (or a non-finite) reading becomes a gap. */
function stepData(
  times: string[],
  w: ValuationWindow | null,
  field: 'cheap' | 'fair' | 'rich' | 'pe',
): LinePoint[] {
  const byDay = new Map<string, number | null | undefined>();
  if (w?.available) for (const p of w.points) byDay.set(p.day, p[field]);
  return times.map((t) => {
    const v = byDay.get(t);
    return typeof v === 'number' && Number.isFinite(v) ? { time: t as Time, value: v } : { time: t as Time };
  });
}

const fmt2 = (n: number | null | undefined) => (typeof n === 'number' && Number.isFinite(n) ? n.toFixed(2) : '—');

/** Read a CSS custom property off :root. */
function token(name: string): string {
  if (typeof window === 'undefined') return '';
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

const INDICATOR_ORDER: IndicatorType[] = ['volume', 'rsi', 'macd'];

export function CandlestickChart({
  data,
  height = 320,
  className,
  showToggles = true,
  defaultIndicators = ['volume', 'rsi'],
  priceLines,
  valuation,
  valuationDirection = 'Bullish',
}: CandlestickChartProps) {
  const theme = useThemeStore((s) => s.theme);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const priceLineHandles = useRef<IPriceLine[]>([]);
  const [chartVersion, setChartVersion] = useState(0);
  const [activeIndicators, setActiveIndicators] = useState<IndicatorType[]>(defaultIndicators);

  const autoFill = height === 'auto';

  // Chart lifecycle — recreate only when layout/theme changes, never on data.
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const bg = token('--bg-surface') || '#1E2335';
    const gridSoft = token('--border-subtle') || '#2A2E42';
    const textDim = token('--text-secondary') || '#787B86';
    const passColor = token('--pass') || '#26A69A';
    const rejColor = token('--reject') || '#EF5350';

    const initialHeight = autoFill ? (el.clientHeight || 320) : (height as number);

    const chart = createChart(el, {
      width: el.clientWidth,
      height: initialHeight,
      layout: {
        background: { color: bg },
        textColor: textDim,
        fontFamily: 'var(--font-mono), JetBrains Mono, monospace',
        fontSize: 11,
      },
      grid: {
        vertLines: { color: gridSoft },
        horzLines: { color: gridSoft },
      },
      rightPriceScale: { borderColor: gridSoft },
      timeScale: { borderColor: gridSoft, timeVisible: false },
      crosshair: { mode: 1 },
    });
    chartRef.current = chart;

    const candle = chart.addSeries(CandlestickSeries, {
      upColor: passColor,
      downColor: rejColor,
      borderUpColor: passColor,
      borderDownColor: rejColor,
      wickUpColor: passColor,
      wickDownColor: rejColor,
    }) as ISeriesApi<'Candlestick'>;
    candleSeriesRef.current = candle;
    setChartVersion((v) => v + 1);

    const applySize = () => {
      chart.applyOptions({
        width: el.clientWidth,
        ...(autoFill ? { height: el.clientHeight } : {}),
      });
    };
    const ro = new ResizeObserver(applySize);
    ro.observe(el);
    window.addEventListener('resize', applySize);

    return () => {
      ro.disconnect();
      window.removeEventListener('resize', applySize);
      // React runs this lifecycle cleanup before the later line-effect cleanup.
      // Remove live handles before disposing the series/chart.
      for (const handle of priceLineHandles.current) candle.removePriceLine(handle);
      priceLineHandles.current = [];
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
    };
  }, [height, theme, autoFill]);

  // Upstream OHLCV providers occasionally emit a NaN bar (thin/halted
  // trading days) that round-trips through JSON as null — lightweight-charts
  // asserts on any non-number field and would otherwise crash the whole
  // chart. Filtered once here so the candle series AND every indicator pane
  // derived from `data` (volume, RSI, MACD — each with its own setData()
  // call in IndicatorPanel) see only clean bars, not just the main pane.
  // Volume is checked separately from OHLC: RSI/MACD never read `volume`
  // (only `close`), and a bar with valid OHLC but a corrupted volume should
  // still plot on the price chart and feed RSI/MACD — it only needs
  // excluding from the volume pane specifically.
  const cleanCandles = useMemo(
    () =>
      data.filter(
        (c) =>
          Number.isFinite(c.open) &&
          Number.isFinite(c.high) &&
          Number.isFinite(c.low) &&
          Number.isFinite(c.close),
      ),
    [data],
  );
  const cleanVolumeCandles = useMemo(
    () => cleanCandles.filter((c) => Number.isFinite(c.volume)),
    [cleanCandles],
  );

  // Data update — never recreates the chart, just replaces series data.
  // chartVersion dep ensures this re-runs after a theme-triggered chart rebuild.
  useEffect(() => {
    const candle = candleSeriesRef.current;
    if (!candle) return;
    candle.setData(
      cleanCandles.map((c) => ({
        time: c.time as Time,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      })),
    );
    chartRef.current?.timeScale().fitContent();
  }, [cleanCandles, chartVersion]);

  // Adapted from PR #224 head 5e8a2d2; content identity avoids literal-array churn.
  const priceLinesKey = JSON.stringify((priceLines ?? []).filter(line => Number.isFinite(line.price)));
  useEffect(() => {
    const candle = candleSeriesRef.current;
    if (!candle || chartVersion === 0) return;
    const lines = JSON.parse(priceLinesKey) as {price: number; title: string}[];
    const color = token('--accent') || token('--graphic-secondary') || '#787B86';
    priceLineHandles.current = lines.map(({price, title}) => candle.createPriceLine({
      price, title, color, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true,
    }));
    return () => {
      if (candleSeriesRef.current !== candle) return;
      for (const handle of priceLineHandles.current) candle.removePriceLine(handle);
      priceLineHandles.current = [];
    };
  }, [priceLinesKey, chartVersion]);

  const indicatorData = useMemo(
    () => ({
      volume: calculateVolume(cleanVolumeCandles),
      rsi: calculateRSI(cleanCandles),
      macd: calculateMACD(cleanCandles),
    }),
    [cleanCandles, cleanVolumeCandles],
  );

  // ── Valuation overlay (optional) ──────────────────────────────────────
  const [valuationOn, setValuationOn] = useState(false);
  const [valYears, setValYears] = useState<number | null>(null);
  const valWindows = valuation?.windows ?? [];
  const activeYears =
    valYears != null && valWindows.some((w) => w.years === valYears)
      ? valYears
      : (valWindows.find((w) => w.years === 3 && w.available) ?? valWindows.find((w) => w.available) ?? valWindows[0])?.years ?? null;
  const activeWindow = valuation ? pickWindow(valuation, activeYears) : null;
  const valSeriesRef = useRef<ISeriesApi<'Line'>[]>([]);
  const peSeriesRef = useRef<ISeriesApi<'Line'> | null>(null);
  const peLineRef = useRef<IPriceLine | null>(null);
  const hasValuation = !!valuation && valuation.available;

  // One time per bar (daily string times only), plus any reading day not on a bar.
  const valTimes = useMemo(() => {
    const set = new Set<string>();
    for (const c of cleanCandles) if (typeof c.time === 'string') set.add(c.time);
    for (const w of valuation?.windows ?? []) for (const p of w.points) set.add(p.day);
    return [...set].sort();
  }, [cleanCandles, valuation]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || chartVersion === 0 || !hasValuation || !valuationOn) return;
    const colors = [
      token('--pass') || '#26A69A',
      token('--accent') || '#2962FF',
      token('--reject') || '#EF5350',
    ];
    const lines = colors.map((color) =>
      chart.addSeries(LineSeries, {
        color, lineWidth: 1, lineType: LineType.WithSteps,
        priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
      }, 0) as ISeriesApi<'Line'>,
    );
    const pane: IPaneApi<Time> = chart.addPane();
    pane.setStretchFactor(0.3);
    const pe = pane.addSeries(LineSeries, {
      color: token('--accent') || '#2962FF', lineWidth: 2,
      priceLineVisible: false, lastValueVisible: false,
    }) as ISeriesApi<'Line'>;
    valSeriesRef.current = lines;
    peSeriesRef.current = pe;
    return () => {
      for (const l of lines) { try { chart.removeSeries(l); } catch { /* chart already gone */ } }
      peLineRef.current = null;
      try { chart.removePane(pane.paneIndex()); } catch { /* pane already gone */ }
      valSeriesRef.current = [];
      peSeriesRef.current = null;
    };
  }, [chartVersion, hasValuation, valuationOn]);

  useEffect(() => {
    const lines = valSeriesRef.current;
    const pe = peSeriesRef.current;
    if (!hasValuation || !valuationOn || lines.length !== 3 || !pe) return;
    (['cheap', 'fair', 'rich'] as const).forEach((f, i) => lines[i].setData(stepData(valTimes, activeWindow, f)));
    pe.setData(stepData(valTimes, activeWindow, 'pe'));
    if (peLineRef.current) { try { pe.removePriceLine(peLineRef.current); } catch { /* gone */ } peLineRef.current = null; }
    if (activeWindow?.available && typeof activeWindow.reference === 'number' && Number.isFinite(activeWindow.reference)) {
      peLineRef.current = pe.createPriceLine({
        price: activeWindow.reference, title: 'median', color: token('--graphic-secondary') || '#787B86',
        lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true,
      });
    }
  }, [hasValuation, valuationOn, valTimes, activeWindow, chartVersion]);

  const toggleIndicator = (type: IndicatorType) => {
    setActiveIndicators((prev) => {
      if (prev.includes(type)) return prev.filter((t) => t !== type);
      return INDICATOR_ORDER.filter((t) => t === type || prev.includes(t));
    });
  };

  return (
    <div className={`${styles.wrapper} ${autoFill ? styles.wrapperAuto : ''}`}>
      {showToggles && (
        <div className={styles.toggleBar}>
          <button className={styles.toggleBtnActive} disabled>
            Candle
          </button>
          {INDICATOR_ORDER.map((ind) => {
            const active = activeIndicators.includes(ind);
            return (
              <button
                key={ind}
                className={active ? styles.toggleBtnActive : styles.toggleBtn}
                onClick={() => toggleIndicator(ind)}
              >
                {ind === 'volume' ? 'Volume' : ind === 'rsi' ? 'RSI' : 'MACD'}
              </button>
            );
          })}
          {hasValuation && (
            <>
              <button
                className={valuationOn ? styles.toggleBtnActive : styles.toggleBtn}
                aria-pressed={valuationOn}
                onClick={() => setValuationOn((v) => !v)}
              >
                Valuation
              </button>
              {valuationOn && valWindows.map((w) => (
                <button
                  key={w.years}
                  className={w.years === activeYears ? styles.toggleBtnActive : styles.toggleBtn}
                  aria-pressed={w.years === activeYears}
                  onClick={() => setValYears(w.years)}
                >
                  {w.years}Y
                </button>
              ))}
            </>
          )}
        </div>
      )}
      <div
        ref={containerRef}
        className={`${styles.chart} ${className ?? ''}`}
        data-autofill={autoFill ? 'true' : undefined}
      />
      {chartRef.current &&
        activeIndicators.map((type) => (
          <IndicatorPanel
            key={`${chartVersion}-${type}`}
            chart={chartRef.current!}
            data={indicatorData[type]}
            type={type}
          />
        ))}
      {hasValuation && valuationOn && valuation && (
        <ValuationLegend v={valuation} w={activeWindow} direction={valuationDirection} />
      )}
    </div>
  );
}

function ValuationLegend({ v, w, direction }: { v: Valuation; w: ValuationWindow | null; direction: 'Bullish' | 'Bearish' }) {
  const last = w?.available && w.points.length ? w.points[w.points.length - 1] : null;
  return (
    <div className={styles.valLegend} data-testid="valuation-legend">
      {!w || !w.available ? (
        <div>Not available for this window{w?.reason ? `: ${w.reason}` : ''}.</div>
      ) : (
        <>
          <div>
            Sample {w.sample_start ?? '—'} to {w.sample_end ?? '—'} · {w.readings} readings
          </div>
          <div>
            <span style={{ color: 'var(--pass)' }}>Cheap {fmt2(last?.cheap)}</span>{' · '}
            <span style={{ color: 'var(--accent)' }}>Fair {fmt2(last?.fair)}</span>{' · '}
            <span style={{ color: 'var(--reject)' }}>Rich {fmt2(last?.rich)}</span>
            {' (last reading, price axis)'}
          </div>
          <div>
            Trailing P/E {last ? last.pe.toFixed(1) : '—'} · median {w.reference != null ? w.reference.toFixed(1) : '—'} (dashed)
            {v.latest_ttm_eps != null ? ` · Trailing EPS ${fmt2(v.latest_ttm_eps)}` : ''}
          </div>
          {!w.current && (
            <div data-testid="valuation-no-reading">
              no reading since {w.latest_reading_date ?? '—'}
              {w.no_reading_reason ? ` (${w.no_reading_reason.replace(/_/g, ' ')})` : ''}
            </div>
          )}
        </>
      )}
      <div>
        {direction === 'Bearish'
          ? 'For a short, a rich reading is the favourable side and a cheap reading is stretched against it.'
          : 'For a long, a cheap reading is the favourable side and a rich reading is stretched against it.'}
      </div>
      <div className={styles.valFoot} data-testid="valuation-footnote">
        A display convention drawn from the company’s own history: not a price target, not intrinsic value, and not a backtest.
      </div>
    </div>
  );
}
