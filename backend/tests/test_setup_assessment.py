"""Setup assessment (#1158 structural state, #1159 reversal reading / P03.1),
synthetic bars.

Every scenario is written bullish; ``assess`` also runs its reflection bearish
and requires equal result fields.

Base path (high = close + 1, low = close - 1): swing low 93 (index 12), swing
high 109 (16), swing low 99 (19, the support), swing high 117 (23, the anchor
peak), then two bars that confirm it (24, 25).
"""
import json
import math

import pytest

from app.scoring import setup_assessment as sa
from app.scoring.stock_scorer import _macd_histogram, _rsi

MIRROR = 250.0
PRICE_FIELDS = ("support", "boundary", "peak_price")

BASE = [100] * 10 + [98, 96, 94, 97, 100, 104, 108, 105, 102, 100, 103, 108, 112, 116, 113, 110]
# Ends on the peak, at index 14; the two bars appended first also confirm it.
# Too short for MACD and the volume average.
SHORT = BASE[9:-2]


def bar(t, close, high=None, low=None, volume=1000.0):
    return {
        "time": t,
        "open": float(close),
        "high": float(close + 1 if high is None else high),
        "low": float(close - 1 if low is None else low),
        "close": float(close),
        "volume": float(volume),
    }


def series(closes, *extra):
    """Bars from a close path, then ``extra`` dicts of ``bar`` keyword arguments."""
    bars = [bar(i, c) for i, c in enumerate(closes)]
    for kwargs in extra:
        bars.append(bar(len(bars), **kwargs))
    return bars


def mirror(b):
    return {
        **b,
        "open": MIRROR - b["open"],
        "high": MIRROR - b["low"],
        "low": MIRROR - b["high"],
        "close": MIRROR - b["close"],
    }


def run(bars, direction="Bullish", **kwargs):
    params = dict(
        direction=direction,
        horizon_preset="Swing",
        swing_left=2,
        swing_right=2,
        primary_thesis_intact=True,
    )
    params.update(kwargs)
    return sa.assess_setup(bars, **params)


def assess(bars, **kwargs):
    bull = run(bars, "Bullish", **kwargs)
    forming = kwargs.get("forming_bar")
    if forming is not None:
        kwargs["forming_bar"] = mirror(forming)
    bear = run([mirror(b) for b in bars], "Bearish", **kwargs)
    expected = bull.to_dict()
    for field in PRICE_FIELDS:
        if expected[field] is not None:
            expected[field] = MIRROR - expected[field]
    assert bear.to_dict() == pytest.approx(expected)
    return bull


def flat(n, value=100):
    return [bar(i, value) for i in range(n)]


# Swing-horizon break boundary for BASE: ATR 58/14 at the peak, tolerance 0.5.
ATR = 58 / 14
BOUNDARY = 99 - 0.5 * ATR  # about 96.93


# ── Anchor, confirmation, unavailable ────────────────────────────────────────

def test_anchor_appears_only_once_the_peak_swing_is_confirmed():
    before = assess(series(BASE[:-1]))
    assert (before.structural_state, before.reason) == ("unavailable", "no_confirmed_thesis")
    at = assess(series(BASE))
    assert at.structural_state == "Intact"
    assert at.reason == "ok"
    assert (at.support, at.support_index) == (99.0, 19)
    assert (at.peak_price, at.anchor_index, at.peak_index) == (117.0, 23, 23)
    assert at.atr_pre == pytest.approx(ATR)
    assert at.boundary == pytest.approx(BOUNDARY)
    assert at.settings_version == "setup-trial-2"
    assert not at.setup_ended


@pytest.mark.parametrize("bars", [[], flat(40)])
def test_no_swings_is_unavailable_never_broken(bars):
    result = assess(bars)
    assert (result.structural_state, result.reason) == ("unavailable", "no_confirmed_thesis")
    assert not result.setup_ended
    assert result.support is None and result.boundary is None


def test_falling_structure_has_no_thesis():
    closes = [250 - c for c in BASE]
    assert assess(series(closes)).reason == "no_confirmed_thesis"


def test_peak_without_fourteen_true_ranges_is_insufficient():
    result = assess(series(BASE[10:], {"close": 80}, {"close": 80}))
    assert (result.structural_state, result.reason) == ("unavailable", "insufficient_bars")
    assert not result.setup_ended


def test_zero_atr_is_unavailable(monkeypatch):
    # Unreachable from valid bars (a strict swing high has a positive true range).
    monkeypatch.setattr(sa, "_atr", lambda bars, period: 0.0)
    result = assess(series(BASE, {"close": 80}))
    assert (result.structural_state, result.reason) == ("unavailable", "zero_atr")
    assert not result.setup_ended


@pytest.mark.parametrize(
    "field,value",
    [
        ("close", float("nan")),
        ("low", 0.0),
        ("open", -1.0),
        ("high", float("inf")),
        ("high", 99.0),
        ("low", 111.0),
        ("volume", -1.0),
        ("volume", float("nan")),
        ("volume", None),
    ],
)
def test_invalid_bar_data(field, value):
    bars = series(BASE)
    bars[-1][field] = value
    for direction in ("Bullish", "Bearish"):
        result = run(bars, direction)
        assert (result.structural_state, result.reason) == ("unavailable", "invalid_bar_data")
        assert not result.setup_ended


