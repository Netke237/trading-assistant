from __future__ import annotations

from app.schemas.payload_depth import validate_payload_depth
import datetime as _dt
from datetime import date
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from app.schemas import SentimentData, FundamentalsOut, StockExplanation
from app.schemas.scan import HorizonSettings
from app.services.horizon_profiles import TunedHorizon


Strategy = Literal["pullback_ema", "breakout_base", "ma_crossover", "mean_reversion_rsi", "mean_reversion_bb", "mean_reversion_vwap", "mean_reversion_multi"]


class StockScanRequest(BaseModel):
    category: Literal["stocks", "pullback"] = "stocks"
    # NUMERIC-API-INPUTS T2: every float is finite or a 422. Inherited by
    # StockAnalysisRequest (pydantic merges a parent's config into a subclass).
    model_config = ConfigDict(allow_inf_nan=False)

    universe:    list[str]
    symbols:     Optional[list[str]] = None   # when set, scan only these tickers
    direction:   Literal["Bullish", "Bearish"]
    horizon:     Literal["Intraday", "Swing", "Position"]
    strategy:    Strategy
    # Strategy fields (STOCKS-HORIZON-T1 H4): Optional, default None. An
    # omitted field takes the backend profile for direction x params horizon
    # (strategy_param_store.get_profile); a value is an explicit override.
    # They used to carry non-None defaults, so the YAML `active:` value of any
    # field the request carries never reached a live scan.
    pullback_tolerance_pct:     Optional[float] = Field(None, gt=0, le=1.0)  # 0 < tolerance ≤ 100%
    pullback_ema_period:        Optional[int]   = Field(None, gt=0)           # EMA to pull back to
    pullback_trend_ema:         Optional[int]   = Field(None, gt=0)           # trend-confirmation EMA
    pullback_ma_type:           Optional[Literal["EMA", "SMA"]] = None
    pullback_require_reversal:  bool  = False                        # require green candle on signal bar (UI toggle, not tuned)
    ma_crossover_fast:      Optional[int]   = Field(None, gt=0)           # fast MA period
    ma_crossover_slow:      Optional[int]   = Field(None, gt=0)           # slow MA period
    ma_crossover_lookback:  Optional[int]   = Field(None, gt=0)           # lookback ≥ 1
    breakout_volume_mult:   Optional[float] = Field(None, gt=1.0)         # must exceed 1× (volume expansion)
    rsi_period:             Optional[int]   = Field(None, gt=0)           # RSI look-back period
    rsi_oversold:           Optional[float] = Field(None, gt=0, le=100)   # RSI oversold threshold
    rsi_overbought:         Optional[float] = Field(None, gt=0, le=100)   # RSI overbought threshold (bearish)
    rsi_trend_sma:          Optional[int]   = Field(None, gt=0)           # trend-confirmation SMA
    require_choppy_regime:  Optional[bool]  = None                        # live filter: only fire when OMM state is Choppy
    # Which tuned horizon's parameters this scan reads. None + a hold (and a
    # non-Intraday scoring horizon) -> horizon_profiles.tuned_params_horizon.
    params_horizon: Optional[TunedHorizon] = None
    # The versioned horizon contract (#938). Absent on older bodies. When
    # present, horizon, hold_max_days and params_horizon must repeat it.
    horizon_settings: Optional[HorizonSettings] = None
    min_price:   Optional[float] = None
    max_price:   Optional[float] = None
    min_cap_usd: Optional[float] = None
    max_cap_usd: Optional[float] = None
    account_size:       float = Field(50_000.0, gt=0)
    # gt=0: a 0 used to be turned into 1% by `_position_size`'s `or 0.01`.
    # None (with no risk_fixed_usd) still means the 1% default, now sized by
    # the conviction multiplier like any other percentage.
    risk_pct:           Optional[float] = Field(0.01, gt=0, le=1)

    @field_validator("risk_pct", mode="before")
    @classmethod
    def _stored_zero_is_unset(cls, v):
        # Decision P3A-STORED-ZERO-RISK-RUNS-AT-DEFAULT-2026-09-25 (Kenneth):
        # scan schedules saved while "Max loss per trade" was 0% carry
        # risk_pct 0 in scan_schedule.yaml. Before gt=0 they sized at the 1%
        # default; they still do (now conviction-adjusted, like any None) rather
        # than failing every fire and 500-ing the whole schedule list. Manual
        # scans never post 0 -- the frontend stops them with a message.
        if v == 0 and not isinstance(v, bool):
            return None
        return v
    # gt=0 and finite (REGIME-SIZING-AUDIT r2 finding 2). Unbounded, -100 sent
    # 1 share with dollar_risk -100; 0 was falsy in `_position_size` and fell
    # through to the 1% default, sizing UP from a request for $0; nan/inf made
    # int() raise in every symbol, which gather() swallowed into an empty scan.
    # No LIVE caller sends this field (no frontend source, no stored schedule),
    # so refusing at the door breaks no live caller. A request SAVED before the bound
    # (stock_scan's last_request_json) could carry one; restore_stock_from_db
    # drops such a request instead of failing startup (r3 finding 2).
    risk_fixed_usd:     Optional[float] = Field(None, gt=0, allow_inf_nan=False)
    # The hold that produced the scan (STOCKS-HORIZON-P0B B6): the earnings veto
    # window is max(reject_days, hold_max_days). None (an older client, or a
    # schedule saved before the field) uses the scoring horizon's preset hold,
    # `stock_scorer.DEFAULT_HOLD_MAX`.
    hold_max_days:      Optional[int] = Field(None, ge=0, le=3650)
    bt_min_trades:      int   = 5
    bt_min_win_rate:    float = 0.45
    shortlist_max_candidates: int = Field(10, gt=0)
    regime_filter: bool = False
    # Step-3 "Min stock score" (decision Q5). Stocks-mode only. A name whose
    # composite score is below it is dropped as a score-gate failure. None =
    # no extra floor beyond the REJECT status (score < caution threshold 35).
    min_stock_score: Optional[float] = Field(None, ge=0, le=100)
    # Per-scan fundamentals-gate overrides
    fundamentals_enabled:        Optional[bool]  = None
    fundamentals_caution_below:  Optional[float] = None
    fundamentals_reject_below:   Optional[float] = None
    fundamentals_de_reject:      Optional[float] = None
    # Per-scan scorer overrides — keys map directly to stock_scorer.py override handlers.
    # Options contract params and the two IV ceilings (iv_abs_pass_max,
    # iv_rank_pass_max) are excluded (irrelevant in stock mode).
    overrides: dict[str, Any] = Field(default_factory=dict)
    # Confidence gate — caps a stock's verdict when signal backtest win-rate is low.
    # When None, the gate is disabled (backend falls back to scoring_rules.yaml defaults).
    confidence_caution_below: Optional[float] = None  # win-rate < this → cap at CAUTION
    confidence_reject_below:  Optional[float] = None  # win-rate < this → cap at REJECT
    # Per-scan ATR win/loss barrier override (asymmetric — must be provided
    # together; a lone target or stop is ignored, see routers/stock_scan.py).
    # When both are None, the per-horizon config in scoring_rules.yaml applies.
    confidence_atr_mult_target: Optional[float] = None
    confidence_atr_mult_stop:   Optional[float] = None
    # Per-scan regime gate overrides — sector headwind thresholds.
    regime_headwind_caution_pct: Optional[float] = None
    regime_headwind_reject_pct:  Optional[float] = None
    # Per-scan fundamentals bearish overrides — applied only on Bearish scans.
    fundamentals_caution_above:  Optional[float] = None
    fundamentals_reject_above:   Optional[float] = None
    # Mean reversion multi-signal params. Optional (H4): None takes the multi
    # profile. min_confirmations > variants and the intraday variant are
    # refused on the MERGED shape (stock_scan._reject_unsupported_multi_variants),
    # so a request with 2 variants against a profile min_confirmations 3 is a
    # 422, not a silently dead scan.
    mean_reversion_variants: Optional[list[str]] = None
    mean_reversion_min_confirmations: Optional[int] = Field(None, ge=1, le=3)
    vwap_lookback:       Optional[int]   = Field(None, gt=0)
    vwap_deviation_pct:  Optional[float] = Field(None, gt=0)

    _validate_payload_depth = field_validator('overrides', mode="before")(validate_payload_depth)

    @model_validator(mode="after")
    def _agree_with_horizon_settings(self) -> "StockScanRequest":
        block = self.horizon_settings
        if block is not None and (self.horizon, self.hold_max_days, self.params_horizon) != (
                block.horizon, block.hold_max_days, block.params_horizon):
            raise ValueError("horizon, hold_max_days and params_horizon must equal horizon_settings")
        return self


class StrategySignalOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    strategy:     str
    entry_price:  float
    stop_price:   float
    target_price: float
    #: Full nearest-first exit ladder; targets[0] == target_price. Defaults to []
    #: so a scan result deserialized from an older persisted session still
    #: validates.
    targets:      list[float] = Field(default_factory=list)
    rr_ratio:     float
    atr:          float
    detail:       dict


class BacktestOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    n_trades:         int
    win_rate:         float
    total_return_pct: float
    max_drawdown_pct: float
    expectancy:       float
    sharpe:           float
    confidence:       Optional[int]
    passes_gate:      bool
    summary_text:     str
    # STOCKS-T1-FOLLOWUPS F2: trades the backtest closed on time (held the
    # hold, neither stop nor target), and the hold it ran with. A new result
    # always carries n_time_exits as an int; None = unknown (a row saved
    # before these fields). hold_max_days None with an int count = no hold.
    n_time_exits:     Optional[int] = None
    hold_max_days:    Optional[int] = None


class CellVerdictOut(BaseModel):
    """STOCKS-HORIZON-T2: the pooled verdict of the candidate's strategy x direction x tuned horizon
    cell (``horizon_verdicts.CellVerdict.as_dict``), computed once by the backend and only rendered
    by the frontend."""
    state: Literal["ADOPTED", "UNVALIDATED", "BLOCKED_BEARISH"]
    reason: Optional[str] = None
    failed_criteria: list[str] = Field(default_factory=list)
    evidence_ref: Optional[dict] = None
    adopted_at: Optional[str] = None


