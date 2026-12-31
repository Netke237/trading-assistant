"""The scan routers' stock scorer: ``stock_scorer.score_stock`` plus the
``multi_factor`` trend method and the refusal of unknown methods (#1173).

It lives outside ``stock_scorer`` because that file is hashed whole by
``config/verdict_files.lock.json``. No lock member may import this module.
The classic scorer scores every method it does not know as crossover, so a
router must score through here, never through ``stock_scorer``.

Only a request override may ask for ``multi_factor``. A horizon config naming
anything but a classic method is rejected: the tuner would score it as
crossover, so its verdicts would be evidence about another rule.
"""
from __future__ import annotations

import copy
from datetime import date
from typing import Literal

import yaml

from app.scoring import stock_scorer
from app.scoring.stock_scorer import (
    Direction,
    Horizon,
    RuleResult,
    StockScoreCard,
    _status_from_score,
    _worse,
)

_CLASSIC_METHODS = ("additive", "crossover", "relative_strength")
_HORIZON_TO_PRESET: dict[str, str] = {
    "Intraday": "Intraday",
    "Swing": "Swing",
    "Position": "Position",
}
_TREND_GATE_REASONS = frozenset({
    "formula_not_enabled",
    "unknown_trend_method",
    "invalid_trend_methods_config",
    "unsupported_horizon_preset",
})
_TREND_Q43_CAUTION_ALIGNMENTS = frozenset({
    "Conflicting",
    "Countertrend",
    "Opposite",
    "Emerging",
})


def _frozen_mf_config(cfg_mf: dict, preset: str) -> dict:
    return copy.deepcopy({
        "threshold_version": cfg_mf["threshold_version"],
        "approval_status": cfg_mf["approval_status"],
        "enabled": cfg_mf["enabled"],
        "weights": cfg_mf["weights"],
        "status_thresholds": cfg_mf["status_thresholds"],
        "minimum_trend_qualification": cfg_mf["minimum_trend_qualification"],
        "preset_params": cfg_mf["horizons"][preset],
    })


def _trend_multi_factor(
    bars: list[dict],
    direction: Direction,
    horizon: Horizon,
    *,
    horizon_preset: str | None = None,
    bars_timeframe: str | None = None,
    trend_bars: list[dict] | None = None,
    benchmark_candles: list[dict] | None = None,
    sector_benchmark_candles: list[dict] | None = None,
    primary_series_bars: dict[str, list[dict]] | None = None,
    trend_methods_config: dict | None = None,
    allow_trial_multi_factor: bool = False,
) -> tuple[RuleResult, dict | None]:
    from app.scoring.trend_assessment import TIMEFRAME_SPECS
    from app.scoring.trend_methods import (
        evaluate_multi_factor_trend,
        load_trend_methods_config,
        validate_trend_methods_config,
    )

    try:
        cfg_mf = (
            validate_trend_methods_config(trend_methods_config)
            if trend_methods_config is not None
            else load_trend_methods_config()
        )
    except (ValueError, OSError, yaml.YAMLError) as exc:
        return (
            RuleResult(
                "trend",
                "REJECT",
                0,
                {
                    "method": "multi_factor",
                    "reason": "invalid_trend_methods_config",
                    "error": str(exc),
                    "score": None,
                    "unrounded_score": None,
                },
                measured=False,
            ),
            None,
        )

    resolved_preset = (
        horizon_preset if horizon_preset is not None else _HORIZON_TO_PRESET.get(horizon)
    )
    frozen_cfg = (
        _frozen_mf_config(cfg_mf, resolved_preset)
        if isinstance(resolved_preset, str) and resolved_preset in TIMEFRAME_SPECS
        else None
    )

    if not cfg_mf["enabled"] and not allow_trial_multi_factor:
        return (
            RuleResult(
                "trend",
                "REJECT",
                0,
                {
                    "method": "multi_factor",
                    "reason": "formula_not_enabled",
                    "threshold_version": cfg_mf["threshold_version"],
                    "approval_status": cfg_mf["approval_status"],
                    "approved": False,
                    "score": None,
                    "unrounded_score": None,
                },
                measured=False,
            ),
            frozen_cfg,
        )

    if not isinstance(resolved_preset, str) or resolved_preset not in TIMEFRAME_SPECS:
        return (
            RuleResult(
                "trend",
                "REJECT",
                0,
                {
                    "method": "multi_factor",
                    "reason": "unsupported_horizon_preset",
                    "horizon_preset": horizon_preset,
                    "score": None,
                    "unrounded_score": None,
                },
                measured=False,
            ),
            None,
        )

    eval_bars = trend_bars if trend_bars is not None else bars
    mf = evaluate_multi_factor_trend(
        eval_bars,
        direction=direction,
        horizon_preset=resolved_preset,
        config=cfg_mf,
        bars_timeframe=bars_timeframe,
        market_benchmark_bars=benchmark_candles,
        sector_benchmark_bars=sector_benchmark_candles,
        primary_series_bars=primary_series_bars,
    )
    if not mf.measured:
        return RuleResult("trend", "CAUTION", 0, mf.to_detail_dict(), measured=False), frozen_cfg
    return RuleResult("trend", mf.status, mf.score, mf.to_detail_dict(), measured=True), frozen_cfg


