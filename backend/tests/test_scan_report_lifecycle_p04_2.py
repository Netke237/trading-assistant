"""Typed projection extension (#1193 / P04.2 Part A), plan tests 1-4.

Plan: docs/search-profiles/redesign/P04-944-historical-reads-plan.md.
"""
import dataclasses
import json
from pathlib import Path

import pytest

from app.schemas import ScanResult
from app.services import scan_report_lifecycle as lc
from app.services import scan_reports

FIXTURES = Path(__file__).parent / "fixtures"
# Recorded from the code BEFORE #1193. Never regenerate it from the code under test.
PIN = FIXTURES / "scan_report_projection_pin_p04_2.json"


def _classic_card():
    from app.scoring.stock_scorer import score_stock
    from tests.test_alternatives import _MOCK_CANDLES

    return score_stock("UPS", "Bullish", "Position", bars=_MOCK_CANDLES, scoring_mode="options")


def _multi_factor_card():
    from app.scoring.trend_dispatch import score_stock

    fx = json.loads((FIXTURES / "trend_methods_p023.json").read_text(encoding="utf-8"))["strong_bullish"]
    return score_stock(
        "TEST", "Bullish", "Swing", fx["bars"], scoring_mode="stock",
        benchmark_candles=fx["market_bars"], sector_benchmark_candles=fx["sector_bars"],
        overrides={"trend_method": "multi_factor"}, horizon_preset="Swing",
        bars_timeframe="daily", allow_trial_multi_factor=True,
    )


def _ups_scan():
    fixture = json.loads((FIXTURES / "ups_display_parity.json").read_text(encoding="utf-8"))
    scan = ScanResult.model_validate(fixture["scan"])
    scan.candidates = [c for c in scan.candidates if c.symbol == "UPS"]
    return scan


# ── 1. evaluated_at ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("value", [
    "2026-07-01T12:00:00+00:00", "2026-07-01T12:00:00Z", "2026-07-01T12:00:00.1+00:00",
    "2026-07-01T12:00:00.123456Z", "2026-07-01",
])
@pytest.mark.parametrize("path", ["", "result"])
def test_evaluated_at_keeps_a_utc_timestamp_or_iso_date(value, path):
    unavailable = []
    assert lc.project({"evaluated_at": value}, path=path, unavailable=unavailable) == {
        "evaluated_at": value}
    assert unavailable == []


@pytest.mark.parametrize("value", [
    "2026-07-01T12:00:00", "2026-07-01T12:00:00+02:00", "2026-07-01T12:00:00-00:00",
    "2026-02-30", "2026-02-30T12:00:00Z", "2026-07-01T24:01:00Z", "2026-07-01T12:00:00Z later",
    "2026-07-01 ", "2026-07-01T12:00:00.1234567Z", "2026-07-01T12:00:00.000000+00:00 padding",
    "20260701", "soon", "",
])
def test_evaluated_at_refuses_any_other_text(value):
    unavailable = []
    assert lc.project({"evaluated_at": value}, unavailable=unavailable) == {
        "evaluated_at_unavailable": True}
    assert unavailable == [".evaluated_at"]
    assert lc.project({"evaluated_at": value}, path="result") == {
        "evaluated_at": "", "evaluated_at_unavailable": True}


@pytest.mark.parametrize("value", [None, True, 20260701, 1.5, {"day": "2026-07-01"}, ["2026-07-01"]])
def test_evaluated_at_refuses_a_non_string(value):
    assert lc.project({"evaluated_at": value}, path="result") == {"evaluated_at_unavailable": True}


@pytest.mark.parametrize("make_card", [_classic_card, _multi_factor_card])
def test_a_scored_card_projects_with_its_evaluated_at(make_card):
    card = make_card()
    saved = lc.persisted_result({"candidates": [card]})
    explanation = saved["candidates"][0]["explanation"]
    assert explanation["evaluated_at"] == card.explanation["evaluated_at"]
    assert "evaluated_at_unavailable" not in explanation
    assert not [p for p in saved["fields_unavailable"] if p.endswith("evaluated_at")]


# ── 4. Legacy byte pin ───────────────────────────────────────────────────────

def _request(body):
    unavailable = []
    return {"projected": lc.project(body, path="request", unavailable=unavailable),
            "fields_unavailable": unavailable}


