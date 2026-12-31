"""Unit, validation, math, look-ahead, and comparison tests for
``app.scoring.trend_methods`` and ``backend/config/trend_methods.yaml`` (#1142).
"""
from __future__ import annotations

import copy
import json
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.scoring.stock_scorer import _ema, _roc, _slope, _sma, _wilder_smooth
from app.scoring.trend_assessment import TIMEFRAME_SPECS
from app.scoring.trend_methods import (
    MULTI_FACTOR_REASONS,
    MULTI_FACTOR_TREND_WINDOW_BARS,
    CrossInstrumentComparison,
    MethodComparisonRow,
    MultiFactorTrendResult,
    SwingPoint,
    TrendFactorResult,
    _aligned_roc_pair,
    _bar_key,
    compare_trend_methods,
    directional_adx_di,
    evaluate_multi_factor_trend,
    load_trend_methods_config,
    validate_trend_methods_config,
)

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "trend_methods_p023.json"
SCORING_RULES_PATH = Path(__file__).parent.parent / "config" / "scoring_rules.yaml"


def _load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _trial_enabled_cfg(overrides: dict | None = None) -> dict:
    cfg = copy.deepcopy(load_trend_methods_config())
    cfg["approval_status"] = "approved"
    cfg["approved_versions"] = [cfg["threshold_version"]]
    cfg["enabled"] = True
    if overrides:
        cfg.update(overrides)
    return cfg


def _make_daily_bars(closes: list[float], start: date = date(2025, 1, 2)) -> list[dict]:
    from app.services.history_gap_detector import get_nyse_trading_days

    days = get_nyse_trading_days(start, start + timedelta(days=len(closes) * 2 + 20))[: len(closes)]
    out: list[dict] = []
    for d, c in zip(days, closes):
        out.append(
            {
                "time": d.isoformat(),
                "open": c,
                "high": c + 1.0,
                "low": max(0.01, c - 1.0),
                "close": c,
                "volume": 100000,
            }
        )
    return out


# ── Config loading & strict validation ───────────────────────────────────────

