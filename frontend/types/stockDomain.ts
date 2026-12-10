import type { BacktestArtifactReference } from './backtest';
import type { Status } from '@/lib/status';
import type { SentimentData, FundamentalsOut } from '@/types/domain';
import type { StockExplanation } from './domain';

export interface StrategySignalData {
  strategy: string; entry_price: number; stop_price: number;
  target_price: number; rr_ratio: number; atr: number; detail: Record<string, unknown>;
  /** Backend-computed nearest-first exit ladder; `targets[0] === target_price`.
   *  OPTIONAL, and it must stay optional: `scanStore` persists `stockScanResult`
   *  to localStorage, so a result saved before this field existed rehydrates
   *  without it. Every read site falls back to `[target_price]`, which is why no
   *  store version bump / `migrate()` branch is needed here. Read sites must use
   *  `targets?.length ? … : …` rather than `?? …` — an empty array is also a
   *  "no ladder" case and `??` would not catch it. */
  targets?: number[];
}
export interface BacktestData {
  n_trades: number; win_rate: number; total_return_pct: number;
  max_drawdown_pct: number; expectancy: number; sharpe: number;
  confidence: number | null; passes_gate: boolean; summary_text: string;
  /** STOCKS-T1-FOLLOWUPS F2: trades the backtest closed on time (held the
   *  hold, neither stop nor target), and the hold it ran with. n_time_exits
   *  null or absent = unknown (a result saved before the field); a number with
   *  hold_max_days null = no hold (Intraday horizon or an intraday strategy). */
  n_time_exits?: number | null;
  hold_max_days?: number | null;
}
/** STOCKS-HORIZON-T2: the evidence a cell verdict points at (backend `horizon_verdicts._ref`).
 *  `chance_count` and `survivorship_label` are optional: today's backend does not carry them, and the
 *  UI says so rather than inventing them. */
export interface CellEvidenceRef {
  report_path: string;
  report_sha256: string;
  code_commit: string;
  evidence_sha256: string;
  /** null when the run found no final parameters for the cell (such a cell never passes the bar). */
  params_hash: string | null;
  chance_count?: { bullish_cells_evaluated: number; bullish_cells_passed: number; expected_by_chance: number; formula?: string } | null;
  survivorship_label?: string | null;
}

/** STOCKS-HORIZON-T2: the pooled verdict of a candidate's strategy x direction x tuned-horizon cell,
 *  exactly the backend `CellVerdictOut`. Computed once by the backend; the frontend only renders it. */
export interface CellVerdict {
  state: 'ADOPTED' | 'UNVALIDATED' | 'BLOCKED_BEARISH';
  reason?: string | null;
  failed_criteria: string[];
  evidence_ref?: CellEvidenceRef | null;
  adopted_at?: string | null;
}

export interface PositionCardData extends BacktestArtifactReference {
  symbol: string; company: string; price: number; direction: string;
  strategy: StrategySignalData; backtest: BacktestData;
  stock_score: number; stock_status: Status;
  gate_flags?: Array<{ gate: string; status: 'PASS' | 'CAUTION' | 'REJECT'; detail: string }>;
  shares: number; dollar_risk: number; dollar_size: number;
  confidence: number | null; confidence_text: string | null;
  sector_rs_pct?: number | null;
  next_event_days?: number | null;
  next_event_label?: string | null;
  /** STOCKS-HORIZON-P0B B6: days to the next known earnings at scan time
   *  (null = unknown), and whether they fall inside the scan's veto window
   *  (`StockScanResult.veto_days`). Optional: a result persisted before B6
   *  has neither. Unknown earnings is never a block on stocks. */
  earnings_days?: number | null;
  earnings_veto?: boolean;
  /** EARNINGS-HOLD-TIERS: earnings fall after the veto window but inside a
   *  hold of 90d or more (a warning, not a veto). Absent = not holding. */
  earnings_hold?: boolean;
  sentiment?: SentimentData | null;
  fundamentals?: FundamentalsOut | null;
  /** STOCK-PRES-P1: the scorer's evidence for stock_score — exactly the
   *  backend StockScoreCard.explanation. Its `status` is the SCORER's verdict
   *  before the scan's later caps; the verdict to show is `stock_status`.
   *  Absent on results persisted before P1; null if the backend could not
   *  validate it. */
  stock_explanation?: StockExplanation | null;
  /** STOCKS-HORIZON-T2: the cell verdict decides PASS eligibility; `cell_grant` is minted for an
   *  ADOPTED cell only and is what an OPEN stock order must present; `profile_overridden` = a horizon
   *  profile value was overridden (caps PASS). Absent on a result saved before T2. */
  cell_verdict?: CellVerdict | null;
  cell_grant?: string | null;
  profile_overridden?: boolean;
}
export interface StockPipeline {
  scanned:         number;
  failed_history:  number;
  failed_score:    number;
  failed_signal:   number;
  failed_backtest: number;
  failed_regime?:  number;
  // Undefined means ABSENT, not zero — see the note on OptionsPipeline.
  failed_direction?: number;
  failed_shortlist?: number;
  /** Direction gate, trend UNMEASURED ("no data"; P3A-UNMEASURED-TREND-REMOVE). */
  failed_direction_unmeasured?: number;
  /** The direction-conviction floor this scan applied; null/absent = exempt. */
  direction_min_trend?: number | null;
  other_rejected?: number;
  candidates:      number;
}

