"""Trigger-independent pre-filter evidence (#1167 / P03.2 ticket T2), on
hand-built cards and real ``assess_setup`` readings from synthetic bars.

Plan: docs/search-profiles/redesign/P03-942-prefilter-evidence-plan.md Part 2.
"""
import dataclasses
import json
import math

import pytest

from app.scoring import prefilter_evidence as pe
from app.scoring.stock_scorer import RuleResult, StockScoreCard
from tests.test_setup_assessment import BASE, assess, flat, mirror, run, series

WEIGHTS = {"trend": 30, "pullback": 20, "trigger": 25, "event": 15, "vol": 10}
RAWS = {"trend": 90, "pullback": 80, "trigger": 40, "event": 70, "vol": 60}

ZERO_TRIGGER = {"momentum_count": 0, "candle": "none"}
SOME_TRIGGER = {"momentum_count": 1, "candle": "none"}


def make_card(
    *, raws=None, weights=None, details=None, statuses=None, unmeasured=(), absent=(),
    caps=(), status="CAUTION", score=60, raw_status=None, alignment="Fully aligned",
    direction="Bullish",
):
    raws = {**RAWS, **(raws or {})}
    details = {
        "trend": {"method": "multi_factor", "alignment": alignment},
        "trigger": dict(SOME_TRIGGER),
        **(details or {}),
    }
    statuses = {"trigger": "CAUTION", **(statuses or {})}
    rules = [
        RuleResult(
            name, statuses.get(name, "PASS"), raws[name], details.get(name, {}),
            measured=name not in unmeasured,
        )
        for name in RAWS
        if name not in absent
    ]
    explanation = {
        "weights": {**WEIGHTS, **(weights or {})},
        "caps": [{"name": n, "status": s} for n, s in caps],
        "raw_status": raw_status or status,
    }
    return StockScoreCard("AAA", direction, "Swing", score, status, rules,
                          explanation=explanation)


def complete_card(**kwargs):
    kwargs.setdefault("statuses", {"trigger": "PASS"})
    return make_card(**kwargs)


def build(card, setup, **kwargs):
    params = dict(bar_count=60, direction="Bullish", horizon_preset="Position",
                  instrument="stocks")
    params.update(kwargs)
    return pe.build_prefilter_evidence(card, setup, **params)


# Real setup readings (Swing tolerances; see test_setup_assessment's BASE).
def early_setup():
    """A dip below the peak bar's low with no qualifying recovery yet."""
    return assess(series(BASE))


def developing_setup():
    return assess(series(BASE, {"close": 112, "volume": 2000}))


def straight_rise():
    return assess(series(BASE, {"close": 120, "volume": 2000}))


def breached_setup():
    return assess(series(BASE, {"close": 96}))


def broken_setup():
    return assess(series(BASE, {"close": 96}, {"close": 95}))


def test_fixtures_are_what_their_names_say():
    early, developing, rise = early_setup(), developing_setup(), straight_rise()
    assert (early.correction, early.recovery_qualified, early.risk) == (True, False, "Low")
    assert (developing.correction, developing.recovery_qualified) == (True, True)
    assert developing.risk in ("Low", "Moderate")
    assert (rise.correction, rise.recovery_qualified) == (False, True)
    assert (breached_setup().structural_state, breached_setup().risk) == ("Breached", "Elevated")
    assert (broken_setup().structural_state, broken_setup().setup_ended) == ("Broken", True)


# ── 1-2. Early quality ───────────────────────────────────────────────────────

def test_early_quality_matches_the_rules_example():
    evidence = build(make_card(), early_setup())
    assert evidence.early_quality == 5950 / 75
    assert evidence.early_quality_reason is None
    assert evidence.components["trend"] == {
        "raw": 90, "weight": 30, "available": True, "reason": None,
    }