def _legacy_outputs() -> dict:
    from app.fixtures.tradecards import MOCK_CANDIDATE_CARDS
    from tests.test_horizon_settings_contract import _options_body, _stock_body, _wire

    wire = _wire("SemiAnnual")
    mock_scan = ScanResult(scan_id="REC-20261216-0A1B2C3D", timestamp="2026-12-16T15:00:00+00:00",
                           candidates=MOCK_CANDIDATE_CARDS, rejected=[])
    return {
        "ups_classic_scan": lc.persisted_result(_ups_scan(), mode="options"),
        "ups_classic_card": lc.persisted_result({"candidates": [_classic_card()]}),
        "mock_candidate_cards": lc.persisted_result(mock_scan, mode="options"),
        "multi_factor_card": lc.persisted_result({"candidates": [_multi_factor_card()]}),
        "pre_p02_options_request": _request(_options_body(wire, block=False)),
        "pre_p02_stocks_request": _request(_stock_body(wire, block=False)),
        "p02_1_options_request": _request(_options_body(wire)),
        "p02_1_stocks_request": _request(_stock_body(wire)),
        # The typed fields that stay dropped (owner decision 4).
        "dropped_fields": lc.persisted_result({
            "wire_name": "trend", "cell_grant": "grant", "contract_id": "UPS-1",
            "company": "United Parcel Service",
            "cell_verdict": {"state": "adopted", "adopted_at": "2026-07-01T00:00:00Z"},
            "detail": {"candle": "hammer", "event": "dividend", "note": "x", "reason": "x"},
        }),
    }


def _without_evaluated_at(value):
    """The one allowed difference from the pre-change output: every
    ``evaluated_at`` value, marker and refusal path is taken out of both sides."""
    if isinstance(value, dict):
        return {k: _without_evaluated_at(v) for k, v in value.items()
                if k not in ("evaluated_at", "evaluated_at_unavailable")}
    if isinstance(value, list):
        return [_without_evaluated_at(v) for v in value
                if not (isinstance(v, str) and v.endswith(".evaluated_at"))]
    return value


def test_legacy_projection_is_byte_identical_except_evaluated_at():
    pin = json.loads(PIN.read_text(encoding="utf-8"))
    actual = _legacy_outputs()
    assert list(actual) == list(pin)
    for name in pin:
        assert (json.dumps(_without_evaluated_at(actual[name]))
                == json.dumps(_without_evaluated_at(pin[name]))), name


def test_dropped_typed_fields_stay_dropped():
    saved = _legacy_outputs()["dropped_fields"]
    assert sorted(saved["fields_unavailable"]) == sorted([
        "result.wire_name", "result.cell_grant", "result.contract_id", "result.company",
        "result.cell_verdict.state", "result.cell_verdict.adopted_at", "result.detail.candle",
        "result.detail.event", "result.detail.note", "result.detail.reason",
    ])


# ── 2. Prefilter projector, golden ───────────────────────────────────────────

def _record(evidence, *, checkpoint="status_gate", symbol="AAA"):
    return {"symbol": symbol, "instrument": evidence.instrument, "checkpoint": checkpoint,
            "classic_rejected": evidence.classic_reject_cause is not None,
            "evidence": evidence.to_dict()}


