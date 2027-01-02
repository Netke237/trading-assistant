"""The sandbox pre-filter hook in the scan routers (#1167 stocks, #1168 options / P03.2).

Plan: docs/search-profiles/redesign/P03-942-prefilter-evidence-plan.md Part 3.
Harness: tests/test_confidence_gate_stocks.py's `_process_stock` patches;
tests/test_p3c_options_direction_unmeasured.py's `_process_symbol` patches.
"""
from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

import app.routers.scan as scan
import app.routers.stock_scan as ss
from app.schemas import RejectedCandidate, TradeCardData
from app.schemas.stock_scan import PositionCardOut, StockScanRequest
from app.scoring.stock_scorer import RuleResult, StockScoreCard
from tests.test_confidence_gate_stocks import (
    _make_fake_bars, _make_fake_bt, _make_fake_signal,
)
from tests.test_a4_intraday_regime_bars import DAILY, INTRADAY, _sem
from tests.test_scan_endpoint import _rr_test_chain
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


def test_stocks_hook_records_unreadable_caps_as_veto_unknown():
    card = _card(status="REJECT", score=30)
    card.explanation = None
    sink: list = []
    _run(card, sink=sink)
    assert _one(sink)["evidence"]["classic_reject_cause"] == "veto_unknown"


def test_stocks_hook_records_a_candidate_as_not_rejected():
    sink: list = []
    result, _ = _run(_card(), sink=sink)
    assert isinstance(result, PositionCardOut)
    record = _one(sink)
    assert record["classic_rejected"] is False
    assert record["evidence"]["classic_reject_cause"] is None
    assert record["evidence"]["contract_stage"] is None


def _early_bars():
    """Bars that read as an intact Early setup on the Position preset."""
    # BASE with a midpoint between closes: Position confirms swings over 3 bars.
    path = [BASE[0]] + [c for a, b in zip(BASE, BASE[1:]) for c in ((a + b) / 2, b)]
    return flat(10) + [{**b, "time": 10 + b["time"]} for b in series(path)]


def test_daily_pullback_preset_records_the_setup_stage():
    bars = _early_bars()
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


# ── Options: `_process_symbol` (#1168) ───────────────────────────────────────

_CARD_REJECT = {"status": "REJECT", "score": 30}
_UNMEASURED = "direction_conviction_unmeasured:"


def _early_card(*, earnings_days=None, **kwargs):
    """A card that reads `early` on `_early_bars` when nothing vetoes it."""
    card = _card(**kwargs)
    card.rules = [
        RuleResult("trend", "PASS", 80, {"method": "multi_factor", "alignment": "Fully aligned"}),
        RuleResult("pullback", "PASS", 80, {}),
        RuleResult("trigger", "CAUTION", 40, {"momentum_count": 1, "candle": "none"}),
        RuleResult("event", "PASS", 90, {"earnings_days": earnings_days}),
        RuleResult("vol", "PASS", 80, {}),
    ]
    card.explanation["weights"] = {
        "trend": 30, "pullback": 20, "trigger": 25, "event": 15, "vol": 10}
    return card


def _run_options(card_pre, card=None, *, sink="none", chain=None, bars=None,
                 horizon="Position", **kwargs):
    """(result, side effects). ``sink="none"`` calls without the keyword.

    Side effects are the `log_event` calls (without the scan id's rec ids) and
    both `observe_terminal` seams.
    """
    if sink != "none":
        kwargs["prefilter_sink"] = sink
    kwargs.setdefault("horizon_preset", horizon)

    async def go():
        with patch.object(scan, "get_daily_regime_bars", new=AsyncMock(return_value=DAILY)), \
             patch.object(scan, "fetch_intraday_candles", return_value=INTRADAY), \
             patch.object(scan, "fetch_company_name_async", new=AsyncMock(return_value="X")), \
             patch.object(scan, "fetch_fundamentals_calendar", new=AsyncMock(return_value={})), \
             patch.object(scan, "fetch_calendar_dates_async", new=AsyncMock(return_value=(None, None))), \
             patch.object(scan, "fetch_option_chain_async", new=AsyncMock(return_value=chain or [])), \
             patch.object(scan, "_compute_omm", return_value=None), \
             patch.object(scan, "_compute_dhmm", return_value=None), \
             patch.object(scan.confidence_cache, "get_cached",
                          return_value={"confidence": 60, "sample_size": 50}), \
             patch.object(scan, "_HESTON_PRICING_ENABLED", False), \
             patch.object(scan, "score_stock", side_effect=[card_pre, card or card_pre]), \
             patch.object(scan, "new_rec_id", return_value="rec"), \
             patch.object(scan, "log_event") as events, \
             patch.object(ss, "observe_terminal") as terminal:
            result = await scan._process_symbol(
                "AAPL", "Bullish", horizon, AsyncMock(), _sem(), "scan-1",
                bars_map={"AAPL": bars or DAILY}, **kwargs)
            return result, (events.call_args_list, terminal.call_args_list)

    return asyncio.run(go())