@pytest.mark.parametrize(
    "kwargs",
    [
        {"direction": "Sideways"},
        {"horizon_preset": "Weekly"},
        {"swing_left": 0},
        {"swing_right": 0},
    ],
)
def test_bad_arguments_raise(kwargs):
    with pytest.raises(ValueError):
        run(series(BASE), **kwargs)


@pytest.mark.parametrize(
    "preset,tolerance",
    [
        ("Intraday", 0.25),
        ("Swing", 0.50),
        ("Position", 0.50),
        ("Quarterly", 0.75),
        ("SemiAnnual", 0.75),
        ("Annual", 1.00),
    ],
)
def test_break_tolerance_per_horizon(preset, tolerance):
    result = assess(series(BASE), horizon_preset=preset)
    assert result.boundary == pytest.approx(99 - tolerance * ATR)


def test_volatile_correction_does_not_widen_the_reference_atr():
    wild = [{"close": 105, "high": 116, "low": 100}] * 5
    result = assess(series(BASE, *wild))
    assert result.atr_pre == pytest.approx(ATR)
    assert result.boundary == pytest.approx(BOUNDARY)


# ── Structural state ─────────────────────────────────────────────────────────

def test_test_of_support_is_under_pressure_including_equality():
    assert assess(series(BASE, {"close": 102, "low": 99.5})).structural_state == "Intact"
    assert assess(series(BASE, {"close": 102, "low": 99})).structural_state == "Under Pressure"


def test_wick_beyond_the_boundary_is_only_under_pressure():
    result = assess(series(BASE, {"close": 105, "low": 80}))
    assert result.structural_state == "Under Pressure"
    assert not result.setup_ended


def test_close_on_the_boundary_is_not_a_breach():
    for direction, prices in (("Bullish", series(BASE)), ("Bearish", [mirror(b) for b in series(BASE)])):
        boundary = run(prices, direction).boundary
        outward = -math.inf if direction == "Bullish" else math.inf
        on = run(prices + [bar(26, boundary)], direction)
        beyond = run(prices + [bar(26, math.nextafter(boundary, outward))], direction)
        assert on.structural_state == "Under Pressure"
        assert beyond.structural_state == "Breached"


def test_two_consecutive_closes_beyond_the_boundary_break():
    one = assess(series(BASE, {"close": 96}))
    assert (one.structural_state, one.setup_ended) == ("Breached", False)
    two = assess(series(BASE, {"close": 96}, {"close": 95}))
    assert (two.structural_state, two.setup_ended) == ("Broken", True)


def test_close_back_in_the_band_restarts_the_count():
    # High stays below support, so this is not a failed reclaim.
    band = {"close": 98, "high": 98.5}
    held = assess(series(BASE, {"close": 96}, band))
    assert held.structural_state == "Breached"
    again = assess(series(BASE, {"close": 96}, band, {"close": 96}))
    assert again.structural_state == "Breached"
    second = assess(series(BASE, {"close": 96}, band, {"close": 96}, {"close": 95}))
    assert second.structural_state == "Broken"


@pytest.mark.parametrize("close,high", [(98, 99), (99, 100), (98, 130)])
def test_failed_reclaim_breaks(close, high):
    result = assess(series(BASE, {"close": 96}, {"close": close, "high": high}))
    assert (result.structural_state, result.setup_ended) == ("Broken", True)


def test_close_exactly_at_support_does_not_close_the_breach():
    result = assess(series(BASE, {"close": 96}, {"close": 99, "high": 99}))
    assert result.structural_state == "Broken"  # high >= S and close <= S


RECLAIM = ({"close": 96}, {"close": 102, "volume": 2000})


def test_reclaim_with_evidence_and_thesis_closes_the_breach():
    result = assess(series(BASE, *RECLAIM))
    assert result.structural_state == "Intact"
    assert result.recovery_groups == ("price_structure", "momentum", "volume")
    assert result.recovery_qualified
    # The breach closed, so a later close beyond the boundary opens a new one.
    later = assess(series(BASE, *RECLAIM, {"close": 96}))
    assert later.structural_state == "Breached"


@pytest.fixture
def no_momentum(monkeypatch):
    """A reclaim is an up close, so RSI always rises on it once it has data (the
    earliest reclaim is bar 16, where it does). Removing RSI leaves price
    structure as the only recorded group."""
    monkeypatch.setattr(sa, "_rsi", lambda closes, period: [])


def test_reclaim_without_evidence_stays_breached(no_momentum):
    # Volume or relative strength is needed; only price_structure has data here.
    result = assess(series(SHORT, {"close": 96}, {"close": 102}))
    assert result.structural_state == "Breached"
    assert result.recovery_groups == ("price_structure",)
    assert not result.recovery_qualified


def test_peak_does_not_move_while_a_breach_is_open(no_momentum):
    result = assess(
        series(SHORT, {"close": 96}, {"close": 102}, {"close": 101, "high": 130})
    )
    assert result.structural_state == "Breached"
    assert result.recovery_groups == ("price_structure",)
    assert (result.peak_price, result.peak_index) == (117.0, 14)