class TestTrendMethodsConfig:
    def test_shipped_config_is_disabled_trial_and_valid(self):
        cfg = load_trend_methods_config()
        assert cfg["schema_version"] == 1
        assert cfg["threshold_version"] == "2026-12-25.trial-1"
        assert cfg["approval_status"] == "trial"
        assert cfg["enabled"] is False
        assert cfg["approved_versions"] == []
        assert set(cfg["horizons"].keys()) == set(TIMEFRAME_SPECS.keys())
        assert math.isclose(sum(cfg["weights"].values()), 1.0, abs_tol=1e-9)
        assert cfg["weights"] == {
            "ma_alignment": 0.20,
            "slopes": 0.15,
            "market_structure": 0.25,
            "directional_strength": 0.15,
            "relative_strength": 0.15,
            "higher_timeframe": 0.10,
        }
        assert MULTI_FACTOR_TREND_WINDOW_BARS == 252
        # Returned dict must be a defensive copy so mutating it never poisons cache.
        cfg["weights"]["ma_alignment"] = 0.99
        assert load_trend_methods_config()["weights"]["ma_alignment"] == 0.20

    def test_activation_gate_blocks_enabled_without_approval(self):
        cfg = copy.deepcopy(load_trend_methods_config())
        cfg["enabled"] = True
        cfg["approval_status"] = "trial"
        cfg["approved_versions"] = [cfg["threshold_version"]]
        with pytest.raises(ValueError, match="approved"):
            validate_trend_methods_config(cfg)

    def test_activation_gate_blocks_enabled_without_version_in_approved_list(self):
        cfg = copy.deepcopy(load_trend_methods_config())
        cfg["enabled"] = True
        cfg["approval_status"] = "approved"
        cfg["approved_versions"] = ["2026-01-01.other"]
        with pytest.raises(ValueError, match="approved_versions"):
            validate_trend_methods_config(cfg)

    def test_activation_gate_allows_approved_listed_version(self):
        cfg = _trial_enabled_cfg()
        validated = validate_trend_methods_config(cfg)
        assert validated["enabled"] is True

    @pytest.mark.parametrize(
        "mutator",
        [
            lambda c: c.update({"extra_key": 1}),
            lambda c: c.pop("weights"),
            lambda c: c.update({"schema_version": True}),
            lambda c: c.update({"schema_version": 2}),
            lambda c: c.update({"threshold_version": ""}),
            lambda c: c.update({"approval_status": "beta"}),
            lambda c: c.update({"enabled": 0}),
            lambda c: c.update({"approved_versions": [123]}),
            lambda c: c["weights"].update({"ma_alignment": float("nan")}),
            lambda c: c["weights"].update({"ma_alignment": float("inf")}),
            lambda c: c["weights"].update({"ma_alignment": True}),
            lambda c: c["weights"].update({"ma_alignment": 0.50}),
            lambda c: c["status_thresholds"].update({"caution": 70}),
            lambda c: c.update({"minimum_trend_qualification": 101}),
            lambda c: c.update({"minimum_trend_qualification": True}),
            lambda c: c["horizons"].pop("Annual"),
            lambda c: c["horizons"]["Swing"].update({"dominant_timeframe": "weekly"}),
            lambda c: c["horizons"]["Swing"].update({"primary_timeframes": ["weekly"]}),
            lambda c: c["horizons"]["Swing"].update({"pullback_timeframe": "daily"}),
            lambda c: c["horizons"]["Swing"].update({"trigger_timeframe": "5min"}),
            lambda c: c["horizons"]["Swing"].update({"ma_type": "WMA"}),
            lambda c: c["horizons"]["Swing"].update({"fast_ma": 25}),
            lambda c: c["horizons"]["Swing"].update({"fast_ma": True}),
            lambda c: c["horizons"]["Swing"].update({"slope_lookback": 1}),
            lambda c: c["horizons"]["Swing"].update({"slope_flat_pct": -0.1}),
            lambda c: c["horizons"]["Swing"].update({"swing_left": 0}),
            lambda c: c["horizons"]["Swing"].update({"swing_right": False}),
            lambda c: c["horizons"]["Swing"].update({"adx_period": 1}),
            lambda c: c["horizons"]["Swing"].update({"adx_caution": 30}),
            lambda c: c["horizons"]["Swing"].update({"adx_di_min_spread": -1.0}),
            lambda c: c["horizons"]["Swing"].update({"rs_period": 0}),
            lambda c: c["horizons"]["Swing"].update({"rs_caution_pct": 5.0}),
            lambda c: c["horizons"]["Swing"].update({"rs_market_benchmark": ""}),
            lambda c: c["horizons"]["Swing"].update({"htf_ma_period": 1}),
            lambda c: c["horizons"]["Swing"].update({"htf_slope_lookback": 1}),
        ],
    )
    def test_validate_rejects_malformed_configs(self, mutator):
        cfg = copy.deepcopy(load_trend_methods_config())
        mutator(cfg)
        with pytest.raises(ValueError):
            validate_trend_methods_config(cfg)

    def test_scoring_rules_has_no_multi_factor_section(self):
        text = SCORING_RULES_PATH.read_text(encoding="utf-8")
        assert "multi_factor" not in text

    def test_multi_factor_reasons_covers_plan_codes(self):
        expected = {
            "ok",
            "insufficient_bars",
            "invalid_bar_data",
            "insufficient_confirmed_swings",
            "insufficient_bars_for_adx",
            "zero_atr_latest_bar",
            "di_tie",
            "di_spread_below_min",
            "di_opposes_direction",
            "weak_adx",
            "no_rs_references",
            "partial_rs_references",
            "benchmark_endpoint_mismatch",
            "missing_as_of_timestamp",
            "undated_benchmark_with_as_of",
            "duplicate_bar_key",
            "market_benchmark_unavailable",
            "formula_not_enabled",
            "invalid_trend_methods_config",
            "unsupported_horizon_preset",
            "unknown_trend_method",
            "incomplete_factors",
            "missing_primary_evidence",
            "conflicting_primary_frames",
            "indeterminate_alignment",
        }
        assert expected.issubset(MULTI_FACTOR_REASONS)


# ── All 6 presets & core fixture scenarios ───────────────────────────────────