def _unknown_trend(method) -> RuleResult:
    return RuleResult(
        "trend",
        "REJECT",
        0,
        {
            "method": method,
            "reason": "unknown_trend_method",
            "score": None,
            "unrounded_score": None,
        },
        measured=False,
    )


def rule_trend(
    closes: list[float],
    cfg: dict,
    direction: str = "Bullish",
    *,
    ma_func=None,
    bars: list[dict] | None = None,
    benchmark_closes: list[float] | None = None,
    horizon: Horizon = "Swing",
    horizon_preset: str | None = None,
    bars_timeframe: str | None = None,
    trend_bars: list[dict] | None = None,
    benchmark_candles: list[dict] | None = None,
    sector_benchmark_candles: list[dict] | None = None,
    primary_series_bars: dict[str, list[dict]] | None = None,
    trend_methods_config: dict | None = None,
    allow_trial_multi_factor: bool = False,
) -> RuleResult:
    """The trend rule of ``cfg``'s method, with no crossover fallback."""
    method = cfg["trend"].get("method", "additive")
    if method in _CLASSIC_METHODS:
        return stock_scorer._rule_trend(
            closes, cfg, direction, ma_func=ma_func, bars=bars,
            benchmark_closes=benchmark_closes,
        )
    if method == "multi_factor":
        result, _ = _trend_multi_factor(
            bars or [],
            direction,
            horizon,
            horizon_preset=horizon_preset,
            bars_timeframe=bars_timeframe,
            trend_bars=trend_bars,
            benchmark_candles=benchmark_candles,
            sector_benchmark_candles=sector_benchmark_candles,
            primary_series_bars=primary_series_bars,
            trend_methods_config=trend_methods_config,
            allow_trial_multi_factor=allow_trial_multi_factor,
        )
        return result
    return _unknown_trend(method)


def _replace_trend(
    card: StockScoreCard,
    trend: RuleResult,
    trend_config: dict,
    frozen_mf_config: dict | None,
) -> StockScoreCard:
    """``card`` with another trend rule: the score, the raw status, the trend
    component and the caps chain are worked out again from the card's own
    weights and gate results. Every other rule and gate is left as scored."""
    exp = card.explanation
    card.rules[0] = trend
    weights = exp["weights"]
    weighted_score = sum(r.score * weights[r.name] for r in card.rules[:5])
    final_score = round(weighted_score)
    final_status = _status_from_score(
        final_score, {"pass": exp["pass_threshold"], "caution": exp["caution_threshold"]}
    )
    raw_status = final_status

    classic_caps = exp["caps"]
    caps: list[dict] = []

    def record_cap(name: str, cap: str, detail: dict, config: dict):
        nonlocal final_status
        before = final_status
        final_status = _worse(final_status, cap)
        caps.append({"name": name, "status": cap, "before": before,
                     "after": final_status, "detail": copy.deepcopy(detail),
                     "config": copy.deepcopy(config)})

    withheld = False
    mf_cfg_or_empty = frozen_mf_config if frozen_mf_config is not None else {}
    if trend.detail.get("reason") in _TREND_GATE_REASONS:
        record_cap("trend_method_gate", "REJECT", trend.detail, mf_cfg_or_empty)
        withheld = True
    elif not trend.measured:
        record_cap("multi_factor_incomplete", "CAUTION", trend.detail, mf_cfg_or_empty)
        withheld = True
    elif trend.detail.get("alignment") in _TREND_Q43_CAUTION_ALIGNMENTS:
        record_cap("trend_alignment", "CAUTION", trend.detail, mf_cfg_or_empty)
    for cap in classic_caps:
        record_cap(cap["name"], cap["status"], cap["detail"], cap["config"])

    exp["components"]["trend"].update({
        "raw_score": trend.score,
        "status": trend.status,
        "measured": trend.measured,
        "contribution": trend.score * weights["trend"],
        "detail": copy.deepcopy(trend.detail),
        "config": trend_config,
    })
    exp.update({
        "score": final_score, "status": final_status, "raw_status": raw_status,
        "unrounded_score": weighted_score, "caps": caps,
    })
    if withheld:
        exp["trend_score_withheld"] = True
        exp["composite_score_unavailable"] = True
    card.score = final_score
    card.status = final_status
    return card