def test_failed_reclaim_keeps_the_frozen_reference():
    result = assess(series(BASE, {"close": 96}, {"close": 98, "high": 130}))
    assert (result.peak_price, result.peak_index) == (117.0, 23)
    assert result.boundary == pytest.approx(BOUNDARY)


def test_peak_follows_a_higher_high_without_a_new_anchor():
    result = assess(series(BASE, {"close": 120}))
    assert (result.anchor_index, result.peak_index, result.peak_price) == (23, 26, 121.0)


@pytest.mark.parametrize("thesis", [False, None])
def test_unproven_thesis_reports_breached_after_a_price_reclaim(thesis):
    reclaimed = assess(series(BASE, *RECLAIM), primary_thesis_intact=thesis)
    assert (reclaimed.structural_state, reclaimed.setup_ended) == ("Breached", False)
    later = series(BASE, *RECLAIM, {"close": 106}, {"close": 110})
    assert assess(later, primary_thesis_intact=thesis).structural_state == "Breached"
    # A later retest of support inside the band: the replay's breach was closed,
    # so this is not a failed reclaim.
    retest = series(BASE, *RECLAIM, {"close": 98, "high": 100, "low": 97.5})
    assert assess(retest, primary_thesis_intact=thesis).structural_state == "Breached"
    assert assess(retest).structural_state == "Under Pressure"


def test_thesis_alone_never_breaches():
    result = assess(series(BASE), primary_thesis_intact=False)
    assert result.structural_state == "Intact"


def test_bounce_after_a_break_does_not_re_anchor():
    bounce = [{"close": c} for c in (96, 95, 90, 93, 97, 101, 104, 101, 98, 96, 99, 103, 100, 97)]
    result = assess(series(BASE, *bounce))
    assert (result.structural_state, result.setup_ended) == ("Broken", True)
    assert (result.anchor_index, result.support) == (23, 99.0)


def test_a_new_higher_high_over_a_higher_low_starts_a_new_setup():
    path = [96, 95, 90, 93, 97, 101, 104, 101, 98, 96, 99, 103, 110, 118, 124, 121, 118]
    result = assess(series(BASE, *[{"close": c} for c in path]))
    assert (result.structural_state, result.setup_ended) == ("Intact", False)
    assert result.support == 95.0
    assert result.peak_price == 125.0


# Breaks BASE's setup (support 99), then makes a higher high over a higher low
# that stays below that support.
BELOW_SUPPORT = [104, 98, 92, 86, 80, 83, 86, 89, 86, 83, 81.5, 84, 87, 86, 85, 84, 88, 92, 95, 93, 91]


def test_a_new_pair_below_the_broken_support_never_revives_the_setup():
    result = assess(series(BASE + BELOW_SUPPORT))
    assert (result.structural_state, result.setup_ended) == ("Broken", True)
    assert (result.anchor_index, result.support) == (23, 99.0)


def test_a_new_pair_above_the_broken_support_replaces_it():
    result = assess(series(BASE + BELOW_SUPPORT + [93, 97, 101, 104, 102, 100]))
    assert (result.structural_state, result.setup_ended) == ("Intact", False)
    assert (result.support, result.peak_price) == (90.0, 105.0)


def test_a_high_made_before_the_break_does_not_replace_it():
    # Higher low 102 and higher high 126, confirmed by the two closes that break.
    result = assess(series(BASE + [106, 103, 106, 110, 125, 80, 80]))
    assert (result.structural_state, result.setup_ended) == ("Broken", True)
    assert (result.anchor_index, result.support) == (23, 99.0)


def test_a_new_high_bar_does_not_widen_its_own_tolerance():
    # 96.7 is below the boundary before the bar (96.93), above it after (96.2).
    for high in (111, 118):
        result = assess(series(BASE, {"close": 96.7, "high": high, "low": 96.6}))
        assert result.structural_state == "Breached"
        assert result.boundary == pytest.approx(BOUNDARY)
    # Without a breach the bar joins the reported reference.
    joined = assess(series(BASE, {"close": 97, "high": 118, "low": 96.6}))
    assert joined.structural_state == "Under Pressure"
    assert (joined.peak_price, joined.peak_index) == (118.0, 26)


# ── Recovery evidence ────────────────────────────────────────────────────────

def test_swing_low_after_the_peak_is_price_structure_until_undercut():
    pullback = [{"close": c} for c in (106, 103, 105, 107, 106.5)]
    held = assess(series(BASE, *pullback))
    assert "price_structure" in held.recovery_groups
    undercut = assess(series(BASE, *pullback, {"close": 104, "low": 101}))
    assert "price_structure" not in undercut.recovery_groups


def test_rsi_plus_macd_alone_is_one_group_and_fails():
    closes = [100] * 20 + BASE + [106, 103, 100, 100, 100, 100, 101]
    rsi = _rsi(closes, 14)
    hist = _macd_histogram(closes, 12, 26, 9)
    assert rsi[-1] > rsi[-2] and hist[-1] > hist[-2]
    # Close equals the previous high (101): not above it.
    result = assess(series(closes))
    assert result.recovery_groups == ("momentum",)
    assert not result.recovery_qualified