class TestMultiFactorScenarios:
    def test_strong_bullish_and_bearish_fixtures(self):
        fx = _load_fixture()
        bull = fx["strong_bullish"]
        res_b = evaluate_multi_factor_trend(
            bull["bars"],
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe="daily",
            market_benchmark_bars=bull["market_bars"],
            sector_benchmark_bars=bull["sector_bars"],
        )
        assert isinstance(res_b, MultiFactorTrendResult)
        assert res_b.measured is True
        assert res_b.data_state == "Complete"
        assert res_b.status == "PASS"
        assert res_b.score is not None and res_b.score >= 70
        assert res_b.contributions_reconcile is True
        assert res_b.directional_qualification == "qualified"
        assert res_b.alignment == "Fully aligned"
        assert res_b.structural_state == "rising"
        assert res_b.primary_direction == "bullish"
        assert res_b.secondary_direction == "unavailable"
        assert res_b.short_term_momentum == "bullish"
        # JSON round-trip of detail dict
        detail = res_b.to_detail_dict()
        encoded = json.dumps(detail)
        assert json.loads(encoded)["method"] == "multi_factor"
        for f in res_b.factors:
            assert f.reason in MULTI_FACTOR_REASONS
        for r in res_b.reasons:
            assert r in MULTI_FACTOR_REASONS

        bear = fx["strong_bearish"]
        res_s = evaluate_multi_factor_trend(
            bear["bars"],
            direction="Bearish",
            horizon_preset="Swing",
            bars_timeframe="daily",
            market_benchmark_bars=bear["market_bars"],
            sector_benchmark_bars=bear["sector_bars"],
        )
        assert res_s.measured is True
        assert res_s.data_state == "Complete"
        assert res_s.status == "PASS"
        assert res_s.score is not None and res_s.score >= 70
        assert res_s.structural_state == "falling"
        assert res_s.primary_direction == "bearish"
        assert res_s.directional_qualification == "qualified"

    def test_all_six_presets_are_accepted_and_distinct(self):
        fx = _load_fixture()
        bull = fx["strong_bullish"]
        base_ts = 1746451800
        intraday_1h = [
            {
                "time": base_ts + i * 3600,
                "open": 100.0 + i * 0.2,
                "high": 101.0 + i * 0.2,
                "low": 99.5 + i * 0.2,
                "close": 100.5 + i * 0.2,
                "volume": 10000,
            }
            for i in range(120)
        ]
        for preset in TIMEFRAME_SPECS:
            bars = intraday_1h if preset == "Intraday" else bull["bars"]
            tf = "1h" if preset == "Intraday" else "daily"
            res = evaluate_multi_factor_trend(
                bars,
                direction="Bullish",
                horizon_preset=preset,
                bars_timeframe=tf,
                primary_series_bars={
                    "weekly": fx["dual_primary_conflicts"]["weekly_up"],
                    "monthly": fx["dual_primary_conflicts"]["monthly_up"],
                }
                if preset in ("Position", "Quarterly", "SemiAnnual", "Annual")
                else None,
            )
            assert res.horizon_preset == preset
            assert len(res.factors) == 6
            assert res.contributions_reconcile is True

    def test_unknown_horizon_preset_raises(self):
        fx = _load_fixture()
        with pytest.raises(ValueError, match="Unknown horizon preset"):
            evaluate_multi_factor_trend(
                fx["strong_bullish"]["bars"],
                direction="Bullish",
                horizon_preset="Custom",
                bars_timeframe="daily",
            )

    def test_high_adx_with_opposing_di_gets_zero_credit(self):
        fx = _load_fixture()
        bars = fx["high_adx_opposing_di"]["bars"]
        adx_di = directional_adx_di(bars, 14)
        assert adx_di is not None
        adx, plus_di, minus_di = adx_di
        assert adx > 30.0
        assert minus_di > plus_di

        res = evaluate_multi_factor_trend(
            bars,
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe="daily",
        )
        ds = next(f for f in res.factors if f.name == "directional_strength")
        assert ds.raw_score == 0.0
        assert ds.reason == "di_opposes_direction"
        assert res.directional_qualification == "unqualified"

    def test_di_tie_and_spread_below_min(self):
        cfg = copy.deepcopy(load_trend_methods_config())
        cfg["horizons"]["Swing"]["adx_di_min_spread"] = 50.0
        fx = _load_fixture()
        # High spread in opposing direction -> still opposes
        res_opp = evaluate_multi_factor_trend(
            fx["high_adx_opposing_di"]["bars"],
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe="daily",
            config=cfg,
        )
        ds_opp = next(f for f in res_opp.factors if f.name == "directional_strength")
        assert ds_opp.raw_score == 0.0
        assert ds_opp.reason == "di_opposes_direction"

        # Bearish has spread > 0, but below min_spread=50 (if spread < 50)
        bars_mild = _make_daily_bars([100.0 + i * 0.5 + (0.4 if i % 2 == 0 else -0.2) for i in range(60)])
        adx_di = directional_adx_di(bars_mild, 14)
        assert adx_di is not None
        _, p_di, m_di = adx_di
        assert 0.0 < (p_di - m_di) < 50.0
        res_below = evaluate_multi_factor_trend(
            bars_mild,
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe="daily",
            config=cfg,
        )
        ds_below = next(f for f in res_below.factors if f.name == "directional_strength")
        assert ds_below.raw_score == 0.0
        assert ds_below.reason == "di_spread_below_min"

    def test_trailing_flat_bar_returns_none_and_unavailable(self):
        fx = _load_fixture()
        flat_bars = fx["trailing_flat_bar"]["bars"]
        assert directional_adx_di(flat_bars, 14) is None

        res = evaluate_multi_factor_trend(
            flat_bars,
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe="daily",
        )
        ds = next(f for f in res.factors if f.name == "directional_strength")
        assert ds.raw_score is None
        assert ds.contribution is None
        assert ds.state == "Unavailable"
        assert ds.reason == "zero_atr_latest_bar"
        # No silent renormalization when a factor is unavailable!
        assert res.measured is False
        assert res.score is None
        assert res.unrounded_score is None
        assert res.status == "CAUTION"
        assert res.directional_qualification == "unavailable"

    def test_flat_bar_does_not_leak_stale_prior_di(self, monkeypatch):
        fx = _load_fixture()
        bars = fx["strong_bullish"]["bars"][:45]
        # Force atr_s[-1] == 0.0 while earlier elements remain positive
        import app.scoring.stock_scorer as stock_scorer_mod

        orig_ws = stock_scorer_mod._wilder_smooth

        def fake_ws(data, period):
            out = orig_ws(data, period)
            if out and len(data) == len(bars) - 1 and max(data) > 0:
                # Only zero out the ATR series (tr_list has strictly larger mean than dm)
                if sum(data) / len(data) > 1.0:
                    out = list(out)
                    out[-1] = 0.0
            return out

        monkeypatch.setattr(stock_scorer_mod, "_wilder_smooth", fake_ws)
        assert directional_adx_di(bars, 14) is None

    def test_reversal_warning_and_structural_state(self):
        fx = _load_fixture()
        res = evaluate_multi_factor_trend(
            fx["reversal_warning"]["bars"],
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe="daily",
        )
        ms = next(f for f in res.factors if f.name == "market_structure")
        assert ms.raw_score == 30.0
        assert res.structural_state == "reversal_risk"
        assert ms.detail["reversal_warning"] is True

    def test_dual_primary_conflicts_q43_table(self):
        fx = _load_fixture()["dual_primary_conflicts"]
        # SemiAnnual: weekly leads, monthly supports -> Conflicting (capped below PASS)
        res_semi = evaluate_multi_factor_trend(
            fx["daily_bars"],
            direction="Bullish",
            horizon_preset="SemiAnnual",
            bars_timeframe="daily",
            primary_series_bars={"weekly": fx["weekly_up"], "monthly": fx["monthly_down"]},
        )
        htf_semi = next(f for f in res_semi.factors if f.name == "higher_timeframe")
        assert res_semi.alignment == "Conflicting"
        assert res_semi.alignment_ceiling == "No PASS for conflicting primary frames"
        assert htf_semi.raw_score == 35.0
        assert htf_semi.reason == "conflicting_primary_frames"
        assert res_semi.status != "PASS"
        assert res_semi.directional_qualification == "unqualified"

        # Annual: monthly leads, weekly supports -> Countertrend (capped below PASS)
        res_ann = evaluate_multi_factor_trend(
            fx["daily_bars"],
            direction="Bullish",
            horizon_preset="Annual",
            bars_timeframe="daily",
            primary_series_bars={"weekly": fx["weekly_up"], "monthly": fx["monthly_down"]},
        )
        htf_ann = next(f for f in res_ann.factors if f.name == "higher_timeframe")
        assert res_ann.alignment == "Countertrend"
        assert htf_ann.raw_score == 15.0
        assert res_ann.status != "PASS"
        assert res_ann.primary_direction == "bearish"
        assert res_ann.secondary_direction == "bullish"


