"""Parity, gating, config-freeze, and StockExplanation tests for 4-method trend
dispatch in ``app.scoring.trend_dispatch`` (#1143, #1173).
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
    resolve_rs_benchmark,
)
from app.scoring.trend_dispatch import rule_trend, score_stock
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

        # Direct rule_trend call returns RuleResult with no silent crossover fallback.
        direct = rule_trend([b["close"] for b in bars_up], {"trend": {"method": "bogus_method", "crossover": {}}})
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
        assert card.explanation["components"]["trend"]["config"] == {}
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


# ── T3 (#1144): Routers, analysis_verdict, and lifecycle allowlists ─────────


def _collect_unavailable_markers(obj: Any, prefix: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.endswith("_unavailable") and v is True:
                found.append(f"{prefix}.{k}" if prefix else k)
            else:
                found.extend(_collect_unavailable_markers(v, f"{prefix}.{k}" if prefix else k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            found.extend(_collect_unavailable_markers(v, f"{prefix}[{i}]"))
    return found


def _make_daily_series(n: int = 300) -> list[dict]:
    bars = _make_classic_bars(n, "up", 42)
    return bars


class TestT3HorizonPresetAndVerdict:
    def test_effective_horizon_preset_precedence(self):
        from types import SimpleNamespace

        from app.routers.stock_scan import _effective_horizon_preset

        hs = SimpleNamespace(horizon_preset="Quarterly")
        assert (
            _effective_horizon_preset(
                SimpleNamespace(
                    horizon_settings=hs,
                    horizon_preset="Annual",
                    params_horizon="SemiAnnual",
                    horizon="Position",
                    hold_max_days=200,
                )
            )
            == "Quarterly"
        )
        # Legacy ScanRequest.horizon_preset
        assert (
            _effective_horizon_preset(
                SimpleNamespace(
                    horizon_settings=None,
                    horizon_preset="Monthly",
                    horizon="Position",
                )
            )
            == "Monthly"
        )
        # Legacy StockScanRequest.params_horizon
        assert (
            _effective_horizon_preset(
                SimpleNamespace(
                    horizon_settings=None,
                    params_horizon="SemiAnnual",
                    horizon="Position",
                    hold_max_days=None,
                )
            )
            == "SemiAnnual"
        )
        # Legacy StockScanRequest.hold_max_days -> nearest tuned horizon
        assert (
            _effective_horizon_preset(
                SimpleNamespace(
                    horizon_settings=None,
                    params_horizon=None,
                    horizon="Position",
                    hold_max_days=200,
                )
            )
            == "Annual"
        )
        assert (
            _effective_horizon_preset(
                SimpleNamespace(
                    horizon_settings=None,
                    params_horizon=None,
                    horizon="Position",
                    hold_max_days=105,
                )
            )
            == "SemiAnnual"
        )
        # None when no preset/params/hold_max_days set
        assert (
            _effective_horizon_preset(
                SimpleNamespace(
                    horizon_settings=None,
                    horizon_preset=None,
                    params_horizon=None,
                    horizon="Swing",
                    hold_max_days=None,
                )
            )
            is None
        )

    def test_build_verdict_hides_fabricated_score_when_unavailable(self):
        from app.services.analysis_verdict import build_verdict

        default_v = build_verdict(
            direction="Bullish",
            horizon="Swing",
            stock_status="PASS",
            stock_score=80,
            cell_state="ADOPTED",
            gate_flags=[],
            earnings_veto=False,
            earnings_hold=False,
            earnings_days=None,
            valuation=None,
            price=100.0,
            stretched_percentile=0.90,
        )
        assert "The scan confirms this setup at PASS (score 80)." in default_v.entry_note

        withheld_v = build_verdict(
            direction="Bullish",
            horizon="Swing",
            stock_status="REJECT",
            stock_score=42,
            cell_state="ADOPTED",
            gate_flags=[],
            earnings_veto=False,
            earnings_hold=False,
            earnings_days=None,
            valuation=None,
            price=100.0,
            stretched_percentile=0.90,
            composite_score_unavailable=True,
        )
        assert (
            "The scan status is REJECT; composite score is unavailable because trend measurement is withheld."
            in withheld_v.entry_note
        )
        assert "score 42" not in withheld_v.entry_note


class TestT3RouterWiringAndFailClosed:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("horizon", ["Intraday", "Swing", "Position"])
    async def test_stock_scan_process_stock_disabled_multi_factor_fails_closed(self, horizon: str):
        from unittest.mock import AsyncMock, MagicMock, patch

        from app.routers import stock_scan
        from app.schemas.stock_scan import StockScanRequest

        bars = _make_daily_series(300)
        req = StockScanRequest(
            universe=[],
            symbols=["TEST"],
            direction="Bullish",
            horizon=horizon,  # type: ignore[arg-type]
            strategy="pullback_ema",
            overrides={"trend_method": "multi_factor"},
        )
        obs = MagicMock()
        captured: list[dict[str, Any]] = []
        real_score = score_stock

        def spy_score(*args: Any, **kwargs: Any):
            captured.append({"args": args, "kwargs": kwargs})
            return real_score(*args, **kwargs)

        with (
            patch("app.routers.stock_scan.get_historical_bars", AsyncMock(return_value=bars)),
            patch("app.routers.stock_scan.fetch_intraday_candles", MagicMock(return_value=[])),
            patch("app.routers.stock_scan.fetch_company_name_async", AsyncMock(return_value="Test")),
            patch("app.routers.stock_scan.fetch_price_async", AsyncMock(return_value=150.0)),
            patch("app.routers.stock_scan._daily_regime_history", AsyncMock(return_value=[])),
            patch("app.routers.stock_scan._regime_data_drop", MagicMock(return_value=None)),
            patch("app.routers.stock_scan.score_stock", side_effect=spy_score),
            patch("app.routers.stock_scan.observe_terminal", obs),
            patch("app.routers.stock_scan.observe_evaluation"),
            patch("app.routers.stock_scan.observe_configuration"),
        ):
            res = await stock_scan._process_stock(
                "TEST", req, "t3-scan", {"TEST": {"last": 150.0}}, []
            )

        assert res == {
            "symbol": "TEST",
            "reason": f"direction_conviction_unmeasured: no trend measurement for Bullish {horizon}",
        }
        assert len(captured) == 1
        kw = captured[0]["kwargs"]
        assert len(kw["bars"]) == 120
        assert kw["bars_timeframe"] == "daily"
        assert kw["horizon_preset"] is None
        assert len(kw["trend_bars"]) == 252
        assert kw["trend_bars"] == bars[-252:]
        obs.assert_called_with(
            "TEST", "no_data", "trend_unmeasured", observations={"direction": "Bullish"}
        )

    @pytest.mark.asyncio
    async def test_stock_scan_process_stock_classic_keeps_120_bars_no_trend_bars(self):
        from unittest.mock import AsyncMock, MagicMock, patch

        from app.routers import stock_scan
        from app.schemas.stock_scan import StockScanRequest

        bars = _make_daily_series(300)
        req = StockScanRequest(
            universe=[],
            symbols=["TEST"],
            direction="Bullish",
            horizon="Position",
            strategy="pullback_ema",
            params_horizon="SemiAnnual",
            overrides={"trend_method": "additive"},
        )
        captured: list[dict[str, Any]] = []
        real_score = score_stock

        def spy_score(*args: Any, **kwargs: Any):
            captured.append({"args": args, "kwargs": kwargs})
            return real_score(*args, **kwargs)

        with (
            patch("app.routers.stock_scan.get_historical_bars", AsyncMock(return_value=bars)),
            patch("app.routers.stock_scan.fetch_intraday_candles", MagicMock(return_value=[])),
            patch("app.routers.stock_scan.fetch_company_name_async", AsyncMock(return_value="Test")),
            patch("app.routers.stock_scan.fetch_price_async", AsyncMock(return_value=150.0)),
            patch("app.routers.stock_scan._daily_regime_history", AsyncMock(return_value=[])),
            patch("app.routers.stock_scan._regime_data_drop", MagicMock(return_value=None)),
            patch("app.routers.stock_scan.score_stock", side_effect=spy_score),
            patch("app.routers.stock_scan.observe_terminal"),
            patch("app.routers.stock_scan.observe_evaluation"),
            patch("app.routers.stock_scan.observe_configuration"),
        ):
            await stock_scan._process_stock(
                "TEST", req, "t3-scan", {"TEST": {"last": 150.0}}, []
            )

        assert len(captured) == 1
        kw = captured[0]["kwargs"]
        assert len(kw["bars"]) == 120
        assert kw["bars_timeframe"] == "daily"
        assert kw["horizon_preset"] == "SemiAnnual"
        assert kw.get("trend_bars") is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("horizon", ["Intraday", "Swing", "Position"])
    async def test_stock_scan_analyze_core_disabled_multi_factor_single_flag(self, horizon: str):
        from unittest.mock import AsyncMock, MagicMock, patch

        from app.routers import stock_scan
        from app.schemas.stock_scan import StockAnalysisRequest

        bars = _make_daily_series(300)
        req = StockAnalysisRequest(
            symbol="TEST",
            direction="Bullish",
            horizon=horizon,  # type: ignore[arg-type]
            strategy="pullback_ema",
            overrides={"trend_method": "multi_factor"},
        )
        captured: list[dict[str, Any]] = []
        real_score = score_stock

        def spy_score(*args: Any, **kwargs: Any):
            captured.append({"args": args, "kwargs": kwargs})
            return real_score(*args, **kwargs)

        with (
            patch("app.routers.stock_scan.get_historical_bars", AsyncMock(return_value=bars)),
            patch("app.routers.stock_scan.fetch_quotes", MagicMock(return_value={"TEST": {"last": 150.0}})),
            patch("app.routers.stock_scan.fetch_company_name_async", AsyncMock(return_value="Test")),
            patch("app.routers.stock_scan.fetch_price_async", AsyncMock(return_value=150.0)),
            patch("app.routers.stock_scan.fetch_intraday_candles", MagicMock(return_value=[])),
            patch("app.routers.stock_scan._daily_regime_history", AsyncMock(return_value=[])),
            patch("app.routers.stock_scan._regime_data_drop", MagicMock(return_value=None)),
            patch("app.routers.stock_scan._rs_benchmark_candles", AsyncMock(return_value=bars)),
            patch("app.routers.stock_scan.score_stock", side_effect=spy_score),
            patch("app.routers.stock_scan._get_fundamentals", AsyncMock(return_value=None)),
            patch("app.routers.stock_scan.get_db"),
        ):
            core = await stock_scan._analyze_core("TEST", req)

        assert core is not None
        assert len(captured) == 1
        kw = captured[0]["kwargs"]
        assert len(kw["bars"]) == 120
        assert kw["bars_timeframe"] == "daily"
        assert len(kw["trend_bars"]) == 252
        assert kw["trend_bars"] == bars[-252:]
        assert kw["benchmark_candles"][-1]["time"] == bars[-1]["time"]

        expected_reason = f"direction_conviction_unmeasured: no trend measurement for Bullish {horizon}"
        score_flags = [g for g in core.gate_flags if g["gate"] == "score"]
        dc_flags = [g for g in core.gate_flags if g["gate"] == "direction_conviction"]
        assert score_flags == [{"gate": "score", "status": "REJECT", "detail": expected_reason}]
        assert len(dc_flags) == 1
        assert dc_flags[0]["status"] == "REJECT"
        assert dc_flags[0]["detail"].startswith(stock_scan._SCAN_DROP_PREFIX)
        assert expected_reason in dc_flags[0]["detail"]
        assert core.card.explanation is not None
        assert core.card.explanation["composite_score_unavailable"] is True

    @pytest.mark.asyncio
    async def test_analyze_stock_passes_composite_score_unavailable_to_verdict(self):
        from unittest.mock import AsyncMock, MagicMock, patch

        from app.routers import stock_scan
        from app.schemas.stock_scan import StockAnalysisRequest

        bars = _make_daily_series(300)
        card = score_stock(
            "TEST",
            "Bullish",
            "Swing",
            bars[-120:],
            scoring_mode="stock",
            overrides={"trend_method": "multi_factor"},
            horizon_preset="Swing",
            bars_timeframe="daily",
            trend_bars=bars[-252:],
        )
        assert card.explanation is not None
        assert card.explanation["composite_score_unavailable"] is True

        req = StockAnalysisRequest(
            symbol="TEST",
            direction="Bullish",
            horizon="Swing",
            strategy="pullback_ema",
            overrides={"trend_method": "multi_factor"},
        )
        fake_core = stock_scan._AnalyzeCore(
            company="Test",
            price=150.0,
            card=card,
            regime_signal=None,
            fundamentals=None,
            signal=None,
            bt_result=None,
            conf_val=None,
            conf_txt=None,
            sector_rs_pct=None,
            next_event_days=None,
            next_event_label=None,
            daily_bars=bars,
            intraday_bars=[],
            daily_regime_bars=bars,
            gate_flags=[],
            earnings_days=None,
            earnings_veto=False,
            earnings_hold=False,
            earnings_date=None,
            cell=None,
        )
        with (
            patch("app.routers.stock_scan._analyze_core", AsyncMock(return_value=fake_core)),
            patch("app.routers.stock_scan.build_valuation", AsyncMock(return_value=None)),
            patch("app.routers.stock_scan.build_quarterly_trend", AsyncMock(return_value=None)),
            patch("app.routers.stock_scan.build_reward_risk", MagicMock(return_value=None)),
            patch("app.routers.stock_scan.record_verdict_snapshot", AsyncMock(return_value=None)),
            patch("app.routers.stock_scan._sector_context", AsyncMock(return_value=(None, None))),
            patch("app.routers.stock_scan._market_backdrop", AsyncMock(return_value=None)),
            patch(
                "app.routers.stock_scan._regime_block_for_horizon",
                MagicMock(
                    return_value=stock_scan.RegimeHorizonBlock(
                        horizon="Swing",
                        timeframe="daily",
                        state="Neutral",
                        p_stay=0.5,
                        stability="Moderate",
                        regime_age_days=1,
                        avg_regime_duration=5.0,
                        conviction_pct=50,
                        conviction_label="Low",
                        hmm_state=None,
                        alignment="Unavailable",
                        insufficient_data=True,
                    )
                ),
            ),
            patch("app.routers.stock_scan.load_valuation_cfg", MagicMock(return_value={"stretched_percentile": 0.9})),
        ):
            out = await stock_scan.analyze_stock(req)

        assert out.verdict is not None
        assert (
            "The scan status is REJECT; composite score is unavailable because trend measurement is withheld."
            in out.verdict.entry_note
        )
        assert f"score {card.score}" not in out.verdict.entry_note
        assert out.stock_score is None
        trend_rule = next(r for r in out.rules if r.name == "trend")
        assert trend_rule.score is None
        from app.services.verdict_history import build_snapshot
        snap = build_snapshot(out, "pullback_ema")
        assert snap["inputs"]["stock_score"] is None
        assert snap["inputs"]["composite_score_unavailable"] is True

    @pytest.mark.asyncio
    @pytest.mark.parametrize("horizon", ["Intraday", "Swing", "Position"])
    async def test_scan_process_symbol_disabled_multi_factor_fails_closed(self, horizon: str):
        import asyncio
        from unittest.mock import AsyncMock, MagicMock, patch

        from app.routers import scan
        from app.schemas import RejectedCandidate

        bars = _make_daily_series(300)
        chain = AsyncMock(return_value=[])
        captured: list[dict[str, Any]] = []
        real_score = score_stock

        def spy_score(*args: Any, **kwargs: Any):
            captured.append({"args": args, "kwargs": kwargs})
            return real_score(*args, **kwargs)

        with (
            patch("app.routers.scan.fetch_candles_async"),
            patch("app.routers.scan.fetch_price_async", AsyncMock(return_value=150.0)),
            patch("app.routers.scan.fetch_company_name_async", AsyncMock(return_value="Test")),
            patch("app.routers.scan.fetch_fundamentals_calendar", AsyncMock(return_value={})),
            patch("app.routers.scan.fetch_calendar_dates_async", AsyncMock(return_value=(None, None))),
            patch("app.routers.scan.fetch_intraday_candles", MagicMock(return_value=[])),
            patch("app.routers.scan._regime_data_drop", MagicMock(return_value=None)),
            patch("app.routers.scan._compute_omm", MagicMock(return_value=None)),
            patch("app.routers.scan._compute_dhmm", MagicMock(return_value=None)),
            patch("app.routers.scan.fetch_option_chain_async", chain),
            patch("app.routers.scan.log_event"),
            patch("app.routers.scan.score_stock", side_effect=spy_score),
        ):
            res = await scan._process_symbol(
                symbol="TEST",
                direction="Bullish",
                horizon=horizon,
                client=AsyncMock(),
                sem=asyncio.Semaphore(4),
                scan_id="t3-mf",
                bars_map={"TEST": bars},
                overrides={"trend_method": "multi_factor"},
                horizon_preset="Quarterly" if horizon == "Position" else horizon,
                direction_min_trend=None if horizon == "Intraday" else 40.0,
            )

        assert isinstance(res, RejectedCandidate)
        assert res.reason == f"direction_conviction_unmeasured: no trend measurement for Bullish {horizon}"
        assert res.breakdown is not None and res.breakdown["trend"] is None
        chain.assert_not_awaited()
        assert len(captured) == 1
        kw = captured[0]["kwargs"]
        assert kw["bars_timeframe"] == "daily"
        assert kw["horizon_preset"] == ("Quarterly" if horizon == "Position" else horizon)
        assert len(kw["trend_bars"]) == 252
        assert kw["trend_bars"] == bars[-252:]

    @pytest.mark.asyncio
    async def test_scan_process_symbol_incomplete_multi_factor_caution_drops_on_intraday(self):
        import asyncio
        from unittest.mock import AsyncMock, MagicMock, patch

        from app.routers import scan
        from app.schemas import RejectedCandidate
        from app.scoring.stock_scorer import RuleResult, StockScoreCard

        bars = _make_daily_series(300)
        chain = AsyncMock(return_value=[])
        incomplete_card = StockScoreCard(
            symbol="TEST",
            direction="Bullish",
            horizon="Intraday",
            score=75,
            status="CAUTION",
            rules=[
                RuleResult(
                    "trend",
                    "CAUTION",
                    0,
                    {"method": "multi_factor", "reason": "incomplete_factors", "score": None},
                    measured=False,
                )
            ],
        )
        with (
            patch("app.routers.scan.fetch_candles_async"),
            patch("app.routers.scan.fetch_price_async", AsyncMock(return_value=150.0)),
            patch("app.routers.scan.fetch_company_name_async", AsyncMock(return_value="Test")),
            patch("app.routers.scan.fetch_fundamentals_calendar", AsyncMock(return_value={})),
            patch("app.routers.scan.fetch_calendar_dates_async", AsyncMock(return_value=(None, None))),
            patch("app.routers.scan.fetch_intraday_candles", MagicMock(return_value=[])),
            patch("app.routers.scan._regime_data_drop", MagicMock(return_value=None)),
            patch("app.routers.scan._compute_omm", MagicMock(return_value=None)),
            patch("app.routers.scan._compute_dhmm", MagicMock(return_value=None)),
            patch("app.routers.scan.fetch_option_chain_async", chain),
            patch("app.routers.scan.log_event"),
            patch("app.routers.scan.score_stock", MagicMock(return_value=incomplete_card)),
        ):
            res = await scan._process_symbol(
                symbol="TEST",
                direction="Bullish",
                horizon="Intraday",
                client=AsyncMock(),
                sem=asyncio.Semaphore(4),
                scan_id="t3-mf-intraday",
                bars_map={"TEST": bars},
                overrides={"trend_method": "multi_factor"},
                horizon_preset="Intraday",
                direction_min_trend=None,
            )

        assert isinstance(res, RejectedCandidate)
        assert res.reason == "direction_conviction_unmeasured: no trend measurement for Bullish Intraday"
        chain.assert_not_awaited()


class TestT3LifecycleAllowlists:
    def test_project_round_trips_multi_factor_detail_config_and_caps(self):
        from app.services.scan_report_lifecycle import project

        fx = _load_fixture()["strong_bullish"]
        card = score_stock(
            "TEST",
            "Bullish",
            "Swing",
            fx["bars"],
            scoring_mode="stock",
            benchmark_candles=fx["market_bars"],
            sector_benchmark_candles=fx["sector_bars"],
            overrides={"trend_method": "multi_factor"},
            horizon_preset="Swing",
            bars_timeframe="daily",
            allow_trial_multi_factor=True,
        )
        assert card.explanation is not None
        detail = card.rules[0].detail
        config = card.explanation["components"]["trend"]["config"]

        # Verify source="input_bars" is exercised in this fixture.
        htf = next(f for f in detail["factors"] if f["name"] == "higher_timeframe")
        assert htf["detail"].get("source") == "input_bars"

        projected_detail = project(detail)
        projected_config = project(config)
        assert _collect_unavailable_markers(projected_detail) == []
        assert _collect_unavailable_markers(projected_config) == []
        assert projected_detail == detail
        assert projected_config == config

        # method and trend_method both preserve 'multi_factor'.
        assert project({"method": "multi_factor", "trend_method": "multi_factor"}) == {
            "method": "multi_factor",
            "trend_method": "multi_factor",
        }

        # All 3 new caps[].name entries survive project().
        caps = [
            {"name": "trend_method_gate", "status": "REJECT"},
            {"name": "multi_factor_incomplete", "status": "CAUTION"},
            {"name": "trend_alignment", "status": "CAUTION"},
        ]
        projected_caps = project({"caps": caps})
        assert projected_caps == {"caps": caps}
        assert _collect_unavailable_markers(projected_caps) == []

        # Non-empty reasons list and threshold_version survive project().
        extra = project(
            {
                "threshold_version": "2026-12-25.trial-1",
                "reasons": ["formula_not_enabled", "partial_rs_references"],
            }
        )
        assert extra == {
            "threshold_version": "2026-12-25.trial-1",
            "reasons": ["formula_not_enabled", "partial_rs_references"],
        }

    def test_project_keeps_reason_codes_under_a_multi_factor_trend_detail(self):
        from app.services.scan_report_lifecycle import project

        payload = {
            "caps": [{
                "name": "multi_factor_incomplete",
                "detail": {
                    "method": "multi_factor",
                    "reasons": ["incomplete_factors"],
                    "factors": [
                        {"name": "slopes", "reason": "insufficient_bars"},
                        {"name": "directional_strength", "reason": "ok", "detail": {"reason": "di_tie"}},
                    ],
                },
            }],
            "components": {"trend": {"detail": {"method": "multi_factor", "reason": "formula_not_enabled"}}},
        }
        assert project(payload, path="result") == payload
        unknown = project({"method": "bogus", "reason": "unknown_trend_method"}, path="result")
        assert unknown["reason"] == "unknown_trend_method"

    def test_project_blanks_reason_codes_outside_a_multi_factor_trend_detail(self):
        from app.services.scan_report_lifecycle import project

        projected = project(
            {
                "trend": {"method": "multi_factor", "reason": "ok"},
                "gate_flags": [{"gate": "backtest", "status": "PASS", "detail": "ok"}],
                "cell_verdict": {"reason": "weak_adx"},
            },
            path="result",
        )
        assert projected["trend"]["reason"] == "ok"
        assert projected["gate_flags"][0]["detail"] == ""
        assert projected["gate_flags"][0]["detail_unavailable"] is True
        assert projected["cell_verdict"]["reason"] == "diagnostic_unavailable"
        assert projected["cell_verdict"]["reason_unavailable"] is True

    def test_project_round_trips_intraday_latest_frame_keys(self):
        from app.services.scan_report_lifecycle import project

        unavail: list[str] = []
        payload = {
            "latest_frame_keys": {
                "5min": 1736173500,
                "15min": 1736173800,
                "1h": 1736173800,
                "4h": 1736173800,
            }
        }
        projected = project(payload, path="result", unavailable=unavail)
        assert projected == payload
        assert unavail == []

    def test_compare_trend_methods_drops_unaligned_classic_benchmark(self):
        from app.scoring.trend_methods import compare_trend_methods

        fx = _load_fixture()["strong_bullish"]
        bars = fx["bars"][:100]
        # Drop the final matching day from the benchmark so end dates differ.
        bench_gap = [b for b in fx["market_bars"] if b["time"] != bars[-1]["time"]]
        rows = compare_trend_methods(
            "TEST",
            direction="Bullish",
            horizon="Swing",
            horizon_preset="Swing",
            bars=bars,
            benchmark_candles=bench_gap,
            bars_timeframe="daily",
            as_of_index=len(bars) - 1,
            allow_trial_multi_factor=True,
        )
        by_method = {r.method: r for r in rows}
        rs_row = by_method["relative_strength"]
        assert rs_row.measured is False
        assert rs_row.score is None
        assert rs_row.detail["reason"] == "no_benchmark_data"

        # Extra trailing/future benchmark bars, missing interior bar, and reversed order
        # must also drop classic_bench because Classic _roc indexes by position.
        trailing_extra = list(fx["market_bars"][:105])
        missing_interior = list(fx["market_bars"][:95]) + list(fx["market_bars"][96:100])
        reversed_bench = list(reversed(fx["market_bars"][:100]))
        for bad_bench in (trailing_extra, missing_interior, reversed_bench):
            bad_rows = compare_trend_methods(
                "TEST",
                direction="Bullish",
                horizon="Swing",
                horizon_preset="Swing",
                bars=bars,
                benchmark_candles=bad_bench,
                bars_timeframe="daily",
                as_of_index=None,
                allow_trial_multi_factor=True,
            )
            bad_rs = {r.method: r for r in bad_rows}["relative_strength"]
            assert bad_rs.measured is False
            assert bad_rs.score is None
            assert bad_rs.detail["reason"] == "no_benchmark_data"

    def test_compare_trend_methods_drops_classic_benchmark_without_timeframe(self):
        """R3-COMPARE-RS-NONE-TIMEFRAME-BYPASS: with no bars_timeframe the
        alignment cannot be verified, so an unaligned benchmark must still be
        dropped instead of reaching Classic's positional _roc."""
        from app.scoring.trend_methods import compare_trend_methods

        fx = _load_fixture()["strong_bullish"]
        bars = fx["bars"][:100]
        trailing_extra = list(fx["market_bars"][:105])
        aligned = list(fx["market_bars"][:100])
        for bench in (trailing_extra, aligned):
            rows = compare_trend_methods(
                "TEST",
                direction="Bullish",
                horizon="Swing",
                horizon_preset="Swing",
                bars=bars,
                benchmark_candles=bench,
                as_of_index=None,
                allow_trial_multi_factor=True,
            )
            rs_row = {r.method: r for r in rows}["relative_strength"]
            assert rs_row.measured is False
            assert rs_row.score is None
            assert rs_row.detail["reason"] == "no_benchmark_data"

    def test_compare_trend_methods_drops_classic_benchmark_for_nonpositive_rs_period(self):
        from app.scoring.trend_methods import compare_trend_methods

        fx = _load_fixture()["strong_bullish"]
        bars = fx["bars"][:100]
        rows = compare_trend_methods(
            "TEST",
            direction="Bullish",
            horizon="Swing",
            horizon_preset="Swing",
            bars=bars,
            benchmark_candles=list(fx["market_bars"][:100]),
            overrides={"rs_period": 0},
            as_of_index=None,
            allow_trial_multi_factor=True,
        )
        rs_row = {r.method: r for r in rows}["relative_strength"]
        assert rs_row.measured is False
        assert rs_row.detail["reason"] == "no_benchmark_data"