def test_early_quality_excludes_trigger():
    low = build(make_card(raws={"trigger": 0}), early_setup())
    high = build(make_card(raws={"trigger": 100}), early_setup())
    assert low.early_quality == high.early_quality == 5950 / 75
    assert high.components["trigger"]["raw"] == 100


# ── 3-4. Missing inputs and weights ──────────────────────────────────────────

@pytest.mark.parametrize("name", ["trend", "pullback", "event", "vol"])
@pytest.mark.parametrize(
    "broken",
    [
        lambda n: {"absent": (n,)},
        lambda n: {"unmeasured": (n,)},
        lambda n: {"raws": {n: None}},
        lambda n: {"raws": {n: float("nan")}},
        lambda n: {"details": {n: {"reason": "insufficient_data"}}},
        lambda n: {"details": {n: {"reason": "insufficient_volume_data"}}},
        lambda n: {"details": {n: {"reason": "no_iv_data"}}},
        lambda n: {"details": {n: {"reason": "no_benchmark_data"}}},
    ],
    ids=["absent", "unmeasured", "none", "nan", "data", "volume", "iv", "benchmark"],
)
def test_missing_input_gives_unavailable_quality(name, broken):
    evidence = build(make_card(**broken(name)), early_setup())
    assert evidence.early_quality is None  # never renormalised over the rest
    assert evidence.early_quality_reason == f"missing_input:{name}"
    assert evidence.components[name]["available"] is False
    assert evidence.components[name]["reason"]
    assert evidence.checks["quality"]["result"] == "unknown"
    assert evidence.list_outcome == "diagnostic"


def test_unscored_vol_is_missing():
    card = make_card(raws={"vol": 90}, details={"vol": {"scored": False, "iv_rank": None}})
    evidence = build(card, early_setup())
    assert evidence.components["vol"]["available"] is False
    assert evidence.early_quality_reason == "missing_input:vol"


def test_zero_weight_component_is_present_not_missing():
    evidence = build(make_card(weights={"event": 0}), early_setup())
    assert evidence.components["event"]["available"] is True
    assert evidence.early_quality == (30 * 90 + 20 * 80 + 10 * 60) / 60


def test_zero_denominator_is_unavailable():
    zero = {name: 0 for name in WEIGHTS}
    evidence = build(make_card(weights=zero), early_setup())
    assert (evidence.early_quality, evidence.early_quality_reason) == (None, "zero_denominator")


@pytest.mark.parametrize("weight", [-1, float("nan"), float("inf"), None])
def test_negative_or_nan_weight_is_unavailable(weight):
    evidence = build(make_card(weights={"pullback": weight}), early_setup())
    assert (evidence.early_quality, evidence.early_quality_reason) == (
        None, "invalid_weight:pullback")


def test_a_malformed_card_never_raises_and_never_qualifies():
    card = StockScoreCard("AAA", "Bullish", "Swing", 60, "CAUTION", rules=None,
                          explanation=None)
    evidence = build(card, early_setup())
    assert evidence.early_quality is None
    assert evidence.trigger_state == "missing"
    assert evidence.unknown_vetoes == ("card_caps",)
    assert evidence.list_outcome == "diagnostic"
    json.dumps(evidence.to_dict(), allow_nan=False)


# ── 5. Trigger state ─────────────────────────────────────────────────────────

def test_zero_trigger_differs_from_missing_trigger():
    zero = make_card(raws={"trigger": 0}, details={"trigger": dict(ZERO_TRIGGER)})
    assert build(zero, early_setup(), bar_count=60).trigger_state == "zero"
    assert build(zero, early_setup(), bar_count=35).trigger_state == "zero"
    assert build(zero, early_setup(), bar_count=34).trigger_state == "missing"
    assert build(zero, early_setup(), bar_count=30).trigger_state == "missing"
    assert build(make_card(absent=("trigger",)), early_setup()).trigger_state == "missing"
    assert build(make_card(unmeasured=("trigger",)), early_setup()).trigger_state == "missing"