def _golden_records() -> list[dict]:
    from app.scoring import prefilter_evidence as pe
    from tests import test_prefilter_evidence as p
    from tests.test_setup_assessment import assess, flat

    elevated = dataclasses.replace(p.developing_setup(), risk="Elevated")
    cards = [
        p.make_card(), p.complete_card(), p.complete_card(alignment="Conflicting"),
        p.make_card(alignment="Emerging"), p.make_card(alignment=None),
        p._zero_trigger_reject(), p._zero_trigger_reject(caps=(("regime", "REJECT"),)),
        p.make_card(absent=("trigger",)), p.make_card(unmeasured=("trigger", "vol")),
        p.make_card(raws={"trend": float("inf")}, weights={"vol": float("nan")},
                    score=float("nan")),
        p.make_card(weights={name: 0 for name in p.WEIGHTS}),
        p.make_card(weights={"pullback": -1}),
        p.make_card(details={"event": {"reason": "insufficient_data"},
                             "vol": {"scored": False}, "trigger": {}}),
        p.make_card(raws={"pullback": None}, statuses={"pullback": "REJECT"}),
    ]
    setups = [None, p.early_setup(), p.developing_setup(), p.straight_rise(),
              p.breached_setup(), p.broken_setup(), assess(flat(40)), elevated]
    causes = [None, "trend_unmeasured", "veto", "veto_unknown", "composite_total", "min_score"]
    records = []
    for i, card in enumerate(cards):
        for j, setup in enumerate(setups):
            records.append(_record(p.build(
                card, setup, instrument=("options", "stocks")[(i + j) % 2],
                classic_reject_cause=causes[(i + j) % len(causes)],
                bar_count=(60, 30)[j % 2],
            ), checkpoint=("pre_screen", "score_gate", "status_gate")[(i + j) % 3]))
    records.append(_record(p.build(
        p.complete_card(), p.developing_setup(), router_vetoes=("earnings", "regime_headwind"),
        unknown_vetoes=("confidence",))))
    no_caps = p.make_card()
    no_caps.explanation = None
    records.append(_record(p.build(no_caps, p.early_setup())))
    # The routers' own helper, including a preset with no daily pullback feed.
    for preset in ("Position", "Swing", "Intraday", "Annual"):
        pe.retain_prefilter_evidence(
            records, checkpoint="score_gate", symbol="BRK.B", instrument="options",
            card=p.make_card(), bars=[], benchmark_bars=None, direction="Bearish",
            horizon_preset=preset)
    return records


def test_prefilter_records_survive_the_projector_unchanged():
    records = _golden_records()
    evidence = [r["evidence"] for r in records]
    assert {e["stage"] for e in evidence} == {
        None, "Early", "Developing", "Confirmed", "Invalidated"}
    assert {e["list_outcome"] for e in evidence} == {
        "confirmed", "early", "recovery_watch", "diagnostic"}
    assert {"zero", "missing", "partial", "complete"} == {e["trigger_state"] for e in evidence}
    assert any(e["non_finite_fields"] for e in evidence)
    assert any((e["stage_reason"] or "").startswith("pullback_timeframe_not_supplied:")
               for e in evidence)
    for record in records:
        projected = lc.project_prefilter_record(record)
        assert projected == record
        scan_reports._encode(projected)


# ── 3. Prefilter projector, refusals ─────────────────────────────────────────

def _base_record():
    from tests import test_prefilter_evidence as p

    return _record(p.build(p.make_card(), p.early_setup()))


def _at(record, path):
    *parents, key = path.split(".")
    for part in parents:
        record = record[part]
    return record, key


@pytest.mark.parametrize("path,value", [
    ("instrument", "futures"), ("checkpoint", "later"), ("classic_rejected", 1),
    ("evidence.instrument", "futures"), ("evidence.direction", "Sideways"),
    ("evidence.horizon_preset", "Decade"), ("evidence.bar_count", True),
    ("evidence.components.trend.raw", "90"), ("evidence.components.trend.weight", float("inf")),
    ("evidence.components.trend.available", "yes"),
    ("evidence.components.trend.reason", "free text"),
    ("evidence.early_quality", False), ("evidence.early_quality_reason", "missing_input:trigger"),
    ("evidence.trigger_state", "almost"), ("evidence.trigger_reason", "free text"),
    ("evidence.vetoes", ["earnings", "free text"]), ("evidence.unknown_vetoes", "confidence"),
    ("evidence.alignment", "Sideways"), ("evidence.primary_thesis_intact", "yes"),
    ("evidence.stage", "Late"), ("evidence.stage_reason", "pullback_timeframe_not_supplied:2h"),
    ("evidence.checks.structure.result", "maybe"), ("evidence.checks.structure.operand", "rising"),
    ("evidence.checks.primary_support.operand", "yes"),
    ("evidence.checks.trend_strength.operand", "strong"),
    ("evidence.checks.pullback_health.operand", "GOOD"),
    ("evidence.checks.quality.operand", float("nan")), ("evidence.checks.risk.operand", "Huge"),
    ("evidence.checks.no_veto.operand", [{"name": "x"}]),
    ("evidence.confirmed_checks.alignment.operand", "Sideways"),
    ("evidence.list_outcome", "best"), ("evidence.outcome_reasons", ["veto:free text"]),
    ("evidence.pass_blocked", 0), ("evidence.pass_block_reasons", ["free text"]),
    ("evidence.contract_stage", "evaluated"), ("evidence.classic_status", "PENDING"),
    ("evidence.classic_score", "60"), ("evidence.classic_reject_cause", "other"),
    ("evidence.evidence_version", "prefilter-trial-1 extra"),
    ("evidence.non_finite_fields", ["bad path"]),
    ("evidence.non_finite_fields", ["classic_score"] * 65),
    ("evidence.components", "free text"), ("evidence", "free text"),
])
def test_prefilter_projector_refuses_a_value_outside_its_domain(path, value):
    record = _base_record()
    parent, key = _at(record, path)
    parent[key] = value
    projected = lc.project_prefilter_record(record)
    parent, key = _at(projected, path)
    assert parent[key + "_unavailable"] is True
    assert key not in parent
    assert projected["fields_unavailable"] == [path]