# ── Hand-checked math & reconciliation ───────────────────────────────────────

class TestHandCheckedMath:
    def test_exact_ma_alignment_and_slopes_and_reconciliation(self):
        closes = [100.0 + i * 1.0 for i in range(60)]
        bars = _make_daily_bars(closes)
        res = evaluate_multi_factor_trend(
            bars,
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe="daily",
        )
        ma = next(f for f in res.factors if f.name == "ma_alignment")
        assert ma.raw_score == pytest.approx(100.0)
        assert ma.contribution == pytest.approx(20.0)

        sl = next(f for f in res.factors if f.name == "slopes")
        fast = _ema(closes, 10)
        slow = _ema(closes, 50)
        assert _slope(fast, 10) / fast[-1] * 100.0 > 0.05
        assert _slope(slow, 10) / slow[-1] * 100.0 > 0.05
        assert sl.raw_score == pytest.approx(100.0)
        assert sl.contribution == pytest.approx(15.0)

        # Partial alignment: reverse closes so close < fast < mid < slow on Bullish
        rev_bars = _make_daily_bars(list(reversed(closes)))
        res_rev = evaluate_multi_factor_trend(
            rev_bars,
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe="daily",
        )
        ma_rev = next(f for f in res_rev.factors if f.name == "ma_alignment")
        assert ma_rev.raw_score == pytest.approx(0.0)
        sl_rev = next(f for f in res_rev.factors if f.name == "slopes")
        assert sl_rev.raw_score == pytest.approx(0.0)

        # Contribution reconciliation check on complete result
        fx = _load_fixture()["strong_bullish"]
        comp = evaluate_multi_factor_trend(
            fx["bars"],
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe="daily",
            market_benchmark_bars=fx["market_bars"],
            sector_benchmark_bars=fx["sector_bars"],
        )
        assert comp.unrounded_score is not None
        assert comp.contributions_reconcile is True
        expected_sum = sum(f.raw_score * f.weight for f in comp.factors if f.raw_score is not None)
        assert math.isclose(comp.unrounded_score, expected_sum, abs_tol=1e-9)
        assert comp.score == max(0, min(100, round(expected_sum)))