@pytest.mark.parametrize(
    "detail,status,state",
    [
        ({"momentum_count": 1, "candle": "none"}, "CAUTION", "partial"),
        ({"momentum_count": 0, "candle": "hammer"}, "REJECT", "partial"),
        ({"momentum_count": 2, "candle": "none"}, "PASS", "complete"),
    ],
)
def test_partial_and_complete_trigger(detail, status, state):
    card = make_card(details={"trigger": detail}, statuses={"trigger": status})
    assert build(card, early_setup()).trigger_state == state


# ── 6. Vetoes ────────────────────────────────────────────────────────────────

def _zero_trigger_reject(**kwargs):
    return make_card(
        raws={"trigger": 0}, details={"trigger": dict(ZERO_TRIGGER), **kwargs.pop("details", {})},
        statuses={"trigger": "REJECT", **kwargs.pop("statuses", {})},
        status="REJECT", raw_status="REJECT", score=30, **kwargs,
    )


def test_composite_reject_is_not_a_veto():
    evidence = build(_zero_trigger_reject(), early_setup(),
                     classic_reject_cause="composite_total")
    assert evidence.vetoes == ()
    assert evidence.stage == "Early"
    assert {c["result"] for c in evidence.checks.values()} == {"pass"}
    assert evidence.list_outcome == "early"
    assert (evidence.classic_status, evidence.classic_score) == ("REJECT", 30)
    assert evidence.classic_reject_cause == "composite_total"


@pytest.mark.parametrize("name", ["fundamentals", "regime", "confidence", "trend_method_gate"])
def test_reject_caps_are_preserved_vetoes(name):
    caps = ((name, "REJECT"), ("pullback_timing", "CAUTION"))
    evidence = build(_zero_trigger_reject(caps=caps), early_setup())
    assert evidence.vetoes == (name,)
    assert evidence.checks["no_veto"]["result"] == "fail"
    assert evidence.list_outcome == "diagnostic"
    assert f"veto:{name}" in evidence.outcome_reasons


def test_dividend_event_reject_is_not_a_veto():
    card = _zero_trigger_reject(
        statuses={"event": "REJECT"},
        details={"event": {"event": "dividend", "days_to_event": 1}},
    )
    evidence = build(card, early_setup())
    assert evidence.vetoes == ()
    assert evidence.list_outcome == "early"


def test_router_vetoes_and_unknown_vetoes_block_early():
    vetoed = build(_zero_trigger_reject(caps=(("regime", "REJECT"),)), early_setup(),
                   router_vetoes=["regime_headwind", "regime"])
    assert vetoed.vetoes == ("regime", "regime_headwind")  # sorted, de-duplicated
    assert vetoed.list_outcome == "diagnostic"
    unknown = build(_zero_trigger_reject(), early_setup(), unknown_vetoes=["confidence"])
    assert (unknown.vetoes, unknown.unknown_vetoes) == ((), ("confidence",))
    assert unknown.checks["no_veto"]["result"] == "unknown"
    assert unknown.list_outcome == "diagnostic"
    assert "unknown_veto:confidence" in unknown.outcome_reasons


# ── Primary support ──────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "alignment,intact",
    [
        ("Fully aligned", True), ("Partially aligned", True), ("Conflicting", False),
        ("Countertrend", False), ("Opposite", False), ("Emerging", None),
        ("Indeterminate", None), ("Unavailable", None), (None, None),
    ],
)
def test_primary_support_comes_from_the_alignment_label(alignment, intact):
    assert build(make_card(alignment=alignment), early_setup()).primary_thesis_intact is intact


def test_another_trend_method_leaves_primary_support_unknown():
    card = make_card(details={"trend": {"method": "additive", "alignment": "Fully aligned"}})
    evidence = build(card, early_setup())
    assert (evidence.alignment, evidence.primary_thesis_intact) == (None, None)
    assert evidence.list_outcome == "diagnostic"
    assert "unknown:primary_support" in evidence.outcome_reasons