class PositionCardOut(BaseModel):
    backtest_artifact_id: str | None = None
    backtest_artifact_status: Literal["available", "unsupported", "insufficient_history", "invalid_input", "failed", "invalid_evidence", "storage_unavailable", "capture_unavailable", "original_unavailable"] | None = None
    model_config = ConfigDict(populate_by_name=True)
    symbol:       str
    company:      str
    price:        float
    direction:    str
    strategy:     StrategySignalOut
    backtest:     BacktestOut
    stock_score:  int
    stock_status: str
    gate_flags: list["GateFlag"] = Field(default_factory=list)
    shares:       int
    dollar_risk:  float
    dollar_size:  float
    # What `shares` was sized on: "off" (regime_sizing disabled, full risk
    # budget), "measured" (the conviction ramp) or "floor:unmeasured" (the
    # symbol's regime could not be measured, so min_mult). Same vocabulary as
    # the auto-trader's history rows.
    sizing_basis: Optional[str] = None
    confidence:   Optional[int] = None
    confidence_text: Optional[str] = None
    sector_rs_pct: float | None = None   # stock ROC minus SPY ROC; positive = outperforming
    next_event_days: int | None = None    # days to nearest earnings or dividend (>=0)
    next_event_label: str | None = None   # "earnings" | "dividend"
    # Next earnings date in days (None = unknown), and whether it falls inside
    # the scan's veto window (STOCKS-HORIZON-P0B B6).
    earnings_days: Optional[int] = None
    earnings_veto: bool = False
    # EARNINGS-HOLD-TIERS: yellow, earnings after the red window but inside a
    # hold of 90d or more. Default for a result persisted before it existed.
    earnings_hold: bool = False
    sentiment: Optional[SentimentData] = None
    fundamentals: Optional[FundamentalsOut] = None
    # Which tuned horizon's parameters the signal used (None = the direction
    # baseline, no params horizon) and whether a tuned profile existed for it
    # (STOCKS-HORIZON-T1 H4). Defaults so a persisted older result validates.
    params_horizon: Optional[str] = None
    params_source: Literal["tuned", "baseline"] = "baseline"
    # STOCK-PRES-P1: the scorer's own evidence for stock_score (weights, factor
    # components, scorer caps), exactly StockScoreCard.explanation. Scorer-time:
    # its `status` is the SCORER's verdict, before the scan's later caps
    # (missing/low confidence, Bearish, earnings veto). The verdict is
    # stock_status. None on results persisted before P1, or if the evidence
    # failed validation (logged; the candidate is kept).
    stock_explanation: Optional[StockExplanation] = None
    # STOCKS-HORIZON-T2: the cell verdict decides PASS eligibility; ``cell_grant`` is minted for an
    # ADOPTED cell only and is what an OPEN stock order must present (routers/broker.py);
    # ``profile_overridden`` = a horizon-profile value was overridden (caps PASS). Defaults so a
    # result persisted before T2 still validates.
    cell_verdict: Optional[CellVerdictOut] = None
    cell_grant: Optional[str] = None
    profile_overridden: bool = False