# ── Relative strength & endpoint alignment (F6) ──────────────────────────────

class TestRelativeStrengthAlignment:
    def test_missing_endpoints_return_none_distinct_from_weakness(self):
        fx = _load_fixture()["missing_refs_and_mismatch"]
        assert _aligned_roc_pair(fx["bars"], fx["market_bars_no_start"], 20, timeframe="daily") is None
        assert _aligned_roc_pair(fx["bars"], fx["sector_bars_short"], 20, timeframe="daily") is None

        res = evaluate_multi_factor_trend(
            fx["bars"],
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe="daily",
            market_benchmark_bars=fx["market_bars_no_start"],
            sector_benchmark_bars=fx["sector_bars_short"],
        )
        rs = next(f for f in res.factors if f.name == "relative_strength")
        assert rs.detail["market_available"] is False
        assert rs.detail["market_score"] is None
        assert rs.detail["market_reason"] == "benchmark_endpoint_mismatch"
        assert rs.detail["sector_available"] is False
        assert rs.detail["sector_score"] is None
        assert rs.detail["sector_reason"] == "benchmark_endpoint_mismatch"
        assert rs.detail["self_available"] is True
        assert rs.state == "Partial"
        assert rs.reason == "partial_rs_references"

    def test_relative_weakness_is_zero_not_none(self):
        bars = _make_daily_bars([100.0 + i * 0.1 for i in range(60)])
        strong_mkt = _make_daily_bars([100.0 + i * 2.0 for i in range(60)])
        res = evaluate_multi_factor_trend(
            bars,
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe="daily",
            market_benchmark_bars=strong_mkt,
        )
        rs = next(f for f in res.factors if f.name == "relative_strength")
        assert rs.detail["market_available"] is True
        assert rs.detail["market_score"] == 0.0
        assert rs.detail["market_diff"] < -1.0

    def test_intraday_rs_does_not_collide_same_day_hours(self):
        # Two intraday bars on the same UTC date with different hours
        t0 = 1746451800  # 2025-05-05 13:30 UTC
        stock_bars = [
            {"time": t0 + i * 3600, "open": 100.0 + i, "high": 101.0 + i, "low": 99.0 + i, "close": 100.0 + i, "volume": 1000}
            for i in range(15)
        ]
        # Shift ref bar timestamps by 30 minutes so same day, wrong hour
        ref_bars = [
            {"time": b["time"] + 1800, "open": b["open"], "high": b["high"], "low": b["low"], "close": b["close"], "volume": 1000}
            for b in stock_bars
        ]
        assert _aligned_roc_pair(stock_bars, ref_bars, 10, timeframe="1h") is None
        assert _aligned_roc_pair(stock_bars, stock_bars, 10, timeframe="1h") is not None

    def test_duplicate_bar_key_fails_closed(self):
        bars = _make_daily_bars([100.0 + i for i in range(30)])
        dup_ref = list(bars) + [dict(bars[-1])]
        assert _aligned_roc_pair(bars, dup_ref, 10, timeframe="daily") is None