# ── 7. Stage ─────────────────────────────────────────────────────────────────

def test_stage_rules():
    assert build(complete_card(), broken_setup()).stage == "Invalidated"
    assert build(make_card(), early_setup()).stage == "Early"
    assert build(complete_card(), early_setup()).stage == "Early"  # correction, no recovery
    assert build(make_card(), developing_setup()).stage == "Developing"
    assert build(complete_card(), developing_setup()).stage == "Confirmed"
    assert build(complete_card(), straight_rise()).stage == "Confirmed"
    # A qualifying up-bar with no correction is not a recovery.
    assert build(make_card(), straight_rise()).stage == "Early"

    unavailable = build(complete_card(), assess(flat(40)))
    assert (unavailable.stage, unavailable.stage_reason) == (None, "no_confirmed_thesis")
    absent = build(complete_card(), None)
    assert (absent.stage, absent.stage_reason) == (None, "setup_not_computed")
    assert absent.list_outcome == "diagnostic"


# ── 8. List outcomes ─────────────────────────────────────────────────────────

def test_list_outcomes():
    assert build(complete_card(), developing_setup()).list_outcome == "confirmed"
    assert build(make_card(), early_setup()).list_outcome == "early"
    assert build(make_card(), developing_setup()).list_outcome == "early"
    assert build(make_card(), breached_setup()).list_outcome == "recovery_watch"

    severe = dataclasses.replace(early_setup(), risk="Severe")
    assert build(make_card(), severe).list_outcome == "diagnostic"
    assert build(complete_card(), broken_setup()).list_outcome == "diagnostic"
    vetoed = build(complete_card(caps=(("fundamentals", "REJECT"),)), developing_setup())
    assert vetoed.list_outcome == "diagnostic"
    unknown = build(make_card(alignment="Emerging"), breached_setup())
    assert unknown.list_outcome == "diagnostic"
    assert "unknown:primary_support" in unknown.outcome_reasons


def test_confirmed_with_conflicting_primary_is_diagnostic():
    evidence = build(complete_card(alignment="Conflicting"), developing_setup())
    assert evidence.stage == "Confirmed"
    assert evidence.confirmed_checks["alignment"]["result"] == "fail"
    assert evidence.list_outcome == "diagnostic"
    assert evidence.outcome_reasons == ("failed:alignment",)


# rules.md alignment table: only Fully / Partially aligned can be a Confirmed result.
_CEILINGS = [
    ("Fully aligned", "pass", None),
    ("Partially aligned", "pass", None),
    ("Conflicting", "fail", "conflicting_primary"),
    ("Countertrend", "fail", "primary_not_supporting"),
    ("Opposite", "fail", "primary_not_supporting"),
    ("Emerging", "unknown", "primary_unknown"),
    ("Indeterminate", "unknown", "primary_unknown"),
    ("Unavailable", "unknown", "primary_unknown"),
    (None, "unknown", "primary_unknown"),
    ("another_method", "unknown", "primary_unknown"),  # not a multi_factor trend
]


@pytest.mark.parametrize("direction", ["Bullish", "Bearish"])
@pytest.mark.parametrize("alignment,result,reason", _CEILINGS)
def test_confirmed_respects_the_alignment_ceiling(alignment, result, reason, direction):
    card_kwargs = {"alignment": alignment, "direction": direction}
    if alignment == "another_method":
        card_kwargs["details"] = {
            "trend": {"method": "additive", "alignment": "Fully aligned"}}
    bars = series(BASE, {"close": 112, "volume": 2000})
    if direction == "Bearish":
        bars = [mirror(b) for b in bars]
    # The developing setup of a supported thesis: only the card's alignment varies.
    evidence = build(complete_card(**card_kwargs), run(bars, direction), direction=direction)
    assert evidence.stage == "Confirmed"
    assert evidence.confirmed_checks["alignment"]["result"] == result
    if reason is None:
        assert (evidence.list_outcome, evidence.outcome_reasons) == ("confirmed", ())
        assert (evidence.pass_blocked, evidence.pass_block_reasons) == (False, ())
    else:
        assert evidence.list_outcome == "diagnostic"
        prefix = "failed" if result == "fail" else "unknown"
        assert evidence.outcome_reasons == (f"{prefix}:alignment",)
        assert (evidence.pass_blocked, evidence.pass_block_reasons) == (True, (reason,))