@pytest.mark.parametrize("volume,counted", [(1001, True), (1000, False)])
def test_volume_needs_an_up_close_above_the_prior_average(volume, counted):
    result = assess(series(BASE, {"close": 111, "volume": volume}))
    assert ("volume" in result.recovery_groups) is counted
    down = assess(series(BASE, {"close": 109, "volume": 5000}))
    assert "volume" not in down.recovery_groups


def _bench(bars, last_close=100.0):
    bench = [bar(b["time"], 100) for b in bars]
    bench[-1] = bar(bars[-1]["time"], last_close)
    return bench


def test_relative_strength_is_matched_on_time_and_missing_is_not_counted():
    bars = series(BASE, *RECLAIM, {"close": 106}, {"close": 112}, {"close": 118})
    assert "relative_strength" not in assess(bars).recovery_groups
    # Extra and reordered benchmark bars do not matter: matching is by time.
    bench = [bar(999, 500)] + _bench(bars)[::-1]
    assert "relative_strength" in assess(bars, benchmark_bars=bench).recovery_groups
    missing = [b for b in _bench(bars) if b["time"] != bars[-6]["time"]]
    assert "relative_strength" not in assess(bars, benchmark_bars=missing).recovery_groups
    stronger = _bench(bars, last_close=200)
    for direction, prices in (("Bullish", bars), ("Bearish", [mirror(b) for b in bars])):
        benchmark = stronger if direction == "Bullish" else _bench(bars, last_close=10)
        result = run(prices, direction, benchmark_bars=benchmark)
        assert "relative_strength" not in result.recovery_groups


def test_relative_strength_can_be_the_second_group_of_a_reclaim(no_momentum):
    bars = series(SHORT, {"close": 96}, {"close": 102})
    stayed = run(bars, benchmark_bars=_bench(bars))  # symbol fell over 5 bars
    assert stayed.recovery_groups == ("price_structure",)
    assert stayed.structural_state == "Breached"
    closed = run(bars, benchmark_bars=_bench(bars, last_close=50))
    assert closed.recovery_groups == ("price_structure", "relative_strength")
    assert closed.structural_state == "Intact"


# ── Qualification: price structure plus volume or relative strength (#1166) ──

def test_momentum_alone_does_not_qualify_a_recovery():
    up = assess(series(BASE, {"close": 112}))
    assert up.recovery_groups == ("price_structure", "momentum")
    assert not up.recovery_qualified
    assert up.condition == "healthy_pullback"
    reclaim = assess(series(BASE, {"close": 96}, {"close": 102}))
    assert reclaim.recovery_groups == ("price_structure", "momentum")
    assert not reclaim.recovery_qualified
    assert reclaim.structural_state == "Breached"


def test_price_structure_plus_volume_qualifies():
    result = assess(series(BASE, {"close": 112, "volume": 2000}))
    assert result.recovery_groups == ("price_structure", "momentum", "volume")
    assert result.recovery_qualified
    assert result.condition == "recovery"


@pytest.mark.parametrize(
    "close,groups,qualified",
    [
        (112, ("price_structure", "momentum", "relative_strength"), True),
        # An up close under the previous high (111): no price structure.
        (110.5, ("momentum", "volume", "relative_strength"), False),
    ],
)
def test_relative_strength_needs_price_structure_to_qualify(close, groups, qualified):
    bars = series(BASE, {"close": close, "volume": 2000 if not qualified else 1000})
    mirrored = [mirror(b) for b in bars]
    for direction, prices, bench_close in (("Bullish", bars, 50), ("Bearish", mirrored, 200)):
        result = run(prices, direction, benchmark_bars=_bench(bars, last_close=bench_close))
        assert result.recovery_groups == groups
        assert result.recovery_qualified is qualified
        assert (result.condition == "recovery") is qualified


@pytest.mark.parametrize(
    "bars,correction",
    [
        (series(BASE), True),  # closes below the peak bar's low (115)
        (series(BASE, {"close": 120}), False),  # straight rise
        (flat(40), None),  # unavailable
    ],
)
def test_correction_is_reported(bars, correction):
    assert assess(bars).correction is correction


# ── Forming bar, override, result ────────────────────────────────────────────

def test_forming_bar_only_warns():
    boundary = assess(series(BASE)).boundary
    settled = assess(series(BASE)).to_dict()
    warned = assess(series(BASE), forming_bar=bar(26, 90)).to_dict()
    assert warned.pop("forming_warning") is True
    assert settled.pop("forming_warning") is False
    assert warned == settled
    assert not run(series(BASE), forming_bar=bar(26, boundary)).forming_warning
    assert not assess(series(BASE), forming_bar=bar(26, 105, low=80)).forming_warning


def test_structural_override_rejects_only_an_ended_setup():
    broken = assess(series(BASE, {"close": 96}, {"close": 95}))
    breached = assess(series(BASE, {"close": 96}))
    unavailable = assess(flat(40))
    assert sa.apply_structural_override("PASS", broken) == "REJECT"
    assert sa.apply_structural_override("CAUTION", broken) == "REJECT"
    assert sa.apply_structural_override("PASS", breached) == "PASS"
    assert sa.apply_structural_override("CAUTION", unavailable) == "CAUTION"


