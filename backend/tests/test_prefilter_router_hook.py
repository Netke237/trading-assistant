"""The sandbox pre-filter hook in the scan routers (#1167 / P03.2, stocks half).

Plan: docs/search-profiles/redesign/P03-942-prefilter-evidence-plan.md Part 3.
Harness: tests/test_confidence_gate_stocks.py's `_process_stock` patches.
"""
from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

import app.routers.stock_scan as ss
from app.schemas.stock_scan import PositionCardOut, StockScanRequest
from app.scoring.stock_scorer import RuleResult, StockScoreCard
from tests.test_confidence_gate_stocks import (
    _make_fake_bars, _make_fake_bt, _make_fake_signal,
)
from tests.test_setup_assessment import BASE, flat, series

APP = Path(__file__).resolve().parent.parent / "app"


def _card(horizon="Position", status="PASS", score=70, caps=(), trend=None):
    return StockScoreCard(
        symbol="AAPL", direction="Bullish", horizon=horizon, score=score, status=status,
        rules=[trend or RuleResult("trend", "PASS", 60, {})],
        explanation={"weights": {}, "raw_status": status,
                     "caps": [{"name": n, "status": s} for n, s in caps]},
    )


def _omm(conviction_pct):
    return SimpleNamespace(
        state="Bear", p_stay=0.9, stability="Stable", regime_age_days=5,
        avg_regime_duration=10.0, conviction_pct=conviction_pct,
        conviction_label="Moderate", interpretation="test",
    )


def _run(card, *, sink="none", bars=None, omm=None, horizon="Position", **req_kw):
    """(result, observe_terminal calls). ``sink="none"`` calls without the keyword."""
    req = StockScanRequest(universe=["AAPL"], direction="Bullish", horizon=horizon,
                           strategy="pullback_ema", **req_kw)
    bars = bars or _make_fake_bars()
    signal = _make_fake_signal()
    kwargs = {} if sink == "none" else {"prefilter_sink": sink}

    async def go():
        with patch.object(ss, "get_daily_regime_bars", new=AsyncMock(return_value=bars)), \
             patch.object(ss, "get_historical_bars", new=AsyncMock(return_value=bars)), \
             patch.object(ss, "fetch_company_name_async", new=AsyncMock(return_value="Apple Inc")), \
             patch.object(ss, "fetch_price_async", new=AsyncMock(return_value=152.0)), \
             patch.object(ss, "fetch_intraday_candles", return_value=[]), \
             patch.object(ss, "score_stock", return_value=card), \
             patch.object(ss, "compute_omm", return_value=omm), \
             patch.object(ss, "compute_directional_hmm", side_effect=RuntimeError), \
             patch.object(ss, "_get_fundamentals", new=AsyncMock(return_value=None)), \
             patch.object(ss, "_SIGNAL_FNS", {"pullback_ema": lambda *a, **kw: signal}), \
             patch.object(ss, "_get_backtest_cached", return_value=_make_fake_bt()), \
             patch.object(ss, "get_cached", return_value={"confidence": 60, "sample_size": 50}), \
             patch.object(ss, "observe_terminal") as terminal:
            result = await ss._process_stock("AAPL", req, "scan-1", {}, [], **kwargs)
            return result, terminal.call_args_list

    return asyncio.run(go())


def _one(sink):
    assert len(sink) == 1
    record = sink[0]
    json.dumps(record, allow_nan=False)
    assert (record["symbol"], record["instrument"], record["checkpoint"]) == (
        "AAPL", "stocks", "status_gate")
    return record


def _unmeasured_trend():
    return RuleResult("trend", "CAUTION", 0, {"method": "multi_factor"}, measured=False)


@pytest.mark.parametrize(
    "card_kwargs,req_kwargs,cause",
    [
        ({"status": "REJECT", "score": 30}, {}, "composite_total"),
        ({"status": "REJECT", "score": 30, "caps": (("fundamentals", "REJECT"),)}, {}, "veto"),
        ({"score": 40}, {"min_stock_score": 50}, "min_score"),
        ({"status": "REJECT", "score": 0, "trend": _unmeasured_trend()}, {}, "trend_unmeasured"),
    ],
    ids=["composite_total", "veto", "min_score", "trend_unmeasured"],
)
def test_stocks_hook_records_status_and_min_score_rejects(card_kwargs, req_kwargs, cause):
    sink: list = []
    result, _ = _run(_card(**card_kwargs), sink=sink, **req_kwargs)
    assert set(result) == {"symbol", "reason"}  # Classic still rejects
    record = _one(sink)
    assert record["classic_rejected"] is True
    evidence = record["evidence"]
    assert evidence["classic_reject_cause"] == cause
    assert evidence["classic_score"] == card_kwargs["score"]
    assert evidence["vetoes"] == (["fundamentals"] if cause == "veto" else [])


