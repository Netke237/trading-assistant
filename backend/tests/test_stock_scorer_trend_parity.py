"""Parity, gating, config-freeze, and StockExplanation tests for 4-method trend
dispatch in ``app.scoring.stock_scorer`` (#1143).
"""
from __future__ import annotations

import copy
import inspect
import json
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.schemas import StockExplanation
from app.scoring.stock_scorer import (
    SCORING_VERSION,
    _rule_trend,
    resolve_rs_benchmark,
    score_stock,
)
from app.scoring.trend_methods import load_trend_methods_config

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "trend_methods_p023.json"


def _load_fixture() -> dict[str, Any]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _make_classic_bars(n: int = 80, trend: str = "up", seed: int = 42) -> list[dict]:
    """Exact bar generator used to capture base Classic golden outputs from fb8f55308."""
    r = random.Random(seed)
    p = 100.0
    bars = []
    d = date(2026, 6, 1)
    for i in range(n):
        if trend == "up":
            p *= 1 + r.uniform(0.003, 0.010)
        elif trend == "down":
            p *= 1 - r.uniform(0.003, 0.010)
        else:
            p *= 1 + r.uniform(-0.003, 0.003)
        o = p * (1 + r.uniform(-0.002, 0.002))
        c = p
        h = max(o, c) * (1 + r.uniform(0, 0.005))
        low_ = min(o, c) * (1 - r.uniform(0, 0.005))
        bars.append(
            {
                "time": (d + timedelta(days=i)).isoformat(),
                "open": o,
                "high": h,
                "low": low_,
                "close": c,
                "volume": 1_000_000,
            }
        )
    return bars


# Pinned verbatim from base commit fb8f55308 BEFORE any edits to stock_scorer.py.
# Never regenerate to make a test pass.
_CLASSIC_EXPLANATION_KEYS = [
    "caps",
    "caution_threshold",
    "components",
    "direction",
    "gate_config",
    "horizon",
    "iv_basis",
    "pass_threshold",
    "raw_status",
    "rounding",
    "score",
    "scoring_mode",
    "status",
    "symbol",
    "unrounded_score",
    "version",
    "weights",
]

_CLASSIC_BASE_ADDITIVE = {
    "adx_caution": 20,
    "adx_max": 30,
    "adx_pass": 25,
    "adx_period": 14,
    "ma_period": 20,
    "ma_type": "SMA",
    "price_max": 40,
    "slope_lookback": 10,
    "slope_max": 30,
    "status_caution": 40,
    "status_pass": 70,
}

_CLASSIC_BASE_CROSSOVER = {
    "fast_ema": 50,
    "fast_slope_required": False,
    "ma_type": "EMA",
    "slow_ema": 200,
    "slow_slope_required": True,
}

_CLASSIC_BASE_RS = {
    "benchmark": "NDX",
    "rs_caution_threshold": -1.0,
    "rs_pass_threshold": 2.0,
    "rs_period": 20,
}

_OPTIONS_WEIGHTS = {
    "event": 0.15,
    "pullback": 0.2,
    "trend": 0.3,
    "trigger": 0.25,
    "vol": 0.1,
}

_STOCK_WEIGHTS = {
    "event": 0.0,
    "pullback": 0.23529411764705885,
    "trend": 0.35294117647058826,
    "trigger": 0.29411764705882354,
    "vol": 0.11764705882352942,
}