def test_result_is_frozen_and_json_safe():
    result = assess(series(BASE, *RECLAIM))
    with pytest.raises(AttributeError):
        result.structural_state = "Broken"
    payload = json.loads(json.dumps(result.to_dict(), allow_nan=False))
    assert payload["recovery_groups"] == ["price_structure", "momentum", "volume"]


# ── Correction and depth (ticket 2) ──────────────────────────────────────────
# Peak bar of BASE: index 23, close 116, high 117, low 115. ``assess`` runs every
# case mirrored as well.

def test_peak_on_the_last_bar_is_trend_continuation_with_no_depth():
    result = assess(series(BASE, {"close": 120}))
    assert result.depth_atr is None
    assert result.condition == "trend_continuation"
    assert result.risk == "Low"
    assert result.reversal_groups == ()
    assert result.unavailable_groups == ("relative_strength", "alignment")


def test_depth_is_measured_from_the_peak_high_to_the_lowest_low_after_it():
    result = assess(series(BASE, {"close": 111, "low": 105}, {"close": 112}))
    assert result.depth_atr == pytest.approx((117 - 105) / ATR)


@pytest.mark.parametrize(
    "close,condition", [(115, "trend_continuation"), (114.9, "healthy_pullback")]
)
def test_correction_needs_a_close_below_the_peak_bar_low(close, condition):
    # One bar fewer confirms the peak: swing_right 1.
    result = assess(series(BASE[:-2], {"close": close}), swing_right=1)
    assert result.peak_index == 23
    assert result.condition == condition


@pytest.mark.parametrize(
    "preset,warn",
    [
        ("Intraday", 2.0),
        ("Swing", 2.5),
        ("Position", 3.0),
        ("Quarterly", 3.5),
        ("SemiAnnual", 4.0),
        ("Annual", 5.0),
    ],
)
def test_depth_warns_only_strictly_above_the_horizon_value(monkeypatch, preset, warn):
    monkeypatch.setattr(sa, "_atr", lambda bars, period: 4.0)
    low = 117 - 4 * warn
    at = assess(series(BASE, {"close": 111, "low": low}), horizon_preset=preset)
    assert at.depth_atr == warn
    assert "depth" not in at.reversal_groups
    above = assess(series(BASE, {"close": 111, "low": low - 0.5}), horizon_preset=preset)
    assert "depth" in above.reversal_groups


def test_depth_warning_alone_never_invalidates():
    result = assess(series(BASE, {"close": 111, "low": 105}))
    assert result.reversal_groups == ("depth",)
    assert (result.structural_state, result.setup_ended) == ("Intact", False)
    assert (result.risk, result.condition) == ("Moderate", "healthy_pullback")
    assert sa.apply_structural_override("PASS", result) == "PASS"


# ── Reversal evidence groups ─────────────────────────────────────────────────

@pytest.mark.parametrize("low,counted", [(99.5, False), (99, True)])
def test_structure_group_counts_any_state_but_intact(low, counted):
    result = assess(series(BASE, {"close": 111, "low": low}))
    assert ("structure" in result.reversal_groups) is counted


@pytest.mark.parametrize(
    "last,counted",
    [
        ({"close": 109, "volume": 1001}, True),
        ({"close": 109, "volume": 1000}, False),
        ({"close": 111, "volume": 9000}, False),  # an up close is not selling volume
    ],
)
def test_volume_group_is_down_close_volume_above_the_average(last, counted):
    result = assess(series(BASE, last))
    assert ("volume" in result.reversal_groups) is counted
    assert "volume" not in result.unavailable_groups


def test_volume_average_ends_at_the_peak_bar():
    bars = series(BASE, {"close": 109, "volume": 1100})
    bars[23]["volume"] = 3000.0  # average 1100; down-close mean about 1033
    assert "volume" not in assess(bars).reversal_groups


def test_volume_without_twenty_bars_to_the_peak_is_unavailable():
    result = assess(series(SHORT, {"close": 110, "volume": 9000}, {"close": 108, "volume": 9000}))
    assert result.peak_index == 14
    assert "volume" in result.unavailable_groups
    assert "volume" not in result.reversal_groups


@pytest.mark.parametrize(
    "rsi,hist,counted",
    [
        ([50, 39.9], [], True),
        ([50, 40], [], False),
        ([50, 50], [-1, -2], True),
        ([50, 50], [-2, -1], False),  # below zero but rising
        ([50, 50], [2, 1], False),  # falling but above zero
    ],
)
def test_momentum_group_thresholds(monkeypatch, rsi, hist, counted):
    monkeypatch.setattr(sa, "_rsi", lambda closes, period: rsi)
    monkeypatch.setattr(sa, "_macd_histogram", lambda closes, fast, slow, signal: hist)
    result = assess(series(BASE))
    assert ("momentum" in result.reversal_groups) is counted
    assert "momentum" not in result.unavailable_groups


def test_momentum_without_data_is_unavailable(monkeypatch):
    monkeypatch.setattr(sa, "_rsi", lambda closes, period: [])
    monkeypatch.setattr(sa, "_macd_histogram", lambda closes, fast, slow, signal: [])
    assert "momentum" in assess(series(BASE)).unavailable_groups