def test_stocks_hook_records_a_candidate_as_not_rejected():
    sink: list = []
    result, _ = _run(_card(), sink=sink)
    assert isinstance(result, PositionCardOut)
    record = _one(sink)
    assert record["classic_rejected"] is False
    assert record["evidence"]["classic_reject_cause"] is None
    assert record["evidence"]["contract_stage"] is None


def test_daily_pullback_preset_records_the_setup_stage():
    # BASE with a midpoint between closes: Position confirms swings over 3 bars.
    path = [BASE[0]] + [c for a, b in zip(BASE, BASE[1:]) for c in ((a + b) / 2, b)]
    bars = flat(10) + [{**b, "time": 10 + b["time"]} for b in series(path)]
    sink: list = []
    _run(_card(), sink=sink, bars=bars)
    evidence = _one(sink)["evidence"]
    assert evidence["horizon_preset"] == "Position"
    assert evidence["bar_count"] == len(bars)
    assert (evidence["stage"], evidence["checks"]["structure"]["result"]) == ("Early", "pass")


def test_stocks_regime_headwind_and_confidence_vetoes():
    sink: list = []
    result, _ = _run(_card(), sink=sink, omm=_omm(-50), regime_filter=True,
                     confidence_reject_below=40)
    assert result["reason"] == "regime headwind"
    record = _one(sink)
    assert record["evidence"]["vetoes"] == ["regime_headwind"]
    assert record["evidence"]["unknown_vetoes"] == ["confidence"]
    # The headwind drop comes after this checkpoint, so it is not the cause here.
    assert record["classic_rejected"] is False


def test_stocks_headwind_is_no_veto_without_the_regime_filter():
    sink: list = []
    _run(_card(), sink=sink, omm=_omm(-50))
    evidence = _one(sink)["evidence"]
    assert (evidence["vetoes"], evidence["unknown_vetoes"]) == ([], [])


CASES = [
    ({}, {}),
    ({"status": "REJECT", "score": 30}, {}),
    ({"score": 40}, {"min_stock_score": 50}),
    ({"status": "REJECT", "score": 0, "trend": _unmeasured_trend()}, {}),
    ({}, {"regime_filter": True, "confidence_reject_below": 70}),
]


def _comparable(result):
    if isinstance(result, PositionCardOut):
        return result.model_dump(exclude={"rec_id"})
    return result


@pytest.mark.parametrize("card_kwargs,req_kwargs", CASES)
def test_hook_does_not_change_classic_results(card_kwargs, req_kwargs):
    without, calls_without = _run(_card(**card_kwargs), **req_kwargs)
    sink: list = []
    with_sink, calls_with = _run(_card(**card_kwargs), sink=sink, **req_kwargs)
    assert _comparable(with_sink) == _comparable(without)
    assert calls_with == calls_without
    assert sink


def test_no_sink_means_the_helper_is_never_called():
    with patch.object(ss, "retain_prefilter_evidence") as helper:
        _run(_card())
        _run(_card(), sink=None)
    helper.assert_not_called()


@pytest.mark.parametrize(
    "target",
    [
        "app.routers.stock_scan.retain_prefilter_evidence",
        "app.scoring.prefilter_evidence.build_prefilter_evidence",
        "app.scoring.prefilter_evidence.assess_setup",
    ],
)
@pytest.mark.parametrize("card_kwargs", [{}, {"status": "REJECT", "score": 30}])
def test_hook_failure_is_contained(target, card_kwargs):
    without, calls_without = _run(_card(**card_kwargs))
    sink: list = []
    with patch(target, side_effect=RuntimeError("boom")):
        with_sink, calls_with = _run(_card(**card_kwargs), sink=sink)
    assert _comparable(with_sink) == _comparable(without)
    assert calls_with == calls_without
    assert sink == [{"symbol": "AAPL", "instrument": "stocks",
                     "checkpoint": "status_gate", "error": "evidence_failed"}]


@pytest.mark.parametrize(
    "preset,timeframe", [("Swing", "4h"), ("Intraday", "15min"), ("Annual", "weekly")]
)
def test_non_daily_pullback_preset_records_no_setup(preset, timeframe):
    sink: list = []
    with patch.object(ss, "_effective_horizon_preset", return_value=preset):
        _run(_card(horizon="Swing"), sink=sink, horizon="Swing")
    evidence = _one(sink)["evidence"]
    assert evidence["horizon_preset"] == preset
    assert evidence["stage"] is None
    assert evidence["stage_reason"] == f"pullback_timeframe_not_supplied:{timeframe}"


def test_no_production_caller_passes_the_sink():
    offenders = [
        f"{path.relative_to(APP)}:{node.lineno}"
        for path in APP.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.Call)
        and any(k.arg == "prefilter_sink" for k in node.keywords)
    ]
    assert offenders == []
