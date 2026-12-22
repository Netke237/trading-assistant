'use client';

import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';

export type Interval = '1min' | '5min' | '15min' | '1h' | '4h' | '1D' | '1W';
export type ChartType = 'candle' | 'bar' | 'line';

export interface IndicatorConfig {
  id: string;           // e.g. 'ema-20'
  type: string;         // 'SMA' | 'EMA' | 'RSI' | 'MACD' | 'BB' | 'ATR' | 'VWAP' | 'VOL'
  params: Record<string, number>;
  pane: 'main' | 'sub';
  color: string;
}

export interface PaneLayout {
  mainHeightPct: number;
  subPanes: { id: string; heightPct: number }[];
}

interface ChartState {
  symbol: string;
  symbolName: string;
  interval: Interval;
  chartType: ChartType;
  activeIndicators: IndicatorConfig[];
  paneLayout: PaneLayout;
  paneLayoutsByCount: Record<number, number[]>;
  setSymbol: (s: string) => void;
  setSymbolName: (n: string) => void;
  setInterval: (i: Interval) => void;
  setChartType: (t: ChartType) => void;
  addIndicator: (cfg: IndicatorConfig) => void;
  removeIndicator: (id: string) => void;
  updateIndicator: (id: string, patch: Partial<IndicatorConfig>) => void;
  setPaneLayout: (layout: PaneLayout) => void;
  setPaneRatios: (paneCount: number, ratios: number[]) => void;
}

const DEFAULT_INDICATORS: IndicatorConfig[] = [
  { id: 'ema-20',  type: 'EMA',  params: { period: 20 },  pane: 'main', color: '#4f8ef7' },
  { id: 'ema-50',  type: 'EMA',  params: { period: 50 },  pane: 'main', color: '#e0a030' },
  { id: 'vol',     type: 'VOL',  params: {},               pane: 'sub',  color: '#4a4a6a' },
  { id: 'rsi-14',  type: 'RSI',  params: { period: 14 },  pane: 'sub',  color: '#70b070' },
];

const DEFAULT_PANE_LAYOUT: PaneLayout = {
  mainHeightPct: 60,
  subPanes: [
    { id: 'vol', heightPct: 15 },
    { id: 'rsi-14', heightPct: 25 },
  ],
};

export function defaultPaneRatios(count: number): number[] {
  if (!Number.isFinite(count) || count <= 1) return [100];
  if (count === 2) return [72, 28];
  if (count === 3) return [58, 21, 21];
  const n = Math.floor(count);
  const subCount = n - 1;
  const subExact = 50 / subCount;
  const subRounded = Math.round(subExact * 10) / 10;
  const last = Math.round((50 - subRounded * (subCount - 1)) * 10) / 10;
  if (subRounded > 0 && last > 0 && Number.isFinite(last)) {
    return [50, ...Array<number>(subCount - 1).fill(subRounded), last];
  }
  return [50, ...Array<number>(subCount).fill(subExact)];
}

export function normalizePaneRatios(raw: readonly number[] | undefined, count: number): number[] {
  if (!Number.isFinite(count) || count <= 1) return [100];
  const n = Math.floor(count);
  if (
    !Array.isArray(raw) ||
    raw.length !== n ||
    !raw.every((v) => typeof v === 'number' && Number.isFinite(v) && v > 0)
  ) {
    return defaultPaneRatios(n);
  }
  const sum = raw.reduce((a, b) => a + b, 0);
  if (!Number.isFinite(sum) || sum <= 0) return defaultPaneRatios(n);
  const rounded = raw.map((v) => Math.round((v / sum) * 1000) / 10);
  const restSum = rounded.slice(0, -1).reduce((a, b) => a + b, 0);
  rounded[rounded.length - 1] = Math.round((100 - restSum) * 10) / 10;
  if (rounded.every((v) => Number.isFinite(v) && v > 0)) {
    return rounded;
  }
  return raw.map((v) => (v / sum) * 100);
}

export function sanitizePaneLayoutsByCount(raw: unknown): Record<number, number[]> {
  if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) return {};
  const result: Record<number, number[]> = {};
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    const count = Number(k);
    if (!Number.isSafeInteger(count) || count < 2 || String(count) !== k) continue;
    if (
      !Array.isArray(v) ||
      v.length !== count ||
      !v.every((n) => typeof n === 'number' && Number.isFinite(n) && n > 0)
    ) {
      continue;
    }
    result[count] = normalizePaneRatios(v, count);
  }
  return result;
}

export function migrateChartStore(persistedState: unknown, version: number): ChartState {
  const prev =
    persistedState !== null && typeof persistedState === 'object' && !Array.isArray(persistedState)
      ? (persistedState as Partial<ChartState>)
      : {};
  const next: Partial<ChartState> = { ...prev };
  if (version < 1) {
    next.symbol = prev.symbol ?? 'AAPL';
    next.symbolName = prev.symbol ?? 'AAPL';
    next.interval = prev.interval ?? '1D';
    next.chartType = prev.chartType ?? 'candle';
    next.activeIndicators = Array.isArray(prev.activeIndicators) ? prev.activeIndicators : DEFAULT_INDICATORS;
    next.paneLayout = prev.paneLayout ?? DEFAULT_PANE_LAYOUT;
  }
  if (version < 2) {
    next.symbolName = next.symbolName ?? next.symbol ?? 'AAPL';
  }
  if (version < 3) {
    next.paneLayoutsByCount = sanitizePaneLayoutsByCount(next.paneLayoutsByCount);
  }
  return next as ChartState;
}

export const useChartStore = create<ChartState>()(
  persist(
    (set) => ({
      symbol: 'AAPL',
      symbolName: 'AAPL',
      interval: '1D',
      chartType: 'candle',
      activeIndicators: DEFAULT_INDICATORS,
      paneLayout: DEFAULT_PANE_LAYOUT,
      paneLayoutsByCount: {},
      setSymbol: (symbol) => set({ symbol, symbolName: symbol }),
      setSymbolName: (symbolName) => set({ symbolName }),
      setInterval: (interval) => set({ interval }),
      setChartType: (chartType) => set({ chartType }),
      addIndicator: (cfg) => set(s => ({ activeIndicators: [...s.activeIndicators, cfg] })),
      removeIndicator: (id) => set(s => ({ activeIndicators: s.activeIndicators.filter(i => i.id !== id) })),
      updateIndicator: (id, patch) =>
        set(s => ({ activeIndicators: s.activeIndicators.map(i => (i.id === id ? { ...i, ...patch } : i)) })),
      setPaneLayout: (paneLayout) => set({ paneLayout }),
      setPaneRatios: (paneCount, ratios) => {
        if (!Number.isInteger(paneCount) || paneCount < 2) return;
        const normalized = normalizePaneRatios(ratios, paneCount);
        set((s) => ({
          paneLayoutsByCount: {
            ...s.paneLayoutsByCount,
            [paneCount]: normalized,
          },
        }));
      },
    }),
    {
      name: 'bamendjou:chart',
      storage: createJSONStorage(() => {
        if (typeof window === 'undefined') return undefined as unknown as Storage;
        return localStorage;
      }),
      skipHydration: true,
      partialize: (state) => ({
        symbol: state.symbol,
        symbolName: state.symbolName,
        interval: state.interval,
        chartType: state.chartType,
        activeIndicators: state.activeIndicators,
        paneLayout: state.paneLayout,
        paneLayoutsByCount: state.paneLayoutsByCount,
      }),
      version: 3,
      migrate: migrateChartStore,
    },
  ),
);
