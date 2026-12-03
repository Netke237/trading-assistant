import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';
import { reportingLocalStorage } from './reportingLocalStorage';
import { getRiskSettings, type RiskSettings } from '@/lib/api';
import type { Status } from '@/lib/status';
import { riskBandStatus, worstStatus } from '@/lib/status';
import { exposureMark } from '@/lib/portfolioTotals';
import type {
  PortfolioPosition,
  RiskLimits,
  PortfolioRiskMetrics,
} from '@/types/domain';

// A SHAPE placeholder only (MOBILE-P0-SHARED-STATE, T3b). The backend owns the
// risk limits: until `riskStatus` is 'ready' these numbers are NOT the user's
// limits and no sizing, scan request or exposure metric may use them. Read
// limits through `readyLimits()`, which returns null unless ready.
// T3b-2: every component reader is now gated on riskStatus too. The numbers
// are kept (not zeroed) only because ~40 existing suites seed
// `riskStatus: 'ready'` and rely on them as fixture limits.
const DEFAULT_LIMITS: RiskLimits = {
  maxSingleTradeExposurePct: 0.05,
  maxTotalExposurePct: 0.25,
  maxConcurrentPositions: 10,
  maxDailyRecommendations: 5,
  portfolioValue: 100000,
  maxLossPerTradePct: 0.0375,
  // Decision STOCK-SENDS-STOCK-CAPS-2026-09-27 (mirrors risk_rules.yaml).
  maxSingleStockPositionPct: 0.20,
  maxTotalStockExposurePct: 1.00,
};

const DEFAULT_METRICS: PortfolioRiskMetrics = {
  totalExposurePct: 0,
  concurrentPositions: 0,
  dailyRecommendations: 0,
  largestConcentrationPct: 0,
  largestConcentrationSymbol: '—',
  stockExposurePct: 0,
  largestStockConcentrationPct: 0,
  largestStockConcentrationSymbol: '—',
  status: 'PASS',
};

// `new Date().toISOString().split('T')[0]` derives the date string from the UTC calendar day of
// the live instant, not the user's local calendar day — for a user behind UTC (e.g. US Eastern),
// this resets the daily recommendation counter hours before their actual local midnight, silently
// granting extra daily slots early. Derive the ISO date from local calendar fields instead.
function localTodayIso(): string {
  const d = new Date();
  return new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())).toISOString().split('T')[0];
}

export const RISK_UNAVAILABLE_MESSAGE = 'Risk limits unavailable';

/** loading: nothing heard from the backend yet. ready: the last read was a 2xx.
 *  unavailable: the last read failed (any non-2xx incl. 422, or network). */
export type RiskStatus = 'loading' | 'ready' | 'unavailable';