def test_correlated_momentum_warnings_count_once(monkeypatch):
    monkeypatch.setattr(sa, "_rsi", lambda closes, period: [50, 30])
    monkeypatch.setattr(sa, "_macd_histogram", lambda closes, fast, slow, signal: [-1, -2])
    result = assess(series(BASE), alignment="Conflicting")
    assert result.reversal_groups == ("momentum", "alignment")
    assert result.risk == "Moderate"


def test_momentum_from_real_indicators():
    closes = [100] * 20 + BASE + [106, 102, 98, 95]
    assert _rsi(closes, 14)[-1] < 40
    assert "momentum" in assess(series(closes)).reversal_groups


def test_relative_strength_group_since_the_peak():
    bars = series(BASE)  # symbol fell from the peak bar's close
    result = assess(bars, benchmark_bars=_bench(bars))
    assert "relative_strength" in result.reversal_groups
    assert "relative_strength" not in result.unavailable_groups
    # The benchmark fell further than the symbol (bullish only; the mirror differs).
    weaker = _bench(bars, last_close=50)
    assert "relative_strength" not in run(bars, benchmark_bars=weaker).reversal_groups
    stronger = _bench(bars, last_close=150)
    assert "relative_strength" not in run(
        [mirror(b) for b in bars], "Bearish", benchmark_bars=stronger
    ).reversal_groups


def test_relative_strength_needs_the_benchmark_at_the_peak_time():
    bars = series(BASE)
    missing = [b for b in _bench(bars) if b["time"] != bars[23]["time"]]
    result = assess(bars, benchmark_bars=missing)
    assert "relative_strength" in result.unavailable_groups
    assert "relative_strength" not in result.reversal_groups


@pytest.mark.parametrize("alignment", ["Conflicting", "Countertrend", "Opposite"])
def test_adverse_alignment_counts(alignment):
    result = assess(series(BASE), alignment=alignment)
    assert result.reversal_groups == ("alignment",)
    assert "alignment" not in result.unavailable_groups


@pytest.mark.parametrize("alignment,unavailable", [("Aligned", False), ("Unavailable", True), (None, True)])
def test_other_alignment_is_not_adverse(alignment, unavailable):
    result = assess(series(BASE), alignment=alignment)
    assert "alignment" not in result.reversal_groups
    assert ("alignment" in result.unavailable_groups) is unavailable


# Lower swing high at 28 (high 113); lowest low between the peak and it is 106.
LOWER_HIGH = [107, 109, 112, 110, 108]


@pytest.mark.parametrize("close,counted", [(105.9, True), (106, False)])
def test_recovery_behavior_is_a_failed_bounce(close, counted):
    result = assess(series(BASE + LOWER_HIGH + [close]))
    assert ("recovery_behavior" in result.reversal_groups) is counted


def test_recovery_behavior_waits_for_the_lower_high_to_be_confirmed():
    early = assess(series(BASE + LOWER_HIGH[:-2] + [105]))
    assert "recovery_behavior" not in early.reversal_groups


# ── Risk band and condition ──────────────────────────────────────────────────

@pytest.mark.parametrize(
    "low,alignment,groups,risk,condition",
    [
        (110, None, (), "Low", "healthy_pullback"),
        (99, None, ("structure", "depth"), "Moderate", "healthy_pullback"),
        (99, "Opposite", ("structure", "depth", "alignment"), "Elevated", "potential_reversal"),
    ],
)
def test_risk_band_by_group_count(low, alignment, groups, risk, condition):
    result = assess(series(BASE, {"close": 111, "low": low}), alignment=alignment)
    assert result.reversal_groups == groups
    assert (result.risk, result.condition) == (risk, condition)


def test_breached_is_elevated_even_with_one_group():
    path = series(BASE, *RECLAIM, {"close": 106}, {"close": 110}, {"close": 120})
    held = assess(path, primary_thesis_intact=None)  # thesis hold reports Breached
    assert held.reversal_groups == ("structure",)
    assert (held.risk, held.condition) == ("Elevated", "potential_reversal")
    proven = assess(path)
    assert (proven.risk, proven.condition) == ("Low", "trend_continuation")


def test_broken_is_severe_and_rejects_a_high_score_pass():
    result = assess(series(BASE, {"close": 96}, {"close": 95}))
    assert result.risk == "Severe"
    assert result.condition == "confirmed_reversal"
    assert sa.apply_structural_override("PASS", result) == "REJECT"


def test_qualified_recovery_in_a_correction():
    bars = series(BASE, {"close": 112, "volume": 2000})
    assert assess(bars).condition == "recovery"
    assert assess(bars, primary_thesis_intact=None).condition == "recovery"
    assert assess(bars, primary_thesis_intact=False).condition == "potential_reversal"


@pytest.mark.parametrize(
    "thesis,condition",
    [(True, "healthy_pullback"), (None, "healthy_pullback"), (False, "potential_reversal")],
)
def test_healthy_pullback_needs_no_primary_thesis(thesis, condition):
    assert assess(series(BASE), primary_thesis_intact=thesis).condition == condition


def test_false_thesis_does_not_turn_continuation_into_a_reversal():
    result = assess(series(BASE, {"close": 120}), primary_thesis_intact=False)
    assert result.condition == "trend_continuation"