# ── as_of_index, R3-F1, FU-F1, bars_timeframe (F5, F9) ───────────────────────

class TestAsOfAndBarKey:
    @pytest.mark.parametrize("bad_idx", [True, False, -1, 500, 1.5, "10"])
    def test_invalid_as_of_index_raises(self, bad_idx):
        fx = _load_fixture()["strong_bullish"]
        with pytest.raises(ValueError):
            evaluate_multi_factor_trend(
                fx["bars"],
                direction="Bullish",
                horizon_preset="Swing",
                bars_timeframe="daily",
                as_of_index=bad_idx,  # type: ignore[arg-type]
            )

    def test_bar_key_weekly_monthly_period_end_and_intraday_rejects_naive(self):
        # Mon 2025-01-06 -> Fri 2025-01-10
        assert _bar_key({"time": "2025-01-06"}, "weekly") == "2025-01-10"
        # Wed 2025-01-01 -> Fri 2025-01-31
        assert _bar_key({"time": "2025-01-01"}, "monthly") == "2025-01-31"
        assert _bar_key({"time": "2025-01-06"}, "daily") == "2025-01-06"
        # Intraday rejects date-only and naive ISO datetime
        assert _bar_key({"time": "2025-01-06"}, "1h") is None
        assert _bar_key({"time": "2025-01-06T10:00:00"}, "1h") is None
        assert _bar_key({"time": True}, "1h") is None
        aware_dt = datetime(2025, 1, 6, 15, 0, tzinfo=timezone.utc)
        assert _bar_key({"time": aware_dt.isoformat()}, "1h") == int(aware_dt.timestamp())

    def test_no_lookahead_daily_swings_benchmarks_and_period_start_htf(self):
        la = _load_fixture()["lookahead_trap"]
        idx = la["daily_as_of_index"]
        full_bars = la["daily_bars"]
        trunc_bars = full_bars[: idx + 1]
        full_mkt = la["market_bars"]
        trunc_mkt = full_mkt[: idx + 1]

        res_as_of = evaluate_multi_factor_trend(
            full_bars,
            direction="Bullish",
            horizon_preset="SemiAnnual",
            bars_timeframe="daily",
            market_benchmark_bars=full_mkt,
            primary_series_bars={
                "weekly": la["weekly_bars_period_start"],
                "monthly": la["monthly_bars_period_start"],
            },
            as_of_index=idx,
        )
        res_trunc = evaluate_multi_factor_trend(
            trunc_bars,
            direction="Bullish",
            horizon_preset="SemiAnnual",
            bars_timeframe="daily",
            market_benchmark_bars=trunc_mkt,
            primary_series_bars={
                "weekly": la["weekly_bars_period_start"],
                "monthly": la["monthly_bars_period_start"],
            },
            as_of_index=idx,
        )
        assert res_as_of.to_detail_dict() == res_trunc.to_detail_dict()
        for sw in res_as_of.confirmed_swings:
            assert sw.confirmed_at_index <= idx

        # Verify in-progress weekly/monthly period-start bars are excluded (R3-F1)
        as_of_date = full_bars[idx]["time"]
        htf = next(f for f in res_as_of.factors if f.name == "higher_timeframe")
        for tf, key_date in htf.detail.get("latest_frame_keys", {}).items():
            assert key_date <= as_of_date

    def test_no_lookahead_intraday_4h_nominal_span_blocks_1h_completion_lag(self):
        la = _load_fixture()["lookahead_trap"]
        res = evaluate_multi_factor_trend(
            la["bars_4h"],
            direction="Bullish",
            horizon_preset="Position",
            bars_timeframe="4h",
            primary_series_bars={"weekly": la["weekly_bars_period_start"]},
            as_of_index=la["bars_4h_as_of_index"],
        )
        assert res.horizon_preset == "Position"

        # Directly exercise intraday cross-TF filter: 4h nominal end = start + 14400
        # Poisoned 1h bar starts at as_of_start + 14400 and ends at +18000 -> MUST be excluded!
        from app.scoring.trend_methods import _filter_primary_series_as_of

        as_of_start = la["bars_4h"][la["bars_4h_as_of_index"]]["time"]
        filtered, reason = _filter_primary_series_as_of(
            la["bars_1h_with_poison_completion_lag"],
            tf="1h",
            bars_timeframe="4h",
            as_of_cutoff=as_of_start,
        )
        assert reason == "ok"
        assert filtered is not None
        assert len(filtered) > 0
        # Every surviving 1h bar must end <= as_of_start + 14400 (none has poisoned close == 1.0)
        assert all(b["time"] + 3600 <= as_of_start + 14400 for b in filtered)
        assert all(b["close"] > 50.0 for b in filtered)

    def test_undated_benchmark_fails_closed_with_as_of_index(self):
        fx = _load_fixture()["strong_bullish"]
        closes = [b["close"] for b in fx["market_bars"]]
        res = evaluate_multi_factor_trend(
            fx["bars"],
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe="daily",
            market_benchmark_closes=closes,
            as_of_index=100,
        )
        rs = next(f for f in res.factors if f.name == "relative_strength")
        assert rs.detail["market_available"] is False
        assert rs.detail["market_reason"] == "undated_benchmark_with_as_of"

    def test_bars_timeframe_none_does_not_default_htf_from_input_bars(self):
        fx = _load_fixture()["strong_bullish"]
        res = evaluate_multi_factor_trend(
            fx["bars"],
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe=None,
        )
        htf = next(f for f in res.factors if f.name == "higher_timeframe")
        assert htf.raw_score is None
        assert htf.state == "Unavailable"
        assert htf.reason == "missing_primary_evidence"

    def test_invalid_bar_ohlc_fails_closed(self):
        bars = _make_daily_bars([100.0 + i for i in range(60)])
        bars[10]["high"] = bars[10]["low"] - 5.0  # impossible OHLC
        res = evaluate_multi_factor_trend(
            bars,
            direction="Bullish",
            horizon_preset="Swing",
            bars_timeframe="daily",
        )
        assert res.measured is False
        assert res.data_state == "Unavailable"
        assert "invalid_bar_data" in res.reasons