export interface StockScanResult {
  report_run_id?: string | null;
  report_generation?: number | null;
  report_persistence?: 'saved' | 'unavailable' | null;
  scan_id: string; timestamp: string;
  candidates: PositionCardData[]; rejected: Array<{symbol: string; reason: string}>;
  pipeline?: StockPipeline;
  original_count?: number;
  shortlist_truncated?: boolean;
  direction_banner?: string;
  /** STOCKS-HORIZON-P0B B6: the red earnings threshold this scan applied:
   *  max(reject_days, hold) for a hold under 90d, reject_days from 90d.
   *  Absent on a result from before B6. */
  veto_days?: number | null;
  /** EARNINGS-HOLD-TIERS: earnings yellow from veto_days up to below this;
   *  null = no band. Absent on a result saved before it existed. */
  hold_caution_days?: number | null;
  /** The reject window the scan applied (picks the red sentence). */
  reject_days?: number | null;
}

/** STOCK-PRES-P1: one weighted input to the Pre-Breakout `confidence`. */
export interface PreBreakoutConfidenceComponent { score: number; weight: number; contribution: number; }
/** STOCK-PRES-P1: the evidence behind a Pre-Breakout row's `confidence`
 *  (backend `breakout_setup_signal`); no formula change. */
export interface PreBreakoutConfidenceBreakdown {
  fib_used: boolean;
  weights: Record<string, number>;
  components: Record<string, PreBreakoutConfidenceComponent>; // atr, vol, proximity (+ fib)
  unrounded: number;
  confidence: number;
}
export interface FibSwing { low: number | null; high: number | null; }
export interface PreBreakoutResultRow extends BacktestArtifactReference {
  symbol: string; confidence: number; direction: string; metrics: Record<string, number>;
  /** STOCK-PRES-P1. Absent on rows persisted before P1. */
  confidence_breakdown?: PreBreakoutConfidenceBreakdown | null;
  /** Swing low/high the Fib levels were measured from; null when Fib was not used. */
  fib_swing?: FibSwing | null;
}
export interface FibPullbackResultRow extends BacktestArtifactReference {
  symbol: string; direction: string; fib_level_hit: string; fib_dist_pct: number | null;
  at_level: boolean; confidence: number;
  /** STOCK-PRES-P1. Absent on rows persisted before P1. */
  fib_swing?: FibSwing | null;
}

export interface StockFirstPassageTarget {
  price:        number;
  probability:  number;         // 0-1
  expectedDays: number | null;  // median TRADING days to hit; null if probability is 0
}

export interface StockFirstPassageEstimate {
  targets:      StockFirstPassageTarget[];
  invalidation: { probability: number; expectedDays: number | null };
  /** Length of the simulated holding window, in TRADING days — from
   *  scoring_rules.yaml's `confidence_backtest.<horizon>.n_days`. A probability
   *  without its window is meaningless, so this is always rendered alongside. */
  horizonDays:  number;
  /** Non-null when the model is a poor fit for this strategy (mean_reversion_*).
   *  Rendered verbatim; the decision of WHEN to set it lives in the backend. */
  modelCaveat:  string | null;
}

