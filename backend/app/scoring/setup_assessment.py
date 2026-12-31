"""Structural state and reversal reading of a pullback setup, both directions
(#1158, #1159 / P03.1).

Pure, no I/O. Plan: docs/search-profiles/redesign/P03-941-setup-assessment-plan.md.
All rules are written bullish; a bearish search runs them on reflected prices
(high' = -low, low' = -high) and negates reported price levels back.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Literal, Mapping

from app.scoring.stock_scorer import _atr, _macd_histogram, _rsi
from app.scoring.trend_methods import SwingPoint, _all_bars_valid, _detect_confirmed_swings

SETTINGS_VERSION = "setup-trial-1"  # trial values, uncalibrated

BREAK_TOLERANCE_ATR = {
    "Intraday": 0.25,
    "Swing": 0.50,
    "Position": 0.50,
    "Quarterly": 0.75,
    "SemiAnnual": 0.75,
    "Annual": 1.00,
}
ATR_PERIOD = 14
RSI_PERIOD = 14
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
VOLUME_AVERAGE_BARS = 20
RS_WINDOW_BARS = 5
# Correction depth in pre-correction ATR: a warning only strictly above this.
DEPTH_WARN_ATR = {
    "Intraday": 2.0,
    "Swing": 2.5,
    "Position": 3.0,
    "Quarterly": 3.5,
    "SemiAnnual": 4.0,
    "Annual": 5.0,
}
WEAK_RSI = 40
ADVERSE_ALIGNMENTS = ("Conflicting", "Countertrend", "Opposite")

StructuralState = Literal["Intact", "Under Pressure", "Breached", "Broken", "unavailable"]
RiskBand = Literal["Low", "Moderate", "Elevated", "Severe"]
Condition = Literal[
    "trend_continuation", "healthy_pullback", "recovery", "potential_reversal", "confirmed_reversal"
]


@dataclass(frozen=True)
class SetupAssessment:
    structural_state: StructuralState
    setup_ended: bool
    reason: str
    forming_warning: bool = False
    support: float | None = None
    boundary: float | None = None
    peak_price: float | None = None
    atr_pre: float | None = None
    support_index: int | None = None
    anchor_index: int | None = None
    peak_index: int | None = None
    recovery_groups: tuple[str, ...] = ()
    recovery_qualified: bool = False
    depth_atr: float | None = None
    reversal_groups: tuple[str, ...] = ()
    unavailable_groups: tuple[str, ...] = ()
    risk: RiskBand | None = None
    condition: Condition | None = None
    settings_version: str = SETTINGS_VERSION

    def to_dict(self) -> dict:
        """JSON-safe copy."""
        return {
            key: list(value) if isinstance(value, tuple) else value
            for key, value in asdict(self).items()
        }


def apply_structural_override(status: str, assessment: SetupAssessment) -> str:
    """An ended setup rejects, whatever the score."""
    return "REJECT" if assessment.setup_ended else status


@dataclass(frozen=True)
class _Replay:
    """One anchor walked to a given bar."""

    broken_at: int | None
    breach_open: bool
    reclaimed: bool
    peak: int
    atr_pre: float
    boundary: float
    groups: tuple[str, ...]


def _unavailable(reason: str) -> SetupAssessment:
    return SetupAssessment("unavailable", False, reason)


def _valid_volume(bar: dict) -> bool:
    v = bar.get("volume")
    return (
        not isinstance(v, bool)
        and isinstance(v, (int, float))
        and math.isfinite(v)
        and v >= 0
    )


def _reflect(bar: dict) -> dict:
    return {
        **bar,
        "open": -bar["open"],
        "high": -bar["low"],
        "low": -bar["high"],
        "close": -bar["close"],
    }


def _qualifying_pairs(swings: tuple[SwingPoint, ...]) -> list[tuple[SwingPoint, SwingPoint]]:
    """(support low, anchor high) pairs, a higher high after a higher low, oldest first."""
    highs = [s for s in swings if s.kind == "high"]
    lows = [s for s in swings if s.kind == "low"]
    pairs = []
    for previous, high in zip(highs, highs[1:]):
        before = [s for s in lows if s.index < high.index]
        if high.price > previous.price and len(before) >= 2 and before[-1].price > before[-2].price:
            pairs.append((before[-1], high))
    return pairs


def _rose(series: list[float], t: int, n_bars: int) -> bool:
    """``series`` is aligned to the last bar; False when bar ``t`` has no data."""
    i = t - (n_bars - len(series))
    return i >= 1 and series[i] > series[i - 1]


def _relative_strength(
    bars: list[dict], benchmark_bars: list[dict] | None, first: int, last: int
) -> float | None:
    """Symbol minus benchmark return between two bars (real prices), or None."""
    if not benchmark_bars or first < 0:
        return None
    by_time: dict = {}
    for b in benchmark_bars:
        if not isinstance(b, Mapping):
            return None
        key = b.get("time")
        try:
            if key is None or key in by_time:
                return None
            by_time[key] = b
        except TypeError:  # unhashable time
            return None
    start, end = bars[first], bars[last]
    ref_start, ref_end = by_time.get(start.get("time")), by_time.get(end.get("time"))
    if ref_start is None or ref_end is None or not _all_bars_valid([ref_start, ref_end]):
        return None
    return end["close"] / start["close"] - ref_end["close"] / ref_start["close"]


def _risk_band(state: StructuralState, group_count: int) -> RiskBand:
    if state == "Broken":
        return "Severe"
    if state == "Breached" or group_count >= 3:
        return "Elevated"
    return "Moderate" if group_count else "Low"


def _condition(
    risk: RiskBand, correction: bool, recovered: bool, thesis: bool | None
) -> Condition:
    if risk == "Severe":
        return "confirmed_reversal"
    if risk == "Elevated":
        return "potential_reversal"
    if not correction:
        return "trend_continuation"
    if thesis is False:
        return "potential_reversal"
    return "recovery" if recovered else "healthy_pullback"


def assess_setup(
    bars: list[dict],
    *,
    direction: str,
    horizon_preset: str,
    swing_left: int,
    swing_right: int,
    primary_thesis_intact: bool | None,
    alignment: str | None = None,
    benchmark_bars: list[dict] | None = None,
    forming_bar: dict | None = None,
) -> SetupAssessment:
    """Judge the current setup from settled pullback-timeframe bars, oldest first."""
    if direction not in ("Bullish", "Bearish"):
        raise ValueError(f"unknown direction: {direction!r}")
    if horizon_preset not in BREAK_TOLERANCE_ATR:
        raise ValueError(f"unknown horizon_preset: {horizon_preset!r}")
    if swing_left < 1 or swing_right < 1:
        raise ValueError("swing_left and swing_right must be >= 1")
    if not _all_bars_valid(bars) or not all(_valid_volume(b) for b in bars):
        return _unavailable("invalid_bar_data")

    sign = 1.0 if direction == "Bullish" else -1.0
    view = bars if direction == "Bullish" else [_reflect(b) for b in bars]
    swings = _detect_confirmed_swings(view, swing_left, swing_right)
    pairs = _qualifying_pairs(swings)
    if not pairs:
        return _unavailable("no_confirmed_thesis")

    n = len(view)
    tolerance = BREAK_TOLERANCE_ATR[horizon_preset]
    closes = [b["close"] for b in view]
    rsi = _rsi(closes, RSI_PERIOD)
    hist = _macd_histogram(closes, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
    swing_lows = [s for s in swings if s.kind == "low"]

    def recovery(
        t: int, breach_open: bool, support: float, peak: int, boundary: float
    ) -> tuple[str, ...]:
        close = closes[t]
        groups = []
        if (
            close > view[t - 1]["high"]
            or (breach_open and close > support)
            or any(
                s.index > peak
                and s.confirmed_at_index <= t
                and s.price >= boundary
                and all(view[j]["low"] >= s.price for j in range(s.index + 1, t + 1))
                for s in swing_lows
            )
        ):
            groups.append("price_structure")
        # RSI and MACD are correlated: one group.
        if _rose(rsi, t, n) or _rose(hist, t, n):
            groups.append("momentum")
        if t >= VOLUME_AVERAGE_BARS and close > closes[t - 1]:
            average = sum(b["volume"] for b in view[t - VOLUME_AVERAGE_BARS:t]) / VOLUME_AVERAGE_BARS
            if view[t]["volume"] > average:
                groups.append("volume")
        strength = _relative_strength(bars, benchmark_bars, t - RS_WINDOW_BARS, t)
        if strength is not None and sign * strength > 0:
            groups.append("relative_strength")
        return tuple(groups)

    def qualified(groups: tuple[str, ...]) -> bool:
        return "price_structure" in groups and len(groups) >= 2

    def replay(low: SwingPoint, high: SwingPoint, end: int) -> _Replay | None:
        """Walk the bars after the anchor high up to ``end``; None when ATR is zero."""
        support = low.price
        highest = peak = high.index
        atr_pre = boundary = 0.0
        breach_open = was_open = reclaimed = False
        broken_at: int | None = None

        def freeze_reference() -> bool:
            nonlocal peak, atr_pre, boundary
            peak = highest
            atr_pre = _atr(view[: peak + 1], ATR_PERIOD)
            boundary = support - tolerance * atr_pre
            return atr_pre > 0

        for t in range(high.index + 1, end + 1):
            # The reference ends at the previous bar: no bar widens its own tolerance.
            if not breach_open and broken_at is None and not freeze_reference():
                return None
            close = closes[t]
            was_open = breach_open
            if broken_at is None:
                if not breach_open:
                    breach_open = close < boundary
                elif (close < boundary and closes[t - 1] < boundary) or (
                    view[t]["high"] >= support and close <= support
                ):
                    broken_at = t
                elif close > support and qualified(recovery(t, True, support, peak, boundary)):
                    breach_open = False
                    reclaimed = True
            if view[t]["high"] > view[highest]["high"]:
                highest = t

        # Reported values include the ``end`` bar.
        if not breach_open and broken_at is None and not freeze_reference():
            return None
        groups = recovery(end, was_open, support, peak, boundary)
        return _Replay(broken_at, breach_open, reclaimed, peak, atr_pre, boundary, groups)

    def keeps_anchor(
        low: SwingPoint, high: SwingPoint, new_low: SwingPoint, new_high: SwingPoint
    ) -> bool:
        """Whether the current anchor, judged as of the new pair's confirmation, stays."""
        if high.index < ATR_PERIOD:
            return False
        then = replay(low, high, new_high.confirmed_at_index)
        if then is None:
            return False
        if then.broken_at is not None:
            # A broken setup gives way only to a high made after the break, above the failed support.
            return new_high.index <= then.broken_at or new_high.price <= low.price
        # A failed level is not left behind by a pattern that stays below it.
        return then.breach_open or (then.reclaimed and new_high.price <= low.price)

    low, high = pairs[0]
    for new_low, new_high in pairs[1:]:
        if not keeps_anchor(low, high, new_low, new_high):
            low, high = new_low, new_high
    run = replay(low, high, n - 1) if high.index >= ATR_PERIOD else None
    if high.index < ATR_PERIOD:
        return _unavailable("insufficient_bars")
    if run is None:
        return _unavailable("zero_atr")

    support = low.price
    broken = run.broken_at is not None
    breach_open, reclaimed, groups = run.breach_open, run.reclaimed, run.groups
    peak, atr_pre, boundary = run.peak, run.atr_pre, run.boundary

    if broken:
        state: StructuralState = "Broken"
    elif breach_open or (reclaimed and primary_thesis_intact is not True):
        state = "Breached"
    elif view[-1]["low"] <= support:
        state = "Under Pressure"
    else:
        state = "Intact"

    # Correction since the peak, read as of the last bar.
    last = n - 1
    after_peak = range(peak + 1, n)
    peak_high = view[peak]["high"]
    correction = any(closes[t] < view[peak]["low"] for t in after_peak)
    depth_atr = (
        (peak_high - min(view[t]["low"] for t in after_peak)) / atr_pre if after_peak else None
    )

    evidence: list[str] = []
    missing: list[str] = []
    if state != "Intact":
        evidence.append("structure")
    if depth_atr is not None and depth_atr > DEPTH_WARN_ATR[horizon_preset]:
        evidence.append("depth")

    if peak + 1 < VOLUME_AVERAGE_BARS:
        missing.append("volume")
    else:
        selling = [view[t]["volume"] for t in after_peak if closes[t] < closes[t - 1]]
        average = (
            sum(b["volume"] for b in view[peak + 1 - VOLUME_AVERAGE_BARS : peak + 1])
            / VOLUME_AVERAGE_BARS
        )
        if selling and sum(selling) / len(selling) > average:
            evidence.append("volume")

    # RSI and MACD are correlated: one group.
    if not rsi and not hist:
        missing.append("momentum")
    elif (rsi and rsi[-1] < WEAK_RSI) or (len(hist) >= 2 and hist[-1] < 0 and hist[-1] < hist[-2]):
        evidence.append("momentum")

    strength = _relative_strength(bars, benchmark_bars, peak, last)
    if strength is None:
        missing.append("relative_strength")
    elif sign * strength < 0:
        evidence.append("relative_strength")

    if alignment is None or alignment == "Unavailable":
        missing.append("alignment")
    elif alignment in ADVERSE_ALIGNMENTS:
        evidence.append("alignment")

    # A confirmed lower high after the peak, then a close under the dip before it.
    if any(
        s.kind == "high"
        and s.index > peak
        and s.price < peak_high
        and closes[last] < min(view[j]["low"] for j in range(peak + 1, s.index))
        for s in swings
    ):
        evidence.append("recovery_behavior")

    risk = _risk_band(state, len(evidence))
    recovered = qualified(groups)

    forming_close = forming_bar.get("close") if isinstance(forming_bar, Mapping) else None
    forming_warning = (
        isinstance(forming_close, (int, float))
        and math.isfinite(forming_close)
        and forming_close > 0
        and sign * forming_close < boundary
    )

    return SetupAssessment(
        structural_state=state,
        setup_ended=broken,
        reason="ok",
        forming_warning=forming_warning,
        support=sign * support,
        boundary=sign * boundary,
        peak_price=sign * view[peak]["high"],
        atr_pre=atr_pre,
        support_index=low.index,
        anchor_index=high.index,
        peak_index=peak,
        recovery_groups=groups,
        recovery_qualified=recovered,
        depth_atr=depth_atr,
        reversal_groups=tuple(evidence),
        unavailable_groups=tuple(missing),
        risk=risk,
        condition=_condition(risk, correction, recovered, primary_thesis_intact),
    )