def _by_checkpoint(sink):
    for record in sink:
        json.dumps(record, allow_nan=False)
        assert (record["symbol"], record["instrument"]) == ("AAPL", "options")
    return {record["checkpoint"]: record for record in sink}


def test_options_hook_records_pre_screen_reject():
    sink: list = []
    result, _ = _run_options(_card(**_CARD_REJECT), sink=sink)
    assert result.reason == "Pre-screen: score 30 rejected"
    records = _by_checkpoint(sink)
    assert list(records) == ["pre_screen"]
    record = records["pre_screen"]
    assert record["classic_rejected"] is True
    assert record["evidence"]["classic_reject_cause"] == "composite_total"
    assert record["evidence"]["classic_score"] == 30
    assert record["evidence"]["contract_stage"] == "not_evaluated"


def test_options_hook_records_unreadable_caps_as_veto_unknown():
    card = _card(**_CARD_REJECT)
    card.explanation = None
    sink: list = []
    _run_options(card, sink=sink)
    evidence = _by_checkpoint(sink)["pre_screen"]["evidence"]
    assert evidence["classic_reject_cause"] == "veto_unknown"


def test_options_hook_records_score_gate_reject():
    sink: list = []
    final = _card(**_CARD_REJECT, caps=(("confidence", "REJECT"),))
    result, _ = _run_options(_card(), final, sink=sink, chain=_rr_test_chain(), gate={})
    assert result.reason == "Score gate: score 30 rejected"
    records = _by_checkpoint(sink)
    assert list(records) == ["pre_screen", "score_gate"]
    assert records["pre_screen"]["classic_rejected"] is False
    record = records["score_gate"]
    assert record["classic_rejected"] is True
    assert record["evidence"]["classic_reject_cause"] == "veto"
    # At the final score, confidence is read from the card cap.
    assert record["evidence"]["vetoes"] == ["confidence"]
    assert record["evidence"]["unknown_vetoes"] == []


@pytest.mark.parametrize(
    "veto_kwargs", [{"veto_days": 45}, {"hold_max_days": 45}], ids=["passed", "resolved"])
def test_options_earnings_inside_hold_is_a_router_veto(veto_kwargs):
    def evidence_for(earnings_days):
        sink: list = []
        _run_options(_early_card(earnings_days=earnings_days), sink=sink,
                     bars=_early_bars(), **veto_kwargs)
        return _by_checkpoint(sink)["pre_screen"]["evidence"]

    control = evidence_for(None)
    assert (control["vetoes"], control["list_outcome"]) == ([], "early")
    evidence = evidence_for(35)
    assert evidence["vetoes"] == ["earnings"]
    assert evidence["list_outcome"] != "early"


def test_options_pre_screen_confidence_is_an_unknown_veto():
    sink: list = []
    _run_options(_early_card(**_CARD_REJECT), sink=sink, bars=_early_bars(), gate={})
    evidence = _by_checkpoint(sink)["pre_screen"]["evidence"]
    assert evidence["unknown_vetoes"] == ["confidence"]
    assert evidence["list_outcome"] == "diagnostic"


def _unmeasured_rs_trend():
    return RuleResult("trend", "CAUTION", 50, {}, measured=False)


@pytest.mark.parametrize(
    "card_kwargs,min_trend",
    [
        ({"trend": _unmeasured_rs_trend()}, 40),
        ({"status": "REJECT", "score": 0, "trend": _unmeasured_trend()}, None),
        ({"trend": _unmeasured_trend()}, None),
    ],
    ids=["relative_strength_no_benchmark", "multi_factor_incomplete_reject",
         "multi_factor_incomplete_exempt"],
)
def test_options_pre_screen_unmeasured_trend_cause(card_kwargs, min_trend):
    sink: list = []
    result, _ = _run_options(_card(**card_kwargs), sink=sink, direction_min_trend=min_trend)
    assert result.reason.startswith(_UNMEASURED)
    record = _by_checkpoint(sink)["pre_screen"]
    assert record["classic_rejected"] is True
    assert record["evidence"]["classic_reject_cause"] == "trend_unmeasured"