# ── Cross-method comparison ──────────────────────────────────────────────────

class TestCompareTrendMethods:
    def test_compare_returns_all_four_methods_and_respects_gate(self):
        fx = _load_fixture()["strong_bullish"]
        rows = compare_trend_methods(
            "TEST",
            direction="Bullish",
            horizon="Swing",
            horizon_preset="Swing",
            bars=fx["bars"],
            benchmark_candles=fx["market_bars"],
            sector_benchmark_bars=fx["sector_bars"],
            bars_timeframe="daily",
        )
        assert len(rows) == 4
        assert all(isinstance(r, MethodComparisonRow) for r in rows)
        by_method = {r.method: r for r in rows}
        assert set(by_method.keys()) == {"additive", "crossover", "relative_strength", "multi_factor"}
        # Shipped config is disabled, so multi_factor MUST be refused.
        assert by_method["multi_factor"].measured is False
        assert by_method["multi_factor"].status == "REJECT"
        assert by_method["multi_factor"].reason == "formula_not_enabled"
        assert by_method["multi_factor"].score is None

        # With explicit allow_trial_multi_factor=True, multi_factor evaluates.
        rows_trial = compare_trend_methods(
            "TEST",
            direction="Bullish",
            horizon="Swing",
            horizon_preset="Swing",
            bars=fx["bars"],
            benchmark_candles=fx["market_bars"],
            sector_benchmark_bars=fx["sector_bars"],
            bars_timeframe="daily",
            allow_trial_multi_factor=True,
        )
        mf_trial = next(r for r in rows_trial if r.method == "multi_factor")
        assert mf_trial.measured is True
        assert mf_trial.score is not None
        assert mf_trial.weights_frozen == load_trend_methods_config()["weights"]