// ─── Stocks arithmetic plan (piece 6) ────────────────────────────────────────
//
// The response of `POST /api/stocks/exit-plan` — the options exit plan with the
// premium half removed. There is deliberately NO stop-cost field, no premium,
// no strike, no DTE, no IV and no delta: a stock's stop cost is exact
// (`riskPerShare` x shares), so the options gate's question does not exist here
// and a badge that looked like it would answer a different one. A backend test
// asserts on the response's key set that none of those fields can leak back in.

export interface StockExitPlanStop {
  price:                number;
  source:               'structural' | 'atr_widened';
  structuralSource:     'order_block' | 'swing_low' | 'swing_high' | null;
  structuralConfidence: number | null;
  structuralPrice:      number | null;
  atrFloorPrice:        number;
  /** |structural − ATR floor| — how far apart the two candidate levels were.
   *  null when no structural level was found to compare against. */
  distanceDollar:       number | null;
  /** |entry − stop|. The whole "cost of the stop" for a stock, exactly. */
  riskPerShare:         number;
  /** 0–1, from the same Monte Carlo the targets use. The options card has no
   *  equivalent — it never reported a probability for its stop row. */
  probability:          number;
  /** Median TRADING days to reach the stop; null when no path reached it. */
  expectedDays:         number | null;
}

export interface StockExitPlanTargetRow {
  rrRatio:         number;
  /** entry ± rrRatio × riskPerShare, exactly — the backend quantizes the stop
   *  to cents before building this, so the chain reconciles on screen. */
  arithmeticPrice: number;
  /** The price actually used: `arithmeticPrice`, or the structural level it
   *  snapped onto. */
  price:           number;
  tpSource:        'arithmetic' | 'structural_snap';
  structuralPrice: number | null;
  /** |structural − arithmetic|; null when no structural level lies ahead. */
  distanceDollar:  number | null;
  /** The snap band (0.3 × ATR). Always computable, even with nothing to
   *  compare against. */
  toleranceDollar: number;
  /** |target − entry|, measured to `price` — the level actually used, not the
   *  arithmetic one, or the R:R printed beside it describes a different trade. */
  rewardPerShare:  number;
  probability:     number;
  expectedDays:    number | null;
  qualityGood:     boolean;
  qualityReasons:  string[];
}

/** One target's row of the two-barrier stock race. The three probabilities are
 *  an ATTRIBUTION — every simulated path lands in exactly one — so they sum to
 *  100%, unlike `stop.probability` and `targets[].probability`, which are each
 *  measured on their own and routinely sum past it. */
export interface StockRaceOutcome {
  targetPrice:   number;
  pTargetFirst:  number;
  pStopFirst:    number;
  pNeither:      number;
  /** CONDITIONAL medians — the median day of the paths that resolved THAT way,
   *  not of all paths. They therefore differ from the unconditional
   *  `expectedDays` on the rows above. */
  daysTarget:    number | null;
  daysStop:      number | null;
  /** Allocated to hundredths so the three always sum to exactly 1.00. RENDER
   *  THESE, never the raw p* above: re-rounding the raw values in JavaScript is
   *  how a row ends up printing 18% / 40% / 42% and adding to 99%. */
  weightTarget:  number;
  weightStop:    number;
  weightNeither: number;
  /** Mean price at the end of the window over the `pNeither` paths. A stock
   *  that reached no barrier is still an open position at a knowable average
   *  price. null when no path landed in the bucket. */
  terminalMean:  number | null;
}

export interface StockBarrierRace {
  outcomes:  StockRaceOutcome[];
  /** Echo of the barrier actually used, for auditability against `stop.price`. */
  stopPrice: number;
  nPaths:    number;
}

export interface StockExitPlan {
  stop:              StockExitPlanStop;
  targets:           StockExitPlanTargetRow[];
  atr:               number;
  /** floor(riskBudget / riskPerShare); null when either input is non-positive. */
  recommendedShares: number | null;
  /** portfolioValue × maxLossPerTradePct, from the backend's risk_rules.yaml —
   *  surfaced so the division above is checkable rather than trusted. */
  riskBudget:        number;
  /** Always 'trading'. The options card counts CALENDAR days; this one counts
   *  trading days, and the difference is disclosed rather than unified because
   *  each basis is correct for its own instrument. The card renders the word. */
  daysBasis:         'trading';
  horizonDays:       number;
  modelCaveat:       string | null;
  race:              StockBarrierRace | null;
}