_CLASSIC_GOLDEN: dict[str, dict[str, Any]] = {
    "additive:options": {
        "explanation_keys": _CLASSIC_EXPLANATION_KEYS,
        "raw_status": "PASS",
        "score": 64,
        "status": "PASS",
        "trend": {
            "detail": {
                "adx_max": 30,
                "adx_pts": 30,
                "adx_val": 100.0,
                "current_close": 422.53,
                "current_ma": 398.86,
                "method": "additive",
                "price_max": 40,
                "price_pts": 40,
                "slope_max": 30,
                "slope_pts": 30,
            },
            "measured": True,
            "score": 100,
            "status": "PASS",
        },
        "trend_component": {
            "config": {
                "additive": _CLASSIC_BASE_ADDITIVE,
                "crossover": _CLASSIC_BASE_CROSSOVER,
                "method": "additive",
                "relative_strength": _CLASSIC_BASE_RS,
            },
            "contribution": 30.0,
            "detail": {
                "adx_max": 30,
                "adx_pts": 30,
                "adx_val": 100.0,
                "current_close": 422.53,
                "current_ma": 398.86,
                "method": "additive",
                "price_max": 40,
                "price_pts": 40,
                "slope_max": 30,
                "slope_pts": 30,
            },
            "measured": True,
            "name": "trend",
            "raw_score": 100,
            "status": "PASS",
            "weight": 0.3,
            "wire_name": "trend",
        },
        "unrounded_score": 64.0,
        "volume_bonus": False,
        "weights": _OPTIONS_WEIGHTS,
    },
    "additive:stock": {
        "explanation_keys": _CLASSIC_EXPLANATION_KEYS,
        "raw_status": "CAUTION",
        "score": 54,
        "status": "CAUTION",
        "trend": {
            "detail": {
                "adx_max": 30,
                "adx_pts": 30,
                "adx_val": 100.0,
                "current_close": 422.53,
                "current_ma": 398.86,
                "method": "additive",
                "price_max": 40,
                "price_pts": 40,
                "slope_max": 30,
                "slope_pts": 30,
            },
            "measured": True,
            "score": 100,
            "status": "PASS",
        },
        "trend_component": {
            "config": {
                "additive": _CLASSIC_BASE_ADDITIVE,
                "crossover": _CLASSIC_BASE_CROSSOVER,
                "method": "additive",
                "relative_strength": _CLASSIC_BASE_RS,
            },
            "contribution": 35.294117647058826,
            "detail": {
                "adx_max": 30,
                "adx_pts": 30,
                "adx_val": 100.0,
                "current_close": 422.53,
                "current_ma": 398.86,
                "method": "additive",
                "price_max": 40,
                "price_pts": 40,
                "slope_max": 30,
                "slope_pts": 30,
            },
            "measured": True,
            "name": "trend",
            "raw_score": 100,
            "status": "PASS",
            "weight": 0.35294117647058826,
            "wire_name": "trend",
        },
        "unrounded_score": 54.117647058823536,
        "volume_bonus": False,
        "weights": _STOCK_WEIGHTS,
    },
    "crossover:options": {
        "explanation_keys": _CLASSIC_EXPLANATION_KEYS,
        "raw_status": "PASS",
        "score": 61,
        "status": "PASS",
        "trend": {
            "detail": {
                "fast_ma": 365.18,
                "method": "crossover",
                "slow_ma": 242.25,
            },
            "measured": True,
            "score": 90,
            "status": "PASS",
        },
        "trend_component": {
            "config": {
                "additive": _CLASSIC_BASE_ADDITIVE,
                "crossover": _CLASSIC_BASE_CROSSOVER,
                "method": "crossover",
                "relative_strength": _CLASSIC_BASE_RS,
            },
            "contribution": 27.0,
            "detail": {
                "fast_ma": 365.18,
                "method": "crossover",
                "slow_ma": 242.25,
            },
            "measured": True,
            "name": "trend",
            "raw_score": 90,
            "status": "PASS",
            "weight": 0.3,
            "wire_name": "trend",
        },
        "unrounded_score": 61.0,
        "volume_bonus": False,
        "weights": _OPTIONS_WEIGHTS,
    },
    "crossover:stock": {
        "explanation_keys": _CLASSIC_EXPLANATION_KEYS,
        "raw_status": "CAUTION",
        "score": 51,
        "status": "CAUTION",
        "trend": {
            "detail": {
                "fast_ma": 365.18,
                "method": "crossover",
                "slow_ma": 242.25,
            },
            "measured": True,
            "score": 90,
            "status": "PASS",
        },
        "trend_component": {
            "config": {
                "additive": _CLASSIC_BASE_ADDITIVE,
                "crossover": _CLASSIC_BASE_CROSSOVER,
                "method": "crossover",
                "relative_strength": _CLASSIC_BASE_RS,
            },
            "contribution": 31.764705882352942,
            "detail": {
                "fast_ma": 365.18,
                "method": "crossover",
                "slow_ma": 242.25,
            },
            "measured": True,
            "name": "trend",
            "raw_score": 90,
            "status": "PASS",
            "weight": 0.35294117647058826,
            "wire_name": "trend",
        },
        "unrounded_score": 50.58823529411765,
        "volume_bonus": False,
        "weights": _STOCK_WEIGHTS,
    },
    "relative_strength:options": {
        "explanation_keys": _CLASSIC_EXPLANATION_KEYS,
        "raw_status": "PASS",
        "score": 61,
        "status": "PASS",
        "trend": {
            "detail": {
                "bench_roc": 0.02,
                "benchmark": "NDX",
                "method": "relative_strength",
                "period": 20,
                "rs": 13.85,
                "stock_roc": 13.87,
            },
            "measured": True,
            "score": 90,
            "status": "PASS",
        },
        "trend_component": {
            "config": {
                "additive": _CLASSIC_BASE_ADDITIVE,
                "crossover": _CLASSIC_BASE_CROSSOVER,
                "method": "relative_strength",
                "relative_strength": _CLASSIC_BASE_RS,
            },
            "contribution": 27.0,
            "detail": {
                "bench_roc": 0.02,
                "benchmark": "NDX",
                "method": "relative_strength",
                "period": 20,
                "rs": 13.85,
                "stock_roc": 13.87,
            },
            "measured": True,
            "name": "trend",
            "raw_score": 90,
            "status": "PASS",
            "weight": 0.3,
            "wire_name": "trend",
        },
        "unrounded_score": 61.0,
        "volume_bonus": False,
        "weights": _OPTIONS_WEIGHTS,
    },
    "relative_strength:stock": {
        "explanation_keys": _CLASSIC_EXPLANATION_KEYS,
        "raw_status": "CAUTION",
        "score": 51,
        "status": "CAUTION",
        "trend": {
            "detail": {
                "bench_roc": 0.02,
                "benchmark": "NDX",
                "method": "relative_strength",
                "period": 20,
                "rs": 13.85,
                "stock_roc": 13.87,
            },
            "measured": True,
            "score": 90,
            "status": "PASS",
        },
        "trend_component": {
            "config": {
                "additive": _CLASSIC_BASE_ADDITIVE,
                "crossover": _CLASSIC_BASE_CROSSOVER,
                "method": "relative_strength",
                "relative_strength": _CLASSIC_BASE_RS,
            },
            "contribution": 31.764705882352942,
            "detail": {
                "bench_roc": 0.02,
                "benchmark": "NDX",
                "method": "relative_strength",
                "period": 20,
                "rs": 13.85,
                "stock_roc": 13.87,
            },
            "measured": True,
            "name": "trend",
            "raw_score": 90,
            "status": "PASS",
            "weight": 0.35294117647058826,
            "wire_name": "trend",
        },
        "unrounded_score": 50.58823529411765,
        "volume_bonus": False,
        "weights": _STOCK_WEIGHTS,
    },
}


