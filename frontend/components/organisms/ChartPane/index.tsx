'use client';
import { useEffect, useRef, useCallback } from 'react';
import {
  createChart,
  CandlestickSeries,
  BarSeries,
  LineSeries,
  HistogramSeries,
  type IChartApi,
  type ISeriesApi,
  type Time,
} from 'lightweight-charts';
import type { Candle, Point } from '@/lib/indicators';
import { isMainSeriesId } from '@/lib/chart/mainSeriesId';
import { normalizePaneRatios } from '@/lib/chartStore';
import { useThemeStore } from '@/lib/theme';
import styles from './ChartPane.module.css';

export interface SeriesConfig {
  id: string;
  type: 'Candlestick' | 'Bar' | 'Line' | 'Histogram';
  data: Candle[] | Point[];
  color?: string;
  priceScaleId?: string;
  paneIndex?: number;
}

interface Props {
  series: SeriesConfig[];
  onCrosshairMove?: (time: string | null, values: Record<string, number>) => void;
  height?: number;   // 0 or omitted = fill container height
  chartApiRef?: React.MutableRefObject<IChartApi | null>;
  mainSeriesRef?: React.MutableRefObject<ISeriesApi<'Candlestick'> | null>;
  /** Called whenever the pane-0 main series is created or replaced (e.g. chart-type switch). */
  onSeriesReady?: (chart: IChartApi, series: ISeriesApi<'Candlestick'>) => void;
  /** Optional saved proportional ratios for the current pane count. */
  paneRatios?: number[];
  /** Called on pointer release after dragging a pane separator changes normalized proportions. */
  onPaneRatiosChange?: (ratios: number[]) => void;
}