class GateFlag(BaseModel):
    gate: str
    status: str                  # 'PASS' | 'CAUTION' | 'REJECT'
    detail: str


class RuleContribution(BaseModel):
    # Mirrors stock_scorer.RuleResult EXACTLY (name/status/score/detail).
    name: str
    status: str                  # 'PASS' | 'CAUTION' | 'REJECT'
    score: Optional[int]         # None: a withheld fundamentals rule
    detail: dict = Field(default_factory=dict)


class EmaTrendOut(BaseModel):
    state: str                   # 'Above' | 'Below'
    ema: float
    last: float
    status: str                  # 'PASS' | 'CAUTION'


class RegimeHorizonBlock(BaseModel):
    horizon: str                 # 'Intraday' | 'Swing' | 'Position'
    timeframe: str
    state: str
    p_stay: float
    stability: str
    regime_age_days: int
    avg_regime_duration: float
    conviction_pct: int
    conviction_label: str
    hmm_state: Optional[str] = None
    alignment: str = "Unavailable"
    transition_row: list[float] = Field(default_factory=list)
    state_order: list[str] = Field(default_factory=list)
    insufficient_data: bool = False


class SectorTileOut(BaseModel):
    name: str
    etf: Optional[str] = None
    change_pct: Optional[float] = None


class SectorRsOut(BaseModel):
    benchmark: str                          # ETF actually used (sector ETF or SPY fallback)
    d1: Optional[float] = None
    w1: Optional[float] = None
    m1: Optional[float] = None


class MarketBackdropOut(BaseModel):
    overall: str
    direction: Optional[str] = None
    vix: Optional[float] = None


class StockAnalysisRequest(StockScanRequest):
    # Override the four required StockScanRequest fields with defaults so the
    # endpoint is callable from `{symbol}` alone (the frontend always sends the
    # real horizon/direction/strategy; defaults exist for tests + safety).
    model_config = ConfigDict(populate_by_name=True)
    symbol: str
    universe: list[str] = Field(default_factory=list)
    direction: Literal["Bullish", "Bearish"] = "Bullish"
    horizon: Literal["Intraday", "Swing", "Position"] = "Swing"
    strategy: Strategy = "pullback_ema"


class ValuationSplitOut(BaseModel):
    ex_date: date
    ratio: float          # new shares per old share: 4-for-1 = 4.0, 1-for-10 = 0.1


class ValuationPointOut(BaseModel):
    day: date
    cheap: float          # stepped lines, on today's share basis
    fair: float
    rich: float
    pe: float


class ValuationWindowOut(BaseModel):
    years: float
    available: bool
    reason: Optional[str] = None
    window_start: Optional[date] = None
    sample_start: Optional[date] = None
    sample_end: Optional[date] = None
    readings: int = 0
    excluded_bars: int = 0
    multiple_cap: Optional[float] = None
    reference: Optional[float] = None
    sigma: Optional[float] = None
    k: Optional[float] = None
    latest_reading_date: Optional[date] = None
    current: bool = False
    no_reading_reason: Optional[str] = None
    points: list[ValuationPointOut] = Field(default_factory=list)