export interface RiskState {
  /** Valid only while `riskStatus === 'ready'`; otherwise a placeholder. */
  limits: RiskLimits;
  riskStatus: RiskStatus;
  /** Reads GET /settings/risk; the backend wins. */
  hydrateRisk: () => Promise<void>;
  /** Applies a server risk object a caller already read (RiskForm's own GET):
   *  ready + limits + the SERVER's stamp, or unavailable if any limit field is
   *  missing. Returns whether the store is now ready. */
  applyServerRisk: (s: RiskSettings) => boolean;
  /** A caller's own read failed: the limits can no longer be trusted. */
  markRiskUnavailable: () => void;
  dailyRecommendations: number;
  lastResetDate: string;
  metrics: PortfolioRiskMetrics;
  symbols: string[];
  /** ISO timestamp of the last time `portfolioValue` actually changed value
   *  (not merely re-saved at the same figure) — drives the Settings page's
   *  staleness nudge. `portfolioValue` itself is never auto-tracked from
   *  realized/open P&L, so this is the only signal for "is this still
   *  accurate?" null until the user's first edit. */
  portfolioValueUpdatedAt: string | null;
  /** Mirrors an in-progress Settings edit into the store. REFUSED (no-op)
   *  unless `riskStatus === 'ready'`, so it can never turn placeholder limits
   *  into believable ones. It never stamps `portfolioValueUpdatedAt`: the
   *  stamp is the server's, read back via hydrateRisk / applyServerRisk. */
  setLimits: (l: RiskLimits) => void;
  incrementDaily: () => void;
  computeMetrics: (positions: PortfolioPosition[]) => void;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function finiteNumber(value: unknown, fallback: number): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function boundedNumber(value: unknown, fallback: number, min: number, max: number): number {
  const parsed = finiteNumber(value, fallback);
  return parsed >= min && parsed <= max ? parsed : fallback;
}

// v5: the backend owns the limits; a persisted `limits` is no longer trusted as
// truth and is dropped on migration (and no longer written, see partialize).
// The daily counters, symbols and the staleness stamp are kept.
export function migrateRisk(persistedState: unknown, _version: number): Partial<RiskState> {
  const prev = (persistedState as Partial<RiskState> | null) ?? {};
  return {
    dailyRecommendations: Math.max(
      0,
      Math.floor(finiteNumber(prev.dailyRecommendations, 0)),
    ),
    lastResetDate: typeof prev.lastResetDate === 'string'
      ? prev.lastResetDate
      : localTodayIso(),
    symbols: Array.isArray(prev.symbols)
      ? prev.symbols.filter((symbol): symbol is string => typeof symbol === 'string')
      : [],
    // Pre-v3 stores never tracked this: null means "unknown", not "stale today".
    portfolioValueUpdatedAt: typeof prev.portfolioValueUpdatedAt === 'string'
      ? prev.portfolioValueUpdatedAt
      : null,
  };
}

/** The server's risk object as RiskLimits, or null if any field is missing or
 *  not finite (a partial answer is not a ready answer). */
function limitsFromServer(s: RiskSettings): RiskLimits | null {
  const next = {
    portfolioValue: s.portfolioValue,
    maxSingleTradeExposurePct: s.maxSinglePositionPct,
    maxLossPerTradePct: s.maxLossPerTradePct,
    maxTotalExposurePct: s.maxTotalExposurePct,
    maxSingleStockPositionPct: s.maxSingleStockPositionPct,
    maxTotalStockExposurePct: s.maxTotalStockExposurePct,
    maxConcurrentPositions: s.maxConcurrentPositions,
    maxDailyRecommendations: s.maxDailyRecommendations,
  };
  for (const v of Object.values(next)) {
    if (typeof v !== 'number' || !Number.isFinite(v)) return null;
  }
  return next as RiskLimits;
}

let _hydrateSeq = 0;

export const useRiskStore = create<RiskState>()(
  persist(
    (set, get) => ({
      limits: { ...DEFAULT_LIMITS },
      riskStatus: 'loading' as RiskStatus,
      hydrateRisk: async () => {
        const seq = ++_hydrateSeq;
        let next: RiskLimits | null = null;
        let stamp: string | null = null;
        try {
          const s = await getRiskSettings();
          next = limitsFromServer(s);
          stamp = typeof s.portfolioValueUpdatedAt === 'string' ? s.portfolioValueUpdatedAt : null;
        } catch {
          next = null;
        }
        if (seq !== _hydrateSeq) return; // a newer read superseded this one
        if (next) set({ limits: next, riskStatus: 'ready', portfolioValueUpdatedAt: stamp });
        else set({ riskStatus: 'unavailable' });
      },
      applyServerRisk: (s) => {
        ++_hydrateSeq; // supersede any hydrate still in flight
        const next = limitsFromServer(s);
        if (!next) {
          set({ riskStatus: 'unavailable' });
          return false;
        }
        set({
          limits: next,
          riskStatus: 'ready',
          portfolioValueUpdatedAt: typeof s.portfolioValueUpdatedAt === 'string' ? s.portfolioValueUpdatedAt : null,
        });
        return true;
      },
      markRiskUnavailable: () => {
        ++_hydrateSeq;
        set({ riskStatus: 'unavailable' });
      },
      dailyRecommendations: 0,
      lastResetDate: localTodayIso(),
      metrics: { ...DEFAULT_METRICS },
      symbols: [],
      portfolioValueUpdatedAt: null,
      setLimits: (l) => set((s) => (s.riskStatus === 'ready' ? { limits: l } : {})),
      incrementDaily: () => {
        const today = localTodayIso();
        set((s) => {
          if (s.lastResetDate !== today) {
            return { dailyRecommendations: 1, lastResetDate: today };
          }
          return { dailyRecommendations: s.dailyRecommendations + 1 };
        });
      },
      computeMetrics: (positions) => {
        const { dailyRecommendations } = get();
        const limits = readyLimits(get());
        // No exposure metric without the backend's limits.
        if (!limits) {
          set({
            metrics: { ...DEFAULT_METRICS, dailyRecommendations, concurrentPositions: positions.length },
            symbols: positions.map((p) => p.symbol),
          });
          return;
        }
        const portfolioValue = limits.portfolioValue || 1;
        // STOCK-SENDS (decision STOCK-SENDS-STOCK-CAPS-2026-09-27): each kind is
        // judged against its own caps and its totals count only its own rows,
        // as check_position_risk does on the server. Per-symbol grouping runs
        // within each kind.
        const byKind = (stock: boolean) => {
          let total = 0;
          const bySymbol: Record<string, number> = {};
          for (const p of positions) {
            if (p.contract.endsWith('|STOCK') !== stock) continue;
            // No live quote -> valued at entry, never 0 (exposureMark, NO-LIVE-QUOTE NLQ-1).
            const notional = exposureMark(p) * (stock ? 1 : 100) * (p.contracts ?? 1);
            total += notional;
            bySymbol[p.symbol] = (bySymbol[p.symbol] ?? 0) + notional;
          }
          let largestPct = 0;
          let largestSymbol = '—';
          for (const [sym, notional] of Object.entries(bySymbol)) {
            const pct = notional / portfolioValue;
            if (pct > largestPct) {
              largestPct = pct;
              largestSymbol = sym;
            }
          }
          return { pct: total / portfolioValue, largestPct, largestSymbol };
        };
        const option = byKind(false);
        const stock = byKind(true);
        const concurrentPositions = positions.length;

        const statuses: Status[] = [
          riskBandStatus('fraction', option.pct, limits.maxTotalExposurePct),
          riskBandStatus('count', concurrentPositions, limits.maxConcurrentPositions),
          riskBandStatus('count', dailyRecommendations, limits.maxDailyRecommendations),
          riskBandStatus('fraction', option.largestPct, limits.maxSingleTradeExposurePct),
          riskBandStatus('fraction', stock.pct, limits.maxTotalStockExposurePct),
          riskBandStatus('fraction', stock.largestPct, limits.maxSingleStockPositionPct),
        ];

        const status = worstStatus(...statuses);

        set({
          metrics: {
            totalExposurePct: option.pct,
            concurrentPositions,
            dailyRecommendations,
            largestConcentrationPct: option.largestPct,
            largestConcentrationSymbol: option.largestSymbol,
            stockExposurePct: stock.pct,
            largestStockConcentrationPct: stock.largestPct,
            largestStockConcentrationSymbol: stock.largestSymbol,
            status,
          },
          symbols: positions.map((p) => p.symbol),
        });
      },
    }),
    {
      name: 'bamendjou-risk-v1',
      storage: createJSONStorage(() => {
        if (typeof window === 'undefined') return undefined as unknown as Storage;
        return reportingLocalStorage('Risk limits (this browser)');
      }),
      skipHydration: true,
      version: 5,
      migrate: migrateRisk,
      partialize: (state) => ({
        dailyRecommendations: state.dailyRecommendations,
        lastResetDate: state.lastResetDate,
        symbols: state.symbols,
        portfolioValueUpdatedAt: state.portfolioValueUpdatedAt,
      }),
    }
  )
);

/** The limits, or null unless the backend answered (`riskStatus === 'ready'`).
 *  The only sanctioned way for sizing / scan / exposure code to read them. */
export function readyLimits(state: RiskState = useRiskStore.getState()): RiskLimits | null {
  return state.riskStatus === 'ready' ? state.limits : null;
}
