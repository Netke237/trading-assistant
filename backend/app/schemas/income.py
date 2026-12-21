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


class IncomeCandidate(BaseModel):
    """Filled progressively by T4+ (universe, put selection, card numbers)."""
    symbol: str
    mapped_from: str | None = None
    qualification: Literal["market_cap", "leveraged_etf", "beginner_etf"] | None = None
    market_cap_billion: float | None = None
    fundamentals_score: int | None = None
    fundamentals_quality: str | None = None
    fundamentals_risk: str | None = None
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