def test_options_unmeasured_trend_without_a_floor_is_not_a_cause():
    sink: list = []
    result, _ = _run_options(_card(trend=_unmeasured_rs_trend()), sink=sink)
    assert result.reason == "no option chain"
    assert _by_checkpoint(sink)["pre_screen"]["classic_rejected"] is False


def _comparable_options(result):
    if isinstance(result, TradeCardData):
        dumped = result.model_dump()
        dumped["exit"]["finalStop"].pop("computedAt")  # wall clock
        return dumped
    return result


OPTIONS_CASES = {
    "pre_reject": ({"card_pre": _CARD_REJECT}, {}),
    "pre_unmeasured_reject": (
        {"card_pre": {"status": "REJECT", "score": 0, "trend": _unmeasured_rs_trend()}},
        {"direction_min_trend": 40}),
    "pre_unmeasured": (
        {"card_pre": {"trend": _unmeasured_rs_trend()}}, {"direction_min_trend": 40}),
    "gate_reject": ({"card_pre": {}, "card": _CARD_REJECT}, {"chain": True}),
    "no_chain": ({"card_pre": {}}, {}),
    "candidate": ({"card_pre": {}}, {"chain": True}),
}


@pytest.mark.parametrize("case", OPTIONS_CASES)
def test_hook_does_not_change_classic_options_results(case):
    cards, kwargs = OPTIONS_CASES[case]

    def run(**extra):
        kw = dict(kwargs)
        if kw.pop("chain", False):
            kw["chain"] = _rr_test_chain()
        final = _card(**cards.get("card", cards["card_pre"]))
        if case == "candidate":
            final.explanation = None  # a hand-built one fails the wire schema
        return _run_options(_card(**cards["card_pre"]), final, **kw, **extra)

    without, effects_without = run()
    sink: list = []
    with_sink, effects_with = run(sink=sink)
    assert isinstance(without, TradeCardData if case == "candidate" else RejectedCandidate)
    assert _comparable_options(with_sink) == _comparable_options(without)
    assert effects_with == effects_without
    assert sink and all("evidence" in r for r in sink)


def test_options_no_sink_means_no_evidence_work():
    with patch.object(scan, "retain_prefilter_evidence") as helper, \
         patch.object(scan, "classic_reject_cause_for") as causes:
        _run_options(_card(), _card(**_CARD_REJECT), chain=_rr_test_chain())
        _run_options(_card(**_CARD_REJECT), sink=None)
    helper.assert_not_called()
    causes.assert_not_called()


@pytest.mark.parametrize(
    "target",
    [
        "app.routers.scan.retain_prefilter_evidence",
        "app.routers.scan.classic_reject_cause_for",
        "app.scoring.prefilter_evidence.build_prefilter_evidence",
    ],
)
def test_options_hook_failure_is_contained(target):
    def run(**extra):
        return _run_options(_card(), _card(**_CARD_REJECT), chain=_rr_test_chain(), **extra)

    without, effects_without = run()
    sink: list = []
    with patch(target, side_effect=RuntimeError("boom")):
        with_sink, effects_with = run(sink=sink)
    assert with_sink == without
    assert effects_with == effects_without
    # `classic_reject_cause_for` is only reached for a REJECT card (the final score).
    failed = ["score_gate"] if target.endswith("classic_reject_cause_for") else ["pre_screen", "score_gate"]
    assert [r for r in sink if "error" in r] == [
        {"symbol": "AAPL", "instrument": "options", "checkpoint": c, "error": "evidence_failed"}
        for c in failed
    ]


def test_options_non_daily_pullback_preset_records_no_setup():
    sink: list = []
    _run_options(_card(horizon="Swing"), sink=sink, horizon="Swing")
    evidence = _by_checkpoint(sink)["pre_screen"]["evidence"]
    assert evidence["horizon_preset"] == "Swing"
    assert evidence["stage"] is None
    assert evidence["stage_reason"] == "pullback_timeframe_not_supplied:4h"


def test_no_production_caller_passes_the_sink():
    offenders = [
        f"{path.relative_to(APP)}:{node.lineno}"
        for path in APP.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.Call)
        and any(k.arg == "prefilter_sink" for k in node.keywords)
    ]
    assert offenders == []
    # Only the two router workers declare the sink; nothing else takes one.
    declared = sorted(
        node.name
        for path in APP.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(a.arg == "prefilter_sink" for a in [*node.args.args, *node.args.kwonlyargs])
    )
    assert declared == ["_process_stock", "_process_symbol"]
