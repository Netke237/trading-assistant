/**
 * Income / Wheel scanner client (INCOME-SCANNER-T1/T3, #915). Scan and display only:
 * this module calls one read-style scan endpoint and nothing else. It never imports a
 * broker, order, exposure, daily-risk or auto-trade module.
 */
import { getApiBase } from '@/lib/apiBase';

export type IncomeMode = 'monthly_churn' | 'low_risk_weekly' | 'set_and_forget' | 'aggressive_assignment';

export const INCOME_MODES: ReadonlyArray<{ id: IncomeMode; label: string }> = [
  { id: 'monthly_churn', label: 'Monthly churn' },
  { id: 'low_risk_weekly', label: 'Low-risk weekly' },
  { id: 'set_and_forget', label: 'Set-and-forget' },
  { id: 'aggressive_assignment', label: 'Aggressive assignment' },
];

export type IncomeGate =
  'market_safety' | 'universe' | 'trend' | 'entry_timing' | 'rsi_tier' | 'put_selection' | 'earnings';

export type IncomeQualification = 'market_cap' | 'leveraged_etf' | 'beginner_etf';

export type IncomeIvStatus =
  'not_checked' | 'pass' | 'below_min' | 'no_iv' | 'no_chain' | 'no_expiry_in_window';

export type IncomeQuoteState = 'live' | 'one_sided' | 'session_closed' | 'stale';

/** Gate 5 (T8): weekly-RSI tier; 'below_tiers' = under the lowest configured bound. */
export type IncomeRsiTier = 'wait' | 'otm_put' | 'atm_put' | 'buy_shares' | 'long_call' | 'below_tiers';

export type IncomeEntryTrigger = 'day_drop' | 'pullback';
/** Gate 7 (T11): against the put's life; "not_checked" = no put to compare. */
export type IncomeEarningsStatus = 'not_checked' | 'not_applicable' | 'inside' | 'clear' | 'unknown';

export interface IncomeIvThresholds {
  min_iv_pct: number;
  iv_sweet_spot_low_pct: number;
  iv_sweet_spot_high_pct: number;
  iv_flag_above_pct: number;
}

/**
 * Gate 6 (T9 #927): the put picked to DISPLAY. Every number comes from the backend, already
 * rounded (money to the cent, percents to 2 decimals); the screen computes none of them.
 */
export interface IncomePut {
  option_symbol?: string | null;
  strike: number;
  expiry?: string | null;
  dte?: number | null;
  bid?: number | null;
  ask?: number | null;
  /** The bid, or credit_fill_pct of the way to the ask (0 = the bid). */
  credit: number;
  credit_fill_pct: number;
  yield_pct: number;
  /** yield_pct x 7 / dte (T10); shown for a per_week mode. */
  yield_per_week_pct?: number | null;
  yield_basis?: 'period' | 'per_week';
  delta?: number | null;
  /** 1 - |delta|: an approximation. */
  chance_of_profit_pct: number;
  /** strike - credit, also the breakeven at expiry. */
  assigned_price: number;
  breakeven_distance_pct: number;
  collateral: number;
  contracts: number;
  buy_back_price: number;
  profit_take_pct: number;
  open_interest?: number | null;
  spread_pct?: number | null;
  /** The put's own mid IV (the candidate's IV line is the at-the-money IV). */
  iv_pct?: number | null;
  quote_state?: IncomeQuoteState | null;
  quote_live: boolean;
  bid_age_s?: number | null;
  labels?: string[];
}

export interface IncomeCandidate {
  symbol: string;
  mapped_from: string | null;
  qualification?: IncomeQualification | null;
  market_cap_billion?: number | null;
  fundamentals_score?: number | null;
  fundamentals_quality?: string | null;
  fundamentals_risk?: string | null;
  atm_iv_pct?: number | null;
  atm_iv_display?: string | null;
  atm_strike?: number | null;
  chain_expiry?: string | null;
  chain_dte?: number | null;
  iv_status?: IncomeIvStatus;
  iv_in_sweet_spot?: boolean | null;
  iv_flags?: string[];
  iv_reason?: string | null;
  quote_state?: IncomeQuoteState | null;
  quote_live?: boolean | null;
  bid_age_s?: number | null;
  /** Gate 4 (T8), completed daily bars: last session vs the one before, percent (2 decimals). */
  day_change_pct?: number | null;
  /** Percent below the highest high of the pullback window. */
  pullback_pct?: number | null;
  recent_high?: number | null;
  entry_triggers?: IncomeEntryTrigger[];
  /** Gate 5 (T8): Wilder RSI on completed weekly / daily closes; the tier comes from weekly. */
  weekly_rsi?: number | null;
  daily_rsi?: number | null;
  rsi_tier?: IncomeRsiTier | null;
  /** Gate 6 (T9): the put to sell, its rank (1 = first; null = not ranked), or why none. */
  put?: IncomePut | null;
  put_rank?: number | null;
  put_note?: string | null;
  /** Gate 7 (T11): against the put's life; "not_checked" = no put to compare. */
  earnings_status?: IncomeEarningsStatus;
  /** ISO date of the next report, null unless one was found. */
  earnings_date?: string | null;
  /** Whose report it is (the company behind a leveraged single-stock fund). */
  earnings_symbol?: string | null;
  /** The card's earnings line, built by the backend. */
  earnings_text?: string | null;
  fundamentals_flags?: string[];
}

export interface RipsterCloudSnapshot {
  fast: number;
  slow: number;
  state: 'green' | 'red' | 'neutral' | 'unavailable';
  verified: boolean;
}

export interface IncomeScanResult {
  mode: IncomeMode;
  beginner_only?: boolean;
  label: string;
  nothing_sent_text: string;
  market_safety: {
    verdict: 'not_checked' | 'safe' | 'unsafe';
    reasons: string[];
    cash_reserve_text: string | null;
    qqq_weekly_green_clouds?: number | null;
    qqq_weekly_clouds?: Record<string, RipsterCloudSnapshot> | null;
    vix_change_pct?: number | null;
    vix_latest?: number | null;
    macro_events_out_of_date?: boolean | null;
  };
  candidates: IncomeCandidate[];
  paused: Array<{ symbol: string; reason: string }>;
  waiting: Array<{ symbol: string; reason: string }>;
  dropped: Array<{ symbol: string; gate: IncomeGate; reason: string }>;
  unverified_ripster_clouds: string[];
  config_warnings: string[];
  iv_thresholds?: IncomeIvThresholds | null;
}

/** Shown before the first scan; a result carries the backend's own text from income_rules.yaml. */
export const INCOME_UNVALIDATED_LABEL = 'Unvalidated';
export const INCOME_NOTHING_SENT_TEXT =
  'Nothing is sent anywhere. This screen shows numbers only; no order is placed and no broker is called.';

export async function runIncomeScan(
  mode: IncomeMode,
  signal?: AbortSignal,
  beginnerOnly?: boolean,
): Promise<IncomeScanResult> {
  const path = '/api/income/scan';
  const res = await fetch(`${getApiBase()}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode, beginner_only: Boolean(beginnerOnly) }),
    signal,
  });
  if (!res.ok) {
    let detail = '';
    try {
      const j = await res.json();
      if (typeof j?.detail === 'string') detail = j.detail;
    } catch { /* not JSON */ }
    throw new Error(`API ${path} → ${res.status}${detail ? `: ${detail}` : ''}`);
  }
  return (await res.json()) as IncomeScanResult;
}