def test_prefilter_projector_keeps_an_older_trial_version():
    record = _base_record()
    record["evidence"]["evidence_version"] = "prefilter-trial-0"
    assert lc.project_prefilter_record(record) == record


@pytest.mark.parametrize("path", [
    "classic_rejected", "evidence", "evidence.stage", "evidence.components.vol",
    "evidence.components.vol.raw", "evidence.checks.risk.result", "evidence.non_finite_fields",
])
def test_prefilter_projector_marks_a_missing_key(path):
    record = _base_record()
    parent, key = _at(record, path)
    del parent[key]
    projected = lc.project_prefilter_record(record)
    parent, key = _at(projected, path)
    assert (parent[key], parent[key + "_unavailable"]) == (None, True)
    assert projected["fields_unavailable"] == [path]


def test_prefilter_projector_drops_unknown_keys_and_never_emits_free_text():
    record = _base_record()
    record["note"] = "FREE TEXT"
    record["evidence"]["api_key"] = "SECRET VALUE"
    record["evidence"]["components"]["extra"] = {"raw": 1}
    projected = lc.project_prefilter_record(record)
    assert projected["fields_unavailable"] == [
        "evidence.components.extra", "evidence.[unavailable_field]", "note"]
    text = json.dumps(projected)
    assert "FREE TEXT" not in text and "SECRET VALUE" not in text and "api_key" not in text


def test_prefilter_projector_keeps_the_setup_vocabulary_to_itself():
    record = _base_record()
    assert record["evidence"]["checks"]["structure"]["operand"] == "Intact"
    projected = lc.project_prefilter_record(record)
    assert projected["evidence"]["checks"]["structure"]["operand"] == "Intact"
    assert lc.project({"structural_state": "Intact"}) == {"structural_state_unavailable": True}


@pytest.mark.parametrize("record", [
    None, "free text", {}, {"symbol": "lower"}, {"symbol": "AAA BBB"}, {"symbol": 5},
])
def test_prefilter_projector_returns_none_without_a_ticker(record):
    assert lc.project_prefilter_record(record) is None


def test_prefilter_failure_record_says_evidence_failed_without_an_error_key():
    from app.scoring import prefilter_evidence as pe
    from tests import test_prefilter_evidence as p

    sink: list = []
    pe.retain_prefilter_evidence(
        sink, checkpoint="score_gate", symbol="AAA", instrument="stocks", card=p.make_card(),
        bars=[], benchmark_bars=None, direction="Bullish", horizon_preset="NoSuchPreset")
    projected = lc.project_prefilter_record(sink[0])
    assert projected == {"symbol": "AAA", "instrument": "stocks", "checkpoint": "score_gate",
                         "evidence_failed": True}
    scan_reports._encode(projected)


def test_prefilter_projector_never_repeats_another_error_text():
    projected = lc.project_prefilter_record({
        "symbol": "AAA", "instrument": "stocks", "checkpoint": "score_gate",
        "error": "Traceback: password=hunter2"})
    assert "error" not in projected and "evidence_failed" not in projected
    assert projected["evidence_unavailable"] is True
    assert "hunter2" not in json.dumps(projected)