def test_unavailable_structure_has_no_risk_or_condition():
    result = assess(flat(40), alignment="Opposite")
    assert result.risk is None
    assert result.condition is None
    assert result.depth_atr is None


def test_reading_is_json_safe():
    payload = assess(series(BASE), alignment="Opposite").to_dict()
    payload = json.loads(json.dumps(payload, allow_nan=False))
    assert payload["reversal_groups"] == ["alignment"]
    assert payload["unavailable_groups"] == ["relative_strength"]


# ── Anchor succession after a breach ─────────────────────────────────────────

# (close, high, low): a higher low and a higher high, every high below support 99.
LOWER_PATTERN = [
    (97.2, 97.4, 96.4), (97.5, 97.8, 96.8), (97.8, 98.2, 97), (97.4, 97.7, 96.7),
    (97.1, 97.5, 96.2), (97.6, 97.9, 96.8), (98, 98.3, 97.2), (98.2, 98.7, 97.6),
    (98, 98.4, 97.5), (97.7, 98.1, 97.2),
]
DROP = [(104, 105, 103), (96, 103, 95.5)]


def ohlc(rows, shift=0.0):
    return [
        {"close": close + shift, "high": high + shift, "low": low + shift}
        for close, high, low in rows
    ]


def test_open_breach_is_not_replaced_by_a_lower_pattern():
    result = assess(series(BASE, *ohlc(DROP + LOWER_PATTERN)))
    assert (result.structural_state, result.support) == ("Breached", 99.0)


@pytest.mark.parametrize("thesis,state", [(False, "Breached"), (True, "Under Pressure")])
def test_reclaimed_breach_is_not_cleared_by_a_lower_pattern(thesis, state):
    bars = series(BASE, *RECLAIM, *ohlc(LOWER_PATTERN))
    result = assess(bars, primary_thesis_intact=thesis)
    assert (result.structural_state, result.support) == (state, 99.0)


def test_pattern_above_the_reclaimed_support_replaces_the_anchor():
    bars = series(BASE, *RECLAIM, *ohlc(LOWER_PATTERN, shift=4))
    result = assess(bars, primary_thesis_intact=False)
    assert result.structural_state == "Intact"
    assert result.support == pytest.approx(100.2)


def test_breach_after_a_new_anchor_does_not_hand_it_back_to_the_old_one():
    # The new pair is confirmed before the old support is ever breached.
    dip = ohlc([(104, 105, 103), (101, 103, 99.5)])
    result = assess(series(BASE, *dip, *ohlc(LOWER_PATTERN, shift=4), {"close": 96}))
    assert result.support == pytest.approx(100.2)


def test_second_close_on_the_boundary_is_not_broken():
    for direction, prices in (("Bullish", series(BASE)), ("Bearish", [mirror(b) for b in series(BASE)])):
        boundary = run(prices, direction).boundary
        outward = -1 if direction == "Bullish" else 1
        first = bar(26, boundary + outward)
        on = run(prices + [first, bar(27, boundary)], direction)
        beyond = run(prices + [first, bar(27, math.nextafter(boundary, outward * math.inf))], direction)
        assert on.structural_state == "Breached"
        assert beyond.structural_state == "Broken"


@pytest.mark.parametrize(
    "entry", [None, "bar", {"time": [1], "close": 1.0}, {"time": (0, []), "close": 1.0}]
)
def test_malformed_benchmark_entry_leaves_relative_strength_unavailable(entry):
    bars = series(BASE, {"close": 112})
    result = assess(bars, benchmark_bars=series(BASE, {"close": 112}) + [entry])
    assert "relative_strength" in result.unavailable_groups
    assert "relative_strength" not in result.recovery_groups


# A higher support replaces an anchor whose breach opened after the new high.

CRASH = [108, 113, 118, 122, 104, 95, 101]  # higher low 107, high 123, then a crash


@pytest.mark.parametrize("thesis", [True, False, None])
@pytest.mark.parametrize("later", [[], [102], [102, 103], [102, 103, 104]])
def test_a_crash_through_a_higher_support_is_broken(thesis, later):
    result = assess(series(BASE + CRASH + later), primary_thesis_intact=thesis)
    assert (result.structural_state, result.setup_ended) == ("Broken", True)
    assert (result.support, result.anchor_index) == (107.0, 29)
    assert (result.risk, result.condition) == ("Severe", "confirmed_reversal")


@pytest.mark.parametrize("thesis", [True, False])
def test_a_crash_through_a_higher_support_is_broken_with_wider_swings(thesis):
    closes = [100] * 10 + [
        98, 96, 94, 91, 95, 98, 101, 105, 109, 105, 102, 100, 99, 103, 107, 112, 117,
        114, 111, 107, 112, 116, 120, 124, 110, 104, 95, 101,
    ]
    result = assess(series(closes), swing_left=3, swing_right=3, primary_thesis_intact=thesis)
    assert (result.structural_state, result.setup_ended) == ("Broken", True)
    assert result.support == 106.0


def supports_by_bar(bars, first, **kwargs):
    """Support assessed on every prefix, from the one ending at bar ``first``."""
    return [assess(bars[: t + 1], **kwargs).support for t in range(first, len(bars))]