class ValuationPercentileOut(BaseModel):
    richer_than: float    # share of long-history readings strictly below today's P/E
    cheaper_than: float
    years: float
    first: date
    last: date
    readings: int


class ValuationOut(BaseModel):
    """Additive Analysis-page section. `available` False carries a reason and NO number."""
    available: bool
    reason: Optional[str] = None          # code (valuation.REASONS plus index, eps_fetch_failed, valuation_failed)
    reason_text: Optional[str] = None     # plain language
    note: str = ""
    price_as_of: Optional[date] = None
    eps_as_of: Optional[date] = None
    stale_eps: bool = False
    latest_ttm_eps: Optional[float] = None
    non_raw_bars: int = 0
    splits: list[ValuationSplitOut] = Field(default_factory=list)
    percentile: Optional[ValuationPercentileOut] = None
    windows: list[ValuationWindowOut] = Field(default_factory=list)


class PastMovesOut(BaseModel):
    available: bool = False
    reason: Optional[str] = None


class EarningsDetailOut(BaseModel):
    """Built from the SAME single lookup as the scan's earnings gate (never a second one)."""
    date: Optional[_dt.date] = None         # None = unknown (no date, failed lookup or past date)
    days_away: Optional[int] = None
    inside_window: Optional[bool] = None    # the scan's own red/yellow zones; None when unknown
    confirmed: str = "not stated"
    past_moves: PastMovesOut = Field(default_factory=PastMovesOut)


class RewardRiskOut(BaseModel):
    available: bool
    reason: Optional[str] = None
    target_distance_pct: Optional[float] = None   # |target - entry| / entry, from the scan's strategy
    stop_distance_pct: Optional[float] = None
    ratio: Optional[float] = None                 # the strategy's own rr_ratio


class QuarterRowOut(BaseModel):
    end: Optional[date] = None              # None = a quarter missing from every concept
    revenue: Optional[float] = None
    revenue_growth_pct: Optional[float] = None    # versus the same quarter a year earlier
    eps: Optional[float] = None                   # GAAP, today's share basis
    operating_margin_pct: Optional[float] = None
    gross_margin_pct: Optional[float] = None
    implied: bool = False                         # Q4 worked out as fiscal year minus Q1-Q3


class QuarterlyTrendOut(BaseModel):
    available: bool
    reason: Optional[str] = None
    note: str = ""
    eps_note: Optional[str] = None
    quarters: list[QuarterRowOut] = Field(default_factory=list)


class VerdictLaneOut(BaseModel):
    """One lane of the verdict. `outcome` is set on the setup lane only; `lowers` says whether
    this lane moved the result down (valuation and timing can only lower Buy now / Short now)."""
    lane: str
    state: str
    outcome: Optional[str] = None
    lowers: bool = False
    stretched: Optional[bool] = None      # valuation lane only: the reading, even when it is not counted
    reason: Optional[str] = None


class VerdictHeldBackOut(BaseModel):
    gate: str
    status: str
    detail: str


class VerdictNotAvailableOut(BaseModel):
    state: Literal["not_available"] = "not_available"
    reason: str


class VerdictOut(BaseModel):
    """Additive Analysis-page section: one answer on whether the stock is worth acting on now.
    Read-only: it never feeds back into the score, status, gates, ranking or orders."""
    outcome: Literal["Buy now", "Short now", "Watch", "Avoid"]
    direction: str
    horizon: str
    setup: VerdictLaneOut
    valuation: VerdictLaneOut
    timing: VerdictLaneOut
    reasons: list[str] = Field(default_factory=list)          # at most three, in order of effect
    held_back: list[VerdictHeldBackOut] = Field(default_factory=list)
    entry_note: str = ""
    maturity: VerdictNotAvailableOut
    reversal_risk: VerdictNotAvailableOut
    scoring_version: str


class StockAnalysisOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    symbol: str
    company: str
    price: float
    direction: str
    stock_score: Optional[int] = None
    stock_status: str
    stock_explanation: Optional[StockExplanation] = None
    is_index: bool = False
    # Signal-dependent payloads — None when no strategy setup exists (bypass path)
    strategy: Optional[StrategySignalOut] = None
    backtest: Optional[BacktestOut] = None
    confidence: Optional[int] = None
    confidence_text: Optional[str] = None
    sentiment: Optional[SentimentData] = None
    fundamentals: Optional[FundamentalsOut] = None
    next_event_days: Optional[int] = None
    next_event_label: Optional[str] = None
    earnings_days: Optional[int] = None
    earnings_veto: bool = False
    earnings_hold: bool = False
    # Analysis-specific additions
    rules: list[RuleContribution] = Field(default_factory=list)
    gate_flags: list[GateFlag] = Field(default_factory=list)
    ema_trend: Optional[EmaTrendOut] = None
    iv_rank: Optional[float] = None
    regime_by_horizon: dict[str, RegimeHorizonBlock] = Field(default_factory=dict)
    sector: Optional[SectorTileOut] = None
    sector_rs: Optional[SectorRsOut] = None
    market_backdrop: Optional[MarketBackdropOut] = None
    # STOCKS-HORIZON-T2: the cell verdict decides PASS eligibility; ``cell_grant`` is minted for an
    # ADOPTED cell only and is what an OPEN stock order must present (routers/broker.py);
    # ``profile_overridden`` = a horizon-profile value was overridden (caps PASS). Defaults so a
    # result persisted before T2 still validates.
    cell_verdict: Optional[CellVerdictOut] = None
    cell_grant: Optional[str] = None
    profile_overridden: bool = False
    # ANALYSIS-REDESIGN-P1 T4: additive and read-only; never feeds score, status or gates.
    valuation: Optional[ValuationOut] = None
    # ANALYSIS-REDESIGN-P1 T5: additive and read-only, same rule.
    earnings_detail: Optional[EarningsDetailOut] = None
    reward_risk: Optional[RewardRiskOut] = None
    quarterly_trend: Optional[QuarterlyTrendOut] = None
    # ANALYSIS-REDESIGN-P1 T6: additive and read-only, same rule.
    verdict: Optional[VerdictOut] = None


class StockPipeline(BaseModel):
    scanned:         int   # total symbols attempted
    failed_history:  int   # "insufficient history" / "no price data" / "price $..."
    failed_score:    int   # "REJECT score=..."
    failed_signal:   int   # "no {strategy} setup"
    failed_backtest: int   # "backtest gate: ..."
    failed_regime:   int = 0  # filtered out by regime headwind
    # None means ABSENT, not zero -- a result persisted before these existed
    # cannot claim nothing was gated. Same reasoning as OptionsPipeline's.
    failed_direction: Optional[int] = None  # direction-conviction gate
    failed_shortlist: Optional[int] = None  # trimmed by the shortlist cap
    # Direction gate, trend UNMEASURED ("no data", decision
    # P3A-UNMEASURED-TREND-REMOVE-2026-09-25) -- counted apart from
    # failed_direction, which is a measured trend below the floor.
    failed_direction_unmeasured: Optional[int] = None
    # The direction-conviction floor THIS scan applied; None = exempt horizon
    # (or a result persisted before the field existed).
    direction_min_trend: Optional[float] = None
    # Optional for the same reason, and to actually match OptionsPipeline —
    # it was required here while the comment above claimed parity with it.
    other_rejected:  Optional[int] = None   # exceptions / unclassified
    candidates:      int


class StockScanResult(BaseModel):
    report_run_id: Optional[str] = None
    report_generation: Optional[int] = None
    report_persistence: Optional[Literal["saved", "unavailable"]] = None
    scan_id:              str
    timestamp:            str
    candidates:           list[PositionCardOut]
    rejected:             list[dict]
    pipeline:             Optional[StockPipeline] = None
    original_count:       int = 0
    shortlist_truncated:  bool = False
    direction_banner:     Optional[str] = None
    # The RED earnings threshold this scan applied (max(reject_days, hold) under
    # a 90d hold, reject_days from 90d); None on a result persisted before it existed.
    veto_days:            Optional[int] = None
    # End of the yellow band (yellow is veto_days <= d < hold_caution_days);
    # None = no band, or a result persisted before it existed.
    hold_caution_days:    Optional[int] = None
    # The reject window the scan applied, for the client's red-zone sentence.
    reject_days:          Optional[int] = None