/** Read a CSS custom property off :root. Mirrors CandlestickChart's helper. */
function token(name: string): string {
  if (typeof window === 'undefined') return '';
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

interface ThemeColors {
  bg: string;
  gridSoft: string;
  textDim: string;
  passColor: string;
  rejColor: string;
  accent: string;
}

function readThemeColors(): ThemeColors {
  return {
    bg:        token('--bg-surface')     || '#0b0b14',
    gridSoft:  token('--border-subtle')  || '#1e1e35',
    textDim:   token('--text-secondary') || '#888',
    passColor: token('--pass')           || '#4caf50',
    rejColor:  token('--reject')         || '#e05050',
    // Neutral default for an unstyled Line series (e.g. ChartWorkspace's main
    // price line in Line-chart mode, which passes no cfg.color). Deliberately
    // NOT passColor/rejColor — those are PASS/REJECT status colors and would
    // make a plain price line always read as "passing" regardless of price
    // action.
    accent:    token('--accent')         || '#4f8ef7',
  };
}

function applyPaneStretchFactors(chart: IChartApi, ratios?: number[]): number[] | null {
  const panes = chart.panes();
  if (panes.length <= 1) return null;
  const target = normalizePaneRatios(ratios, panes.length);
  for (let i = 0; i < panes.length; i++) {
    panes[i].setStretchFactor(target[i]);
  }
  return target;
}

export default function ChartPane({
  series,
  onCrosshairMove,
  height = 0,
  chartApiRef,
  mainSeriesRef,
  onSeriesReady,
  paneRatios,
  onPaneRatiosChange,
}: Props) {
  const theme = useThemeStore((s) => s.theme);
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const colorsRef = useRef<ThemeColors>(readThemeColors());
  const seriesMap = useRef<Map<string, ISeriesApi<'Candlestick' | 'Bar' | 'Line' | 'Histogram'>>>(new Map());
  const onCrosshairMoveRef = useRef(onCrosshairMove);
  const prevPaneCountRef = useRef(0);
  const isFirstThemeRunRef = useRef(true);
  const seriesRef = useRef(series);
  const paneRatiosRef = useRef(paneRatios);
  const onPaneRatiosChangeRef = useRef(onPaneRatiosChange);
  const lastEmittedKeyRef = useRef('');
  const lastAppliedKeyRef = useRef('');
  useEffect(() => { seriesRef.current = series; }, [series]);
  useEffect(() => { onCrosshairMoveRef.current = onCrosshairMove; }, [onCrosshairMove]);
  const onSeriesReadyRef = useRef(onSeriesReady);
  useEffect(() => { onSeriesReadyRef.current = onSeriesReady; }, [onSeriesReady]);
  useEffect(() => { paneRatiosRef.current = paneRatios; }, [paneRatios]);
  useEffect(() => { onPaneRatiosChangeRef.current = onPaneRatiosChange; }, [onPaneRatiosChange]);

  const getHeight = useCallback(() => {
    if (height > 0) return height;
    return containerRef.current?.clientHeight || 400;
  }, [height]);

  const initChart = useCallback(() => {
    if (!containerRef.current) return;
    const colors = readThemeColors();
    colorsRef.current = colors;
    const chart = createChart(containerRef.current, {
      layout: {
        background: { color: colors.bg },
        textColor: colors.textDim,
      },
      grid: {
        vertLines: { color: colors.gridSoft },
        horzLines: { color: colors.gridSoft },
      },
      crosshair: { mode: 1 },
      rightPriceScale: { borderColor: colors.gridSoft },
      timeScale: { borderColor: colors.gridSoft, timeVisible: true },
      width: containerRef.current.clientWidth,
      height: getHeight(),
    });
    chartRef.current = chart;
    if (chartApiRef) chartApiRef.current = chart;

    chart.subscribeCrosshairMove((param) => {
      if (!param.time) { onCrosshairMoveRef.current?.(null, {}); return; }
      const values: Record<string, number> = {};
      seriesMap.current.forEach((s, id) => {
        const v = param.seriesData.get(s);
        if (v && 'close' in v) values[id] = (v as { close: number }).close;
        else if (v && 'value' in v) values[id] = (v as { value: number }).value;
      });
      onCrosshairMoveRef.current?.(String(param.time), values);
    });
  }, [getHeight, chartApiRef]);

  // Chart lifecycle — mount/unmount ONLY. Colors are read once at creation
  // time (correct for the common case: theme was already set in Settings
  // before this component ever mounted). Deliberately NOT keyed on `theme` —
  // see the live-restyle effect below for why a full recreate-on-toggle is
  // avoided here.
  useEffect(() => {
    initChart();
    const containerEl = containerRef.current;
    let dragBefore: number[] | null = null;
    let removeWindowDragListeners: (() => void) | null = null;

    const cleanupDragListeners = () => {
      if (removeWindowDragListeners) {
        removeWindowDragListeners();
        removeWindowDragListeners = null;
      }
      dragBefore = null;
    };

    const onPointerDown = () => {
      cleanupDragListeners();
      const chart = chartRef.current;
      if (!chart) return;
      const panes = chart.panes();
      if (panes.length <= 1) return;
      const before = panes.map((p) => p.getStretchFactor());
      if (!before.every((v) => Number.isFinite(v) && v > 0)) return;
      dragBefore = before;

      const onPointerUp = () => {
        const start = dragBefore;
        cleanupDragListeners();
        const liveChart = chartRef.current;
        if (!liveChart || !start) return;
        const livePanes = liveChart.panes();
        if (livePanes.length !== start.length || livePanes.length <= 1) return;
        const after = livePanes.map((p) => p.getStretchFactor());
        if (!after.every((v) => Number.isFinite(v) && v > 0)) return;
        const normBefore = normalizePaneRatios(start, start.length);
        const normAfter = normalizePaneRatios(after, after.length);
        const hasDiff = normAfter.some((v, i) => Math.abs(v - normBefore[i]) > 0.05);
        if (hasDiff) {
          const key = normAfter.join(',');
          lastEmittedKeyRef.current = key;
          lastAppliedKeyRef.current = key;
          onPaneRatiosChangeRef.current?.(normAfter);
        }
      };

      const onPointerCancel = () => {
        cleanupDragListeners();
      };

      window.addEventListener('pointerup', onPointerUp, { once: true });
      window.addEventListener('pointercancel', onPointerCancel, { once: true });
      removeWindowDragListeners = () => {
        window.removeEventListener('pointerup', onPointerUp);
        window.removeEventListener('pointercancel', onPointerCancel);
      };
    };

    containerEl?.addEventListener('pointerdown', onPointerDown);

    const observer = new ResizeObserver(() => {
      if (chartRef.current && containerRef.current) {
        chartRef.current.applyOptions({
          width: containerRef.current.clientWidth,
          height: getHeight(),
        });
      }
    });
    if (containerEl) observer.observe(containerEl);
    return () => {
      containerEl?.removeEventListener('pointerdown', onPointerDown);
      cleanupDragListeners();
      observer.disconnect();
      chartRef.current?.remove();
      chartRef.current = null;
      seriesMap.current.clear();
      prevPaneCountRef.current = 0;
      lastEmittedKeyRef.current = '';
      lastAppliedKeyRef.current = '';
    };
  }, [initChart]);

  // Live theme toggle while already mounted — restyle in place via
  // lightweight-charts' own applyOptions API, never remove()/createChart()
  // again. ChartWorkspace hangs volume-profile/preview overlays, drag
  // handlers, and a regime-overlay series off this exact chart/series
  // instance; a full teardown-and-recreate on every toggle would put all of
  // that at risk for a color change. Only series tracked in seriesMap (this
  // component's own `series` prop) are restyled; series ChartWorkspace adds
  // directly to the chart outside that prop are untouched, same as before.
  //
  // The actual color read is deferred to the next tick (setTimeout 0), not
  // done synchronously in this effect body. ThemeProvider (an ancestor) sets
  // <html data-theme> — which is what the CSS custom properties read here
  // resolve against — inside its OWN useEffect(..., [theme]). React fires a
  // descendant's passive effects before an ancestor's for the same commit,
  // so this effect runs before ThemeProvider's; reading getComputedStyle
  // synchronously here would see the STALE data-theme attribute and apply
  // last theme's colors, one toggle behind. By the next tick, the whole
  // effect flush for this commit (including ThemeProvider's) has already
  // run, so the DOM attribute — and therefore the tokens — are current.
  useEffect(() => {
    if (isFirstThemeRunRef.current) { isFirstThemeRunRef.current = false; return; }
    const timer = setTimeout(() => {
      const chart = chartRef.current;
      if (!chart) return;
      const colors = readThemeColors();
      colorsRef.current = colors;
      chart.applyOptions({
        layout: { background: { color: colors.bg }, textColor: colors.textDim },
        grid: {
          vertLines: { color: colors.gridSoft },
          horzLines: { color: colors.gridSoft },
        },
        rightPriceScale: { borderColor: colors.gridSoft },
        timeScale: { borderColor: colors.gridSoft },
      });
      seriesMap.current.forEach((s, id) => {
        const cfg = seriesRef.current.find((c) => c.id === id);
        if (!cfg) return;
        if (cfg.type === 'Candlestick') {
          (s as ISeriesApi<'Candlestick'>).applyOptions({
            upColor: colors.passColor, downColor: colors.rejColor,
            wickUpColor: colors.passColor, wickDownColor: colors.rejColor,
          });
        } else if (cfg.type === 'Bar') {
          (s as ISeriesApi<'Bar'>).applyOptions({
            upColor: colors.passColor, downColor: colors.rejColor,
          });
        } else if (!cfg.color) {
          // Only restyle indicator series that didn't request an explicit
          // color — one that did (cfg.color set) keeps the caller's choice.
          (s as ISeriesApi<'Line' | 'Histogram'>).applyOptions({
            color: cfg.type === 'Line' ? colors.accent : colors.gridSoft,
          });
        }
      });
    }, 0);
    // theme is the only real trigger here — series is read via seriesRef
    // (not a dep) so this doesn't refire on every live data tick, only on
    // an actual theme toggle.
    return () => clearTimeout(timer);
  }, [theme]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    const { passColor, rejColor, accent } = colorsRef.current;

    // Remove series not in current config
    seriesMap.current.forEach((s, id) => {
      if (!series.find(c => c.id === id)) {
        chart.removeSeries(s);
        seriesMap.current.delete(id);
      }
    });

    // Remove panes that are now empty (lightweight-charts does not auto-remove them).
    // Iterate from the last pane downward so that removing by index stays correct.
    const panesAfterRemove = chart.panes();
    for (let i = panesAfterRemove.length - 1; i >= 1; i--) {
      if (panesAfterRemove[i].getSeries().length === 0) {
        chart.removePane(i);
      }
    }

    // Add or update series
    series.forEach((cfg) => {
      let s = seriesMap.current.get(cfg.id);
      if (!s) {
        // Gate on id, not type — see isMainSeriesId's own comment (in
        // lib/chart/mainSeriesId.ts) for why. Applied uniformly here rather
        // than duplicated per branch.
        const isMain = (cfg.paneIndex ?? 0) === 0 && isMainSeriesId(cfg.id);
        if (cfg.type === 'Candlestick') {
          s = chart.addSeries(CandlestickSeries, {
            upColor: passColor,
            downColor: rejColor,
            borderVisible: false,
            wickUpColor: passColor,
            wickDownColor: rejColor,
          }, cfg.paneIndex ?? 0);
        } else if (cfg.type === 'Bar') {
          s = chart.addSeries(BarSeries, {
            upColor: passColor, downColor: rejColor,
          }, cfg.paneIndex ?? 0);
        } else if (cfg.type === 'Histogram') {
          s = chart.addSeries(HistogramSeries, {
            color: cfg.color ?? colorsRef.current.gridSoft,
            priceScaleId: cfg.priceScaleId ?? 'right',
          }, cfg.paneIndex ?? 0);
        } else {
          s = chart.addSeries(LineSeries, {
            color: cfg.color ?? accent,
            lineWidth: 1,
            priceScaleId: cfg.priceScaleId ?? 'right',
          }, cfg.paneIndex ?? 0);
        }
        if (isMain) {
          if (mainSeriesRef) mainSeriesRef.current = s as unknown as ISeriesApi<'Candlestick'>;
          onSeriesReadyRef.current?.(chart, s as unknown as ISeriesApi<'Candlestick'>);
        }
        seriesMap.current.set(cfg.id, s);
      }

      if (cfg.type === 'Candlestick' || cfg.type === 'Bar') {
        (s as ISeriesApi<'Candlestick' | 'Bar'>).setData(
          (cfg.data as Candle[])
            .filter(c =>
              Number.isFinite(c.open) && Number.isFinite(c.high) &&
              Number.isFinite(c.low) && Number.isFinite(c.close),
            )
            .map(c => ({
              time: c.time as Time,
              open: c.open, high: c.high, low: c.low, close: c.close,
            }))
        );
      } else {
        (s as ISeriesApi<'Line' | 'Histogram'>).setData(
          (cfg.data as Point[])
            .filter(p => Number.isFinite(p.value))
            .map(p => ({ time: p.time as Time, value: p.value }))
        );
      }
    });

    // Set proportional pane stretch factors only when the pane count changes,
    // not on every data tick.
    const panes = chart.panes();
    const currentPaneCount = panes.length;
    if (currentPaneCount !== prevPaneCountRef.current) {
      prevPaneCountRef.current = currentPaneCount;
      lastEmittedKeyRef.current = '';
      if (currentPaneCount > 1) {
        const applied = applyPaneStretchFactors(chart, paneRatiosRef.current);
        lastAppliedKeyRef.current = applied ? applied.join(',') : '';
      } else {
        lastAppliedKeyRef.current = '';
      }
    }
  }, [series, mainSeriesRef]);

  // Apply external paneRatios updates (e.g. post-mount Zustand rehydrate()).
  // Skip when ratios match what was just emitted by a drag or already applied.
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !paneRatios) return;
    const panes = chart.panes();
    if (panes.length <= 1) return;
    const normalized = normalizePaneRatios(paneRatios, panes.length);
    const key = normalized.join(',');
    if (key === lastEmittedKeyRef.current || key === lastAppliedKeyRef.current) return;
    lastEmittedKeyRef.current = '';
    const applied = applyPaneStretchFactors(chart, normalized);
    lastAppliedKeyRef.current = applied ? applied.join(',') : '';
  }, [paneRatios]);

  return (
    <div
      ref={containerRef}
      className={styles.pane}
      style={height > 0 ? { height } : { height: '100%' }}
    />
  );
}