class TestClassicGoldenParity:
    def test_scoring_version_and_rs_benchmark_unchanged(self):
        assert SCORING_VERSION == "2026-12-17.1"
        assert resolve_rs_benchmark("Swing", {"trend_method": "multi_factor"}) is None
        assert resolve_rs_benchmark("Swing", {"trend_method": "relative_strength"}) == "NDX"

    @pytest.mark.parametrize("method", ["additive", "crossover", "relative_strength"])
    @pytest.mark.parametrize("mode", ["options", "stock"])
    def test_classic_golden_outputs_match_base_exact(self, method: str, mode: str):
        bars_up = _make_classic_bars(220, "up", 42)
        bench = _make_classic_bars(220, "flat", 7)
        card = score_stock(
            "TEST",
            "Bullish",
            "Swing",
            bars_up,
            scoring_mode=mode,  # type: ignore[arg-type]
            iv_rank=28.0 if mode == "options" else None,
            benchmark_candles=bench,
            overrides={"trend_method": method},
        )
        assert card.explanation is not None
        exp = {k: v for k, v in card.explanation.items() if k != "evaluated_at"}
        actual = {
            "score": card.score,
            "status": card.status,
            "volume_bonus": card.volume_bonus,
            "trend": {
                "status": card.rules[0].status,
                "score": card.rules[0].score,
                "measured": card.rules[0].measured,
                "detail": card.rules[0].detail,
            },
            "explanation_keys": sorted(exp.keys()),
            "unrounded_score": exp["unrounded_score"],
            "raw_status": exp["raw_status"],
            "weights": exp["weights"],
            "trend_component": exp["components"]["trend"],
        }
        assert actual == _CLASSIC_GOLDEN[f"{method}:{mode}"]
        assert "trend_score_withheld" not in card.explanation
        assert "composite_score_unavailable" not in card.explanation

    def test_stock_explanation_serializer_omits_unset_flags_on_classic(self):
        bars_up = _make_classic_bars(220, "up", 42)
        card = score_stock(
            "TEST",
            "Bullish",
            "Swing",
            bars_up,
            scoring_mode="options",
            iv_rank=28.0,
            overrides={"trend_method": "additive"},
        )
        assert card.explanation is not None
        dumped = StockExplanation.model_validate(card.explanation).model_dump(mode="json")
        assert dumped == card.explanation
        assert "trend_score_withheld" not in dumped
        assert "composite_score_unavailable" not in dumped