@pytest.mark.parametrize("direction", ["Bullish", "Bearish"])
@pytest.mark.parametrize("alignment", ["Emerging", "Countertrend", None])
def test_recovery_watch_is_for_unconfirmed_setups_only(alignment, direction):
    bars = series(BASE, {"close": 112, "volume": 2000})
    if direction == "Bearish":
        bars = [mirror(b) for b in bars]
    setup = dataclasses.replace(run(bars, direction), risk="Elevated")
    card = complete_card(alignment=alignment, direction=direction)
    evidence = build(card, setup, direction=direction)
    assert evidence.stage == "Confirmed"
    assert evidence.list_outcome == "diagnostic"
    assert evidence.pass_blocked is True


@pytest.mark.parametrize(
    "card_kwargs",
    [{"unmeasured": ("vol",)}, {"raws": {"trend": 58, "pullback": 58, "event": 58, "vol": 58}}],
    ids=["quality_none", "quality_58"],
)
def test_confirmed_is_not_judged_by_early_checks(card_kwargs):
    setup = dataclasses.replace(developing_setup(), risk="Elevated")
    evidence = build(complete_card(**card_kwargs), setup)
    assert evidence.stage == "Confirmed"
    assert evidence.checks["quality"]["result"] != "pass"
    assert evidence.list_outcome == "confirmed"


@pytest.mark.parametrize(
    "card_kwargs,check,result",
    [
        ({"raws": {"trend": 49}}, "trend_strength", "fail"),
        ({"raws": {"trend": 50}}, "trend_strength", "pass"),
        ({"statuses": {"pullback": "REJECT"}}, "pullback_health", "fail"),
        ({"raws": {"trend": 60, "pullback": 60, "event": 60, "vol": 60}}, "quality", "pass"),
        ({"raws": {"trend": 59, "pullback": 59, "event": 59, "vol": 59}}, "quality", "fail"),
    ],
)
def test_early_check_thresholds(card_kwargs, check, result):
    evidence = build(make_card(**card_kwargs), early_setup())
    assert evidence.checks[check]["result"] == result
    assert (evidence.list_outcome == "early") is (result == "pass")


# ── 9. Enhanced PASS block ───────────────────────────────────────────────────

def test_confirmed_stock_is_not_blocked():
    evidence = build(complete_card(), developing_setup())
    assert evidence.pass_blocked is False
    assert evidence.pass_block_reasons == ()
    assert evidence.contract_stage is None


def test_enhanced_pass_is_blocked():
    unconfirmed = build(make_card(), early_setup())
    assert (unconfirmed.pass_blocked, unconfirmed.pass_block_reasons) == (True, ("unconfirmed",))

    conflicting = build(complete_card(alignment="Conflicting"), developing_setup())
    assert conflicting.pass_blocked is True
    assert conflicting.pass_block_reasons == ("conflicting_primary",)

    options = build(complete_card(), developing_setup(), instrument="options")
    assert options.list_outcome == "confirmed"
    assert options.contract_stage == "not_evaluated"
    assert (options.pass_blocked, options.pass_block_reasons) == (
        True, ("no_eligible_contract_evaluated",))

    vetoed = build(complete_card(), developing_setup(), router_vetoes=["earnings"],
                   unknown_vetoes=["confidence"])
    assert vetoed.pass_blocked is True
    assert vetoed.pass_block_reasons == ("veto:earnings", "unknown_veto:confidence")