def test_the_higher_support_takes_over_only_once_its_high_is_confirmed():
    # The high at bar 29 is confirmed by bar 31, the bar that opens the breach of 99.
    bars = series(BASE + CRASH + [102, 103, 104])
    assert supports_by_bar(bars, 25) == [99.0] * 6 + [107.0] * 5
    states = [assess(bars[: t + 1]).structural_state for t in range(30, 36)]
    assert states == ["Intact"] + ["Broken"] * 5


def test_an_unbreached_anchor_is_replaced_even_by_a_lower_support():
    dips = [(102, 103, 97.5), (105, 106, 104), (108, 109, 107), (105, 106, 104),
            (102, 103, 98.5), (106, 107, 105), (111, 112, 110), (108, 109, 107), (106, 107, 105)]
    result = assess(series(BASE, *ohlc(dips)), primary_thesis_intact=False)
    assert (result.structural_state, result.support) == ("Intact", 98.5)


def test_open_breach_is_not_replaced_by_an_equal_support():
    # A higher high over the same swing low 99, then the breach before it is confirmed.
    bars = series(BASE, *ohlc([(114, 118, 113), (100, 101, 99), (95, 96, 94)]))
    result = assess(bars)
    assert (result.structural_state, result.support, result.anchor_index) == ("Breached", 99.0, 23)


def test_open_breach_is_not_replaced_by_a_high_made_on_the_breach_bar():
    # Higher low 107, then one bar both makes the high 125 and closes at 96.
    band = (98, 98.5, 97.5)
    bars = series(BASE + [108, 112, 113], *ohlc([(96, 125, 95), band, band]))
    result = assess(bars)
    assert (result.structural_state, result.support, result.anchor_index) == ("Breached", 99.0, 23)


# Higher low 100 and higher high 117 (bar 31) after volatile bars: the wider ATR puts
# this pair's boundary below the current one. The breach opens at bar 33, which also
# confirms the high.
WIDE_PAIR = [
    (102, 105, 100), (98, 99, 97), (110, 112, 107), (106, 107, 105), (101, 102, 100),
    (115, 116, 114), (109, 110, 108), (96, 97, 95),
]


@pytest.mark.parametrize("thesis,after", [(True, "Intact"), (False, "Breached")])
def test_a_wider_boundary_waits_until_the_breach_closes(thesis, after):
    band = (98, 98.5, 97.5)
    bars = series(BASE, *ohlc(WIDE_PAIR + [band]), {"close": 102, "volume": 2000})
    supports = supports_by_bar(bars, 33, primary_thesis_intact=thesis)
    assert supports == [99.0, 99.0, 100.0]
    waiting = assess(bars[:-1], primary_thesis_intact=thesis)
    assert (waiting.structural_state, waiting.boundary) == ("Breached", pytest.approx(BOUNDARY))
    assert assess(bars, primary_thesis_intact=thesis).structural_state == after


def test_the_latest_eligible_pair_wins(no_momentum):
    # Without a second evidence group the breach of 99 stays open while two pairs
    # (supports 102 and 106) form above it; volume on the last bar closes it.
    path = [96, 103, 107, 105, 103, 108, 112, 110, 107, 113, 118, 115, 112]
    bars = series(SHORT, *[{"close": c} for c in path], {"close": 114, "volume": 5000})
    waiting = assess(bars[:-1])
    assert (waiting.structural_state, waiting.support) == ("Breached", 99.0)
    closed = assess(bars)
    assert (closed.structural_state, closed.support) == ("Intact", 106.0)


@pytest.mark.parametrize("shift,support", [(0.3, 99.0), (0.4, 96.6)])
def test_reclaimed_support_needs_a_high_strictly_above_it(shift, support):
    # The pattern's high is 98.7 before the shift.
    bars = series(BASE, *RECLAIM, *ohlc(LOWER_PATTERN, shift=shift))
    result = assess(bars, primary_thesis_intact=False)
    assert result.support == pytest.approx(support)
    assert (result.structural_state == "Breached") is (support == 99.0)


@pytest.mark.parametrize("high,state", [(99, "Broken"), (99.5, "Intact")])
def test_broken_support_needs_a_high_strictly_above_it(high, state):
    end = [{"close": 93}, {"close": 97}, {"close": 98, "high": high}, {"close": 96}, {"close": 95}]
    result = assess(series(BASE + BELOW_SUPPORT, *end))
    assert result.structural_state == state
    assert result.support == (99.0 if state == "Broken" else 90.0)


def test_an_unbreached_anchor_is_replaced_by_a_pattern_below_its_support():
    # Every close stays inside the band under 99, so 99 was never breached.
    dip = [(104, 105, 103), (97.2, 103, 95.5)]
    result = assess(series(BASE, *ohlc(dip + LOWER_PATTERN)))
    assert result.support == pytest.approx(96.2)


def test_an_older_waiting_pair_wins_when_the_newest_is_not_eligible():
    # Support 100 waits (wider boundary); a newer pattern stays below 99. Once the
    # breach closes, only the older pair has a high above 99.
    bars = series(BASE, *ohlc(WIDE_PAIR + LOWER_PATTERN), {"close": 102, "volume": 2000})
    assert supports_by_bar(bars, len(bars) - 2) == [99.0, 100.0]