class TestFourMethodDispatchAndGating:
    def test_new_score_stock_args_are_keyword_only(self):
        sig = inspect.signature(score_stock)
        for name in (
            "horizon_preset",
            "bars_timeframe",
            "trend_bars",
            "sector_benchmark_candles",
            "primary_series_bars",
            "trend_methods_config",
            "allow_trial_multi_factor",
        ):
            assert name in sig.parameters
            assert sig.parameters[name].kind is inspect.Parameter.KEYWORD_ONLY

    @pytest.mark.parametrize("method", ["additive", "crossover", "relative_strength", "multi_factor"])
    def test_cross_instrument_trend_parity_across_all_four_methods(self, method: str):
        fx = _load_fixture()["strong_bullish"]
        kwargs: dict[str, Any] = {
            "benchmark_candles": fx["market_bars"],
            "overrides": {"trend_method": method},
        }
        if method == "multi_factor":
            kwargs.update(
                horizon_preset="Swing",
                bars_timeframe="daily",
                sector_benchmark_candles=fx["sector_bars"],
                allow_trial_multi_factor=True,
            )

        stock_card = score_stock("TEST", "Bullish", "Swing", fx["bars"], scoring_mode="stock", **kwargs)
        options_card = score_stock(
            "TEST", "Bullish", "Swing", fx["bars"], scoring_mode="options", iv_rank=28.0, **kwargs
        )
        assert stock_card.rules[0] == options_card.rules[0]
        assert stock_card.explanation is not None
        assert options_card.explanation is not None
        assert stock_card.explanation["weights"] != options_card.explanation["weights"]
        assert stock_card.explanation["components"]["trend"]["detail"] == options_card.explanation["components"]["trend"]["detail"]
        assert stock_card.explanation["components"]["trend"]["config"] == options_card.explanation["components"]["trend"]["config"]
        if method == "multi_factor":
            assert stock_card.rules[0].measured is True
            assert stock_card.rules[0].status == "PASS"
            assert stock_card.rules[0].score is not None and stock_card.rules[0].score >= 70

    @pytest.mark.parametrize("horizon", ["Intraday", "Swing", "Position"])
    def test_disabled_multi_factor_fails_closed_even_on_intraday(self, horizon: str):
        fx = _load_fixture()["strong_bullish"]
        card = score_stock(
            "TEST",
            "Bullish",
            horizon,  # type: ignore[arg-type]
            fx["bars"],
            iv_rank=20.0,
            overrides={"trend_method": "multi_factor", "allow_trial_multi_factor": True},
        )
        trend = card.rules[0]
        assert trend.status == "REJECT"
        assert trend.score == 0
        assert trend.measured is False
        assert trend.detail["method"] == "multi_factor"
        assert trend.detail["reason"] == "formula_not_enabled"
        assert trend.detail["approved"] is False
        assert trend.detail["score"] is None
        assert trend.detail["unrounded_score"] is None
        assert card.status == "REJECT"
        assert card.explanation is not None
        assert card.explanation["trend_score_withheld"] is True
        assert card.explanation["composite_score_unavailable"] is True
        assert any(c["name"] == "trend_method_gate" and c["status"] == "REJECT" for c in card.explanation["caps"])
        # Valid preset freezes trend_methods.yaml config, not Classic crossover config.
        frozen = card.explanation["components"]["trend"]["config"]
        mf_cfg = load_trend_methods_config()
        assert frozen["threshold_version"] == mf_cfg["threshold_version"]
        assert frozen["enabled"] is False
        assert frozen["preset_params"] == mf_cfg["horizons"][horizon]
        assert "crossover" not in frozen

    def test_unknown_trend_method_rejects_without_crossover_fallback(self):
        bars_up = _make_classic_bars(220, "up", 42)
        card = score_stock(
            "TEST",
            "Bullish",
            "Swing",
            bars_up,
            iv_rank=20.0,
            overrides={"trend_method": "bogus_method"},
        )
        trend = card.rules[0]
        assert trend.status == "REJECT"
        assert trend.score == 0
        assert trend.measured is False
        assert trend.detail["method"] == "bogus_method"
        assert trend.detail["reason"] == "unknown_trend_method"
        assert trend.detail["score"] is None
        assert trend.detail["unrounded_score"] is None
        assert card.status == "REJECT"
        assert card.explanation is not None
        assert card.explanation["trend_score_withheld"] is True
        assert card.explanation["composite_score_unavailable"] is True
        assert any(c["name"] == "trend_method_gate" and c["status"] == "REJECT" for c in card.explanation["caps"])

        # Direct _rule_trend call returns RuleResult with no silent crossover fallback.
        direct = _rule_trend([b["close"] for b in bars_up], {"trend": {"method": "bogus_method", "crossover": {}}})
        assert direct.status == "REJECT"
        assert direct.measured is False
        assert direct.detail["reason"] == "unknown_trend_method"

    @pytest.mark.parametrize("bad_cfg", [{}, {"schema_version": 999}])
    def test_invalid_trend_methods_config_fails_closed(self, bad_cfg: dict):
        fx = _load_fixture()["strong_bullish"]
        card = score_stock(
            "TEST",
            "Bullish",
            "Swing",
            fx["bars"],
            overrides={"trend_method": "multi_factor"},
            trend_methods_config=bad_cfg,
            allow_trial_multi_factor=True,
        )
        trend = card.rules[0]
        assert trend.status == "REJECT"
        assert trend.score == 0
        assert trend.measured is False
        assert trend.detail["reason"] == "invalid_trend_methods_config"
        assert trend.detail["score"] is None
        assert trend.detail["unrounded_score"] is None
        assert card.status == "REJECT"
        assert card.explanation is not None
        assert card.explanation["trend_score_withheld"] is True
        assert card.explanation["composite_score_unavailable"] is True
        assert any(c["name"] == "trend_method_gate" and c["status"] == "REJECT" for c in card.explanation["caps"])

    @pytest.mark.parametrize("bad_preset", ["Custom", "UnknownPreset", ""])
    def test_unsupported_horizon_preset_fails_closed_without_collapsing(self, bad_preset: str):
        fx = _load_fixture()["strong_bullish"]
        card = score_stock(
            "TEST",
            "Bullish",
            "Position",
            fx["bars"],
            overrides={"trend_method": "multi_factor"},
            horizon_preset=bad_preset,
            bars_timeframe="daily",
            allow_trial_multi_factor=True,
        )
        trend = card.rules[0]
        assert trend.status == "REJECT"
        assert trend.score == 0
        assert trend.measured is False
        assert trend.detail["reason"] == "unsupported_horizon_preset"
        assert trend.detail["horizon_preset"] == bad_preset
        assert trend.detail["score"] is None
        assert trend.detail["unrounded_score"] is None
        assert card.status == "REJECT"
        assert card.explanation is not None
        assert card.explanation["trend_score_withheld"] is True
        assert card.explanation["composite_score_unavailable"] is True

    def test_incomplete_multi_factor_caps_caution_and_marks_withheld(self):
        fx = _load_fixture()["trailing_flat_bar"]
        card = score_stock(
            "TEST",
            "Bullish",
            "Swing",
            fx["bars"],
            iv_rank=20.0,
            overrides={
                "trend_method": "multi_factor",
                "weight_trend": 0.0,
                "weight_pullback": 0.0,
                "weight_trigger": 0.0,
                "weight_event": 0.0,
                "weight_vol": 1.0,
            },
            horizon_preset="Swing",
            bars_timeframe="daily",
            allow_trial_multi_factor=True,
        )
        trend = card.rules[0]
        assert trend.status == "CAUTION"
        assert trend.score == 0
        assert trend.measured is False
        assert trend.detail["score"] is None
        assert trend.detail["unrounded_score"] is None
        assert card.explanation is not None
        assert card.explanation["raw_status"] == "PASS"
        assert card.status == "CAUTION"
        assert card.explanation["trend_score_withheld"] is True
        assert card.explanation["composite_score_unavailable"] is True
        assert any(c["name"] == "multi_factor_incomplete" and c["status"] == "CAUTION" for c in card.explanation["caps"])

        # StockExplanation retains both flags when True.
        dumped = StockExplanation.model_validate(card.explanation).model_dump(mode="json")
        assert dumped["trend_score_withheld"] is True
        assert dumped["composite_score_unavailable"] is True

    @pytest.mark.parametrize(
        "preset,expected_alignment",
        [("SemiAnnual", "Conflicting"), ("Annual", "Countertrend")],
    )
    def test_q43_alignment_caps_final_status_below_pass(self, preset: str, expected_alignment: str):
        fx = _load_fixture()["dual_primary_conflicts"]
        card = score_stock(
            "TEST",
            "Bullish",
            "Position",
            fx["daily_bars"],
            iv_rank=20.0,
            overrides={
                "trend_method": "multi_factor",
                "weight_trend": 0.0,
                "weight_pullback": 0.0,
                "weight_trigger": 0.0,
                "weight_event": 0.0,
                "weight_vol": 1.0,
            },
            horizon_preset=preset,
            bars_timeframe="daily",
            primary_series_bars={"weekly": fx["weekly_up"], "monthly": fx["monthly_down"]},
            allow_trial_multi_factor=True,
        )
        trend = card.rules[0]
        assert trend.measured is True
        assert trend.detail["alignment"] == expected_alignment
        assert card.explanation is not None
        assert card.explanation["raw_status"] == "PASS"
        assert card.status == "CAUTION"
        assert "trend_score_withheld" not in card.explanation
        assert "composite_score_unavailable" not in card.explanation
        assert any(c["name"] == "trend_alignment" and c["status"] == "CAUTION" for c in card.explanation["caps"])

    def test_q43_opposite_and_emerging_alignments_cap_below_pass(self):
        fx = _load_fixture()
        # Opposite: strong bullish daily bars evaluated with Bearish direction.
        opp_card = score_stock(
            "TEST",
            "Bearish",
            "Swing",
            fx["strong_bullish"]["bars"],
            iv_rank=20.0,
            overrides={
                "trend_method": "multi_factor",
                "weight_trend": 0.0,
                "weight_pullback": 0.0,
                "weight_trigger": 0.0,
                "weight_event": 0.0,
                "weight_vol": 1.0,
            },
            horizon_preset="Swing",
            bars_timeframe="daily",
            allow_trial_multi_factor=True,
        )
        assert opp_card.rules[0].measured is True
        assert opp_card.rules[0].detail["alignment"] == "Opposite"
        assert opp_card.explanation is not None
        assert opp_card.explanation["raw_status"] == "PASS"
        assert opp_card.status == "CAUTION"
        assert any(c["name"] == "trend_alignment" and c["status"] == "CAUTION" for c in opp_card.explanation["caps"])

        # Emerging: SemiAnnual where weekly is neutral (flat) and monthly supports Bullish.
        dpc = fx["dual_primary_conflicts"]
        flat_weekly = [
            {**b, "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0}
            for b in dpc["weekly_up"]
        ]
        em_card = score_stock(
            "TEST",
            "Bullish",
            "Position",
            dpc["daily_bars"],
            iv_rank=20.0,
            overrides={
                "trend_method": "multi_factor",
                "weight_trend": 0.0,
                "weight_pullback": 0.0,
                "weight_trigger": 0.0,
                "weight_event": 0.0,
                "weight_vol": 1.0,
            },
            horizon_preset="SemiAnnual",
            bars_timeframe="daily",
            primary_series_bars={"weekly": flat_weekly, "monthly": dpc["monthly_up"]},
            allow_trial_multi_factor=True,
        )
        assert em_card.rules[0].measured is True
        assert em_card.rules[0].detail["alignment"] == "Emerging"
        assert em_card.explanation is not None
        assert em_card.explanation["raw_status"] == "PASS"
        assert em_card.status == "CAUTION"
        assert any(c["name"] == "trend_alignment" and c["status"] == "CAUTION" for c in em_card.explanation["caps"])

    def test_multi_factor_freezes_trend_methods_config_not_classic(self):
        fx = _load_fixture()["strong_bullish"]
        custom_cfg = copy.deepcopy(load_trend_methods_config())
        custom_cfg["weights"]["ma_alignment"] = 0.25
        custom_cfg["weights"]["slopes"] = 0.10
        card = score_stock(
            "TEST",
            "Bullish",
            "Swing",
            fx["bars"],
            overrides={"trend_method": "multi_factor", "ma_type": "SMA"},
            horizon_preset="Swing",
            bars_timeframe="daily",
            trend_methods_config=custom_cfg,
            allow_trial_multi_factor=True,
        )
        # Mutate caller dict after scoring; frozen config must stay unchanged.
        custom_cfg["weights"]["ma_alignment"] = 0.99
        assert card.explanation is not None
        frozen = card.explanation["components"]["trend"]["config"]
        assert set(frozen.keys()) == {
            "threshold_version",
            "approval_status",
            "enabled",
            "weights",
            "status_thresholds",
            "minimum_trend_qualification",
            "preset_params",
        }
        assert "crossover" not in frozen
        assert frozen["weights"]["ma_alignment"] == 0.25
        assert frozen["preset_params"] == load_trend_methods_config()["horizons"]["Swing"]

    def test_trend_bars_overrides_window_for_multi_factor_only(self):
        fx = _load_fixture()["strong_bullish"]
        full_bars = fx["bars"]
        short_bars = full_bars[-120:]
        base_card = score_stock(
            "TEST",
            "Bullish",
            "Swing",
            short_bars,
            scoring_mode="stock",
            overrides={"trend_method": "multi_factor"},
            horizon_preset="Swing",
            bars_timeframe="daily",
            allow_trial_multi_factor=True,
        )
        split_card = score_stock(
            "TEST",
            "Bullish",
            "Swing",
            short_bars,
            scoring_mode="stock",
            overrides={"trend_method": "multi_factor"},
            horizon_preset="Swing",
            bars_timeframe="daily",
            trend_bars=full_bars,
            allow_trial_multi_factor=True,
        )
        # Non-trend rules MUST still see short_bars unchanged.
        for name in ("pullback", "trigger", "event", "vol"):
            r_base = next(r for r in base_card.rules if r.name == name)
            r_split = next(r for r in split_card.rules if r.name == name)
            assert r_base == r_split
        # Trend rule saw full_bars (different confirmed swing history / self RS window).
        assert base_card.rules[0].detail["confirmed_swings"] != split_card.rules[0].detail["confirmed_swings"]

    def test_stock_explanation_serializer_preserves_explicit_false(self):
        bars_up = _make_classic_bars(220, "up", 42)
        card = score_stock("TEST", "Bullish", "Swing", bars_up, iv_rank=28.0)
        assert card.explanation is not None
        payload = {
            **card.explanation,
            "trend_score_withheld": False,
            "composite_score_unavailable": False,
        }
        dumped = StockExplanation.model_validate(payload).model_dump(mode="json")
        assert dumped["trend_score_withheld"] is False
        assert dumped["composite_score_unavailable"] is False