# ── 10. Mirrored ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "extra,card_factory",
    [
        ((), make_card),
        (({"close": 112, "volume": 2000},), make_card),
        (({"close": 112, "volume": 2000},), complete_card),
        (({"close": 96},), make_card),
        (({"close": 96}, {"close": 95}), make_card),
    ],
)
def test_mirrored_bearish_gives_the_same_outcomes(extra, card_factory):
    bars = series(BASE, *extra)
    bull = build(card_factory(), run(bars, "Bullish"))
    bear = build(card_factory(direction="Bearish"),
                 run([mirror(b) for b in bars], "Bearish"), direction="Bearish")
    assert bear.to_dict() == {**bull.to_dict(), "direction": "Bearish"}


# ── 11. JSON ─────────────────────────────────────────────────────────────────

def test_to_dict_is_json_safe():
    card = make_card(raws={"trend": float("inf")}, weights={"vol": float("nan")},
                     score=float("nan"), caps=(("regime", "REJECT"),))
    evidence = build(card, early_setup(), router_vetoes=["earnings"])
    result = evidence.to_dict()
    json.dumps(result, allow_nan=False)
    assert result["evidence_version"] == "prefilter-trial-1"
    assert result["vetoes"] == ["earnings", "regime"]
    assert result["components"]["trend"] == {
        "raw": None, "weight": 30, "available": False, "reason": "non_finite_score",
    }
    assert result["classic_score"] is None
    assert result["components"]["vol"]["weight"] is None
    assert result["non_finite_fields"] == ["classic_score", "components.vol.weight"]
    assert not math.isnan(result["components"]["pullback"]["raw"])


@pytest.mark.parametrize(
    "kwargs", [{"direction": "Sideways"}, {"horizon_preset": "Weekly"}, {"horizon_preset": None}]
)
def test_unknown_direction_or_preset_raises(kwargs):
    with pytest.raises(ValueError):
        build(make_card(), early_setup(), **kwargs)


# ── Classic reject cause and failure logging ─────────────────────────────────

@pytest.mark.parametrize(
    "card_kwargs,unmeasured,cause",
    [
        ({"status": "REJECT"}, True, "trend_unmeasured"),
        ({"status": "CAUTION"}, True, "trend_unmeasured"),
        ({"status": "REJECT", "caps": (("regime", "REJECT"),)}, False, "veto"),
        ({"status": "REJECT", "caps": (("regime", "CAUTION"),)}, False, "composite_total"),
        ({"status": "CAUTION", "caps": (("regime", "REJECT"),)}, False, None),
    ],
)
def test_classic_reject_cause_for(card_kwargs, unmeasured, cause):
    card = make_card(**card_kwargs)
    assert pe.classic_reject_cause_for(card, trend_unmeasured=unmeasured) == cause


@pytest.mark.parametrize("explanation", [None, {}, {"caps": "x"}, {"caps": ["x"]}])
def test_unreadable_caps_on_a_reject_are_an_unknown_veto(explanation):
    card = make_card(status="REJECT")
    card.explanation = explanation
    assert pe.classic_reject_cause_for(card, trend_unmeasured=False) == "veto_unknown"


def test_a_retention_failure_is_logged(caplog):
    sink: list = []
    pe.retain_prefilter_evidence(
        sink, checkpoint="score_gate", symbol="AAA", instrument="stocks",
        card=make_card(), bars=[], benchmark_bars=None, direction="Bullish",
        horizon_preset="NoSuchPreset",
    )
    assert sink == [{"symbol": "AAA", "instrument": "stocks",
                     "checkpoint": "score_gate", "error": "evidence_failed"}]
    [record] = [r for r in caplog.records if r.name == pe.__name__]
    assert record.levelname == "WARNING"
    assert "AAA" in record.getMessage() and "score_gate" in record.getMessage()
