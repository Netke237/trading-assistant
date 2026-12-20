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

export interface RipsterCloudSnapshot {
  fast: number;
  slow: number;
  state: 'green' | 'red' | 'neutral' | 'unavailable';
  verified: boolean;
}

export interface IncomeScanResult {
  mode: IncomeMode;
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
  candidates: Array<{ symbol: string; mapped_from: string | null }>;
  paused: Array<{ symbol: string; reason: string }>;
  waiting: Array<{ symbol: string; reason: string }>;
  dropped: Array<{ symbol: string; gate: IncomeGate; reason: string }>;
  unverified_ripster_clouds: string[];
  config_warnings: string[];
}

/** Shown before the first scan; a result carries the backend's own text from income_rules.yaml. */
export const INCOME_UNVALIDATED_LABEL = 'Unvalidated';
export const INCOME_NOTHING_SENT_TEXT =
  'Nothing is sent anywhere. This screen shows numbers only; no order is placed and no broker is called.';

export async function runIncomeScan(mode: IncomeMode, signal?: AbortSignal): Promise<IncomeScanResult> {
  const path = '/api/income/scan';
  const res = await fetch(`${getApiBase()}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode }),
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