def score_stock(
    symbol: str,
    direction: Direction,
    horizon: Horizon,
    bars: list[dict],
    earnings_date: date | None = None,
    dividend_date: date | None = None,
    iv_rank: float | None = None,
    iv_basis: str = "absolute",
    overrides: dict | None = None,
    benchmark_candles: list[dict] | None = None,
    confidence: int | None = None,
    confidence_gate: dict | None = None,
    confidence_sample_size: int = 0,
    scoring_mode: Literal["stock", "options"] = "options",
    regime_signal: dict | None = None,
    regime_gate: dict | None = None,
    fundamentals: "FundamentalHealth | None" = None,
    fundamentals_gate: "dict | None" = None,
    *,
    horizon_preset: str | None = None,
    bars_timeframe: str | None = None,
    trend_bars: list[dict] | None = None,
    sector_benchmark_candles: list[dict] | None = None,
    primary_series_bars: dict[str, list[dict]] | None = None,
    trend_methods_config: dict | None = None,
    allow_trial_multi_factor: bool = False,
) -> StockScoreCard:
    """``stock_scorer.score_stock`` for the classic trend methods; for
    ``multi_factor`` or an unknown method, the same card with that trend rule.
    The keyword-only arguments feed ``multi_factor`` alone."""
    ov = dict(overrides or {})
    requested = "trend_method" in ov
    if requested:
        method = str(ov["trend_method"])
    else:
        method = stock_scorer._horizon_cfg(horizon)["trend"].get("method", "additive")

    classic_args = dict(
        earnings_date=earnings_date, dividend_date=dividend_date,
        iv_rank=iv_rank, iv_basis=iv_basis, overrides=overrides,
        benchmark_candles=benchmark_candles, confidence=confidence,
        confidence_gate=confidence_gate, confidence_sample_size=confidence_sample_size,
        scoring_mode=scoring_mode, regime_signal=regime_signal, regime_gate=regime_gate,
        fundamentals=fundamentals, fundamentals_gate=fundamentals_gate,
    )
    if method in _CLASSIC_METHODS:
        return stock_scorer.score_stock(symbol, direction, horizon, bars, **classic_args)

    # Without the override the classic scorer computes every other rule and
    # gate; only its trend rule is replaced below.
    ov.pop("trend_method", None)
    classic_args["overrides"] = ov
    card = stock_scorer.score_stock(symbol, direction, horizon, bars, **classic_args)

    frozen_mf_config: dict | None = None
    if requested and method == "multi_factor":
        trend, frozen_mf_config = _trend_multi_factor(
            bars,
            direction,
            horizon,
            horizon_preset=horizon_preset,
            bars_timeframe=bars_timeframe,
            trend_bars=trend_bars,
            benchmark_candles=benchmark_candles,
            sector_benchmark_candles=sector_benchmark_candles,
            primary_series_bars=primary_series_bars,
            trend_methods_config=trend_methods_config,
            allow_trial_multi_factor=allow_trial_multi_factor,
        )
        trend_config = copy.deepcopy(frozen_mf_config) if frozen_mf_config is not None else {}
    else:
        trend = _unknown_trend(method)
        trend_config = copy.deepcopy(card.explanation["components"]["trend"]["config"])
        trend_config["method"] = method
    return _replace_trend(card, trend, trend_config, frozen_mf_config)
