"""Result schema of the Income / Wheel scanner (INCOME-SCANNER-T1/T3, #915).

Every later gate ticket records its drops in `dropped` with the gate that dropped the
stock. Income code never reaches an order, broker, exposure, daily-risk or auto-trade
module (tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

IncomeMode = Literal["monthly_churn", "low_risk_weekly", "set_and_forget", "aggressive_assignment"]
IncomeGate = Literal["market_safety", "universe", "trend", "entry_timing", "rsi_tier",
                     "put_selection", "earnings"]
IncomeIvStatus = Literal["not_checked", "pass", "below_min", "no_iv", "no_chain", "no_expiry_in_window"]
IncomeQuoteState = Literal["live", "one_sided", "session_closed", "stale"]
# Gate 5 (T8): weekly-RSI tier; "below_tiers" = under the lowest configured bound.
IncomeRsiTier = Literal["wait", "otm_put", "atm_put", "buy_shares", "long_call", "below_tiers"]
IncomeEntryTrigger = Literal["day_drop", "pullback"]
# Gate 7 (T11 #929), set for candidates with a put; "not_checked" = no put to compare.
# "unknown" (lookup failed or no date) is shown, never treated as "clear", never dropped.
IncomeEarningsStatus = Literal["not_checked", "not_applicable", "inside", "clear", "unknown"]


class IncomeIvThresholds(BaseModel):
    min_iv_pct: float
    iv_sweet_spot_low_pct: float
    iv_sweet_spot_high_pct: float
    iv_flag_above_pct: float


class IncomeScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: IncomeMode = "monthly_churn"
    beginner_only: bool = False


class DroppedStock(BaseModel):
    symbol: str
    gate: IncomeGate
    reason: str


class PausedStock(BaseModel):
    symbol: str
    reason: str


class WaitingStock(BaseModel):
    symbol: str
    reason: str


class IncomePut(BaseModel):
    """Gate 6 (T9 #927): the put picked to DISPLAY for one stock. Numbers only; nothing is sent.

    Money is rounded to the cent and percents to 2 decimals. credit = the bid (or the configured
    fill toward the ask, rounded down); yield = credit / strike; chance_of_profit_pct =
    1 - |delta| (an approximation); assigned_price = strike - credit (also the breakeven);
    breakeven_distance_pct = (price - assigned_price) / price; collateral = strike x 100 x
    contracts; buy_back_price = credit x (100 - profit_take_pct) / 100 (the buy-back price that
    keeps profit_take_pct of the credit), rounded down.
    """
    option_symbol: str | None = None
    strike: float
    expiry: str | None = None
    dte: int | None = None
    bid: float | None = None
    ask: float | None = None
    credit: float
    credit_fill_pct: float
    yield_pct: float
    # yield_pct x 7 / dte, from the unrounded yield; the rules and ranking of a per_week mode use it.
    yield_per_week_pct: float | None = None
    yield_basis: Literal["period", "per_week"] = "period"
    delta: float | None = None
    chance_of_profit_pct: float
    assigned_price: float
    breakeven_distance_pct: float
    collateral: float
    contracts: int
    buy_back_price: float
    profit_take_pct: float
    open_interest: int | None = None
    spread_pct: float | None = None
    iv_pct: float | None = None
    quote_state: IncomeQuoteState | None = None
    quote_live: bool
    bid_age_s: float | None = None
    labels: list[str] = Field(default_factory=list)


class IncomeCandidate(BaseModel):
    """Filled progressively by T4+ (universe, chain/IV, put selection, card numbers)."""
    symbol: str
    mapped_from: str | None = None
    qualification: Literal["market_cap", "leveraged_etf", "beginner_etf"] | None = None
    market_cap_billion: float | None = None
    fundamentals_score: int | None = None
    fundamentals_quality: str | None = None
    fundamentals_risk: str | None = None
    atm_iv_pct: float | None = None
    atm_iv_display: str | None = None
    atm_strike: float | None = None
    chain_expiry: str | None = None
    chain_dte: int | None = None
    iv_status: IncomeIvStatus = "not_checked"
    iv_in_sweet_spot: bool | None = None
    iv_flags: list[str] = Field(default_factory=list)
    iv_reason: str | None = None
    quote_state: IncomeQuoteState | None = None
    quote_live: bool | None = None
    bid_age_s: float | None = None
    # Gate 3 (T7): green Ripster clouds (of 3) on completed weekly / daily bars; None = not checked.
    weekly_green_clouds: int | None = None
    daily_green_clouds: int | None = None
    # Gate 4 (T8), on completed daily bars: last session vs the one before (percent, 2 decimals),
    # distance below the highest high of the pullback window, and which entry rule hit.
    day_change_pct: float | None = None
    pullback_pct: float | None = None
    recent_high: float | None = None
    entry_triggers: list[IncomeEntryTrigger] = Field(default_factory=list)
    # Gate 5 (T8): Wilder RSI on completed weekly / daily closes (2 decimals); tier from weekly.
    weekly_rsi: float | None = None
    daily_rsi: float | None = None
    rsi_tier: IncomeRsiTier | None = None
    # Gate 6 (T9): the put to sell for the mode, its rank (1 = first; None = not ranked) and,
    # for a stock listed without a put, why ("not ranked: no chain").
    put: IncomePut | None = None
    put_rank: int | None = None
    put_note: str | None = None
    # Gate 7 (T11): the next report's ISO date (None unless found), whose report it is (the
    # company behind a leveraged single-stock fund) and the card's text.
    earnings_status: IncomeEarningsStatus = "not_checked"
    earnings_date: str | None = None
    earnings_symbol: str | None = None
    earnings_text: str | None = None
    fundamentals_flags: list[str] = Field(default_factory=list)


class RipsterCloudSnapshot(BaseModel):
    fast: int
    slow: int
    state: Literal["green", "red", "neutral", "unavailable"]
    verified: bool


class MarketSafety(BaseModel):
    verdict: Literal["not_checked", "safe", "unsafe"] = "not_checked"
    reasons: list[str] = Field(default_factory=list)
    cash_reserve_text: str | None = None
    qqq_weekly_green_clouds: int | None = None
    qqq_weekly_clouds: dict[str, RipsterCloudSnapshot] | None = None
    vix_change_pct: float | None = None
    vix_latest: float | None = None
    macro_events_out_of_date: bool | None = None


class IncomeScanResult(BaseModel):
    mode: IncomeMode
    beginner_only: bool = False
    label: str
    nothing_sent_text: str
    market_safety: MarketSafety
    candidates: list[IncomeCandidate] = Field(default_factory=list)
    paused: list[PausedStock] = Field(default_factory=list)
    waiting: list[WaitingStock] = Field(default_factory=list)
    dropped: list[DroppedStock] = Field(default_factory=list)
    unverified_ripster_clouds: list[str] = Field(default_factory=list)
    config_warnings: list[str] = Field(default_factory=list)
    iv_thresholds: IncomeIvThresholds | None = None


IncomeScanJobStatus = Literal["running", "succeeded", "failed"]


class IncomeScanJobView(BaseModel):
    """INCOME-SCAN-JOB (#971): one background Income scan as the API shows it. `result` is
    set only once it succeeded and is serialised through this response model, the same path
    as POST /api/income/scan's response_model."""
    id: str
    status: IncomeScanJobStatus
    mode: IncomeMode
    beginner_only: bool
    created_at: str
    finished_at: str | None = None
    elapsed_s: float | None = None
    error: Literal["config_unusable", "scan_failed"] | None = None
    message: str | None = None
    result: IncomeScanResult | None = None
