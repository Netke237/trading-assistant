"""Trigger-independent evidence on a scored card, retained before a router's
trigger-dependent rejection (#1167 / P03.2).

Plan: docs/search-profiles/redesign/P03-942-prefilter-evidence-plan.md.
``build_prefilter_evidence`` is pure. The evidence is sandboxed until P04: it
is not persisted or returned by any endpoint, no production caller passes a
sink, and nothing in it changes a Classic score, status or routing decision.
All thresholds are trial values, uncalibrated.
"""
from __future__ import annotations

import logging
import math
from dataclasses import asdict, dataclass, replace
from numbers import Real

from app.scoring.setup_assessment import BREAK_TOLERANCE_ATR, SetupAssessment, assess_setup
from app.scoring.trend_methods import load_trend_methods_config

logger = logging.getLogger(__name__)

EVIDENCE_VERSION = "prefilter-trial-1"
TRIGGER_MIN_BARS = 35  # MACD 26 + signal 9: below it every signal reads false
EARLY_MIN_TREND = 50
EARLY_MIN_QUALITY = 60
COMPONENTS = ("trend", "pullback", "trigger", "event", "vol")
QUALITY_COMPONENTS = ("trend", "pullback", "event", "vol")  # trigger excluded
EARLY_RISKS = ("Low", "Moderate")
EARLY_STATES = ("Intact", "Under Pressure")
# The scorer's "nothing to measure" reasons: the score beside them is a placeholder.
PLACEHOLDER_REASONS = (
    "insufficient_data", "insufficient_volume_data", "no_iv_data", "no_benchmark_data",
)
_INTACT_ALIGNMENTS = ("Fully aligned", "Partially aligned")
_ADVERSE_ALIGNMENTS = ("Conflicting", "Countertrend", "Opposite")


@dataclass(frozen=True)
class PrefilterEvidence:
    instrument: str
    direction: str
    horizon_preset: str
    bar_count: int
    components: dict
    early_quality: float | None
    early_quality_reason: str | None
    trigger_state: str  # missing | zero | partial | complete
    trigger_reason: str | None
    vetoes: tuple[str, ...]
    unknown_vetoes: tuple[str, ...]
    alignment: str | None
    primary_thesis_intact: bool | None
    stage: str | None  # Early | Developing | Confirmed | Invalidated
    stage_reason: str | None
    checks: dict  # Early / Developing eligibility
    confirmed_checks: dict
    list_outcome: str  # confirmed | early | recovery_watch | diagnostic
    outcome_reasons: tuple[str, ...]
    pass_blocked: bool  # whether an Enhanced PASS would be blocked
    pass_block_reasons: tuple[str, ...]
    contract_stage: str | None
    classic_status: str | None
    classic_score: float | None
    classic_reject_cause: str | None
    evidence_version: str = EVIDENCE_VERSION

    def to_dict(self) -> dict:
        """JSON-safe copy; a non-finite number becomes None and is named in
        ``non_finite_fields``."""
        non_finite: list[str] = []

        def clean(value, path: str):
            if isinstance(value, dict):
                return {k: clean(v, f"{path}.{k}" if path else k) for k, v in value.items()}
            if isinstance(value, (list, tuple)):
                return [clean(v, f"{path}.{i}") for i, v in enumerate(value)]
            if isinstance(value, float) and not math.isfinite(value):
                non_finite.append(path)
                return None
            return value

        result = clean(asdict(self), "")
        result["non_finite_fields"] = sorted(non_finite)
        return result


def _is_finite(value) -> bool:
    return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)


def _rules(card) -> dict:
    rules = getattr(card, "rules", None)
    if not isinstance(rules, (list, tuple)):
        return {}
    return {getattr(r, "name", None): r for r in rules}


def _detail(rule) -> dict:
    detail = getattr(rule, "detail", None)
    return detail if isinstance(detail, dict) else {}


def _explanation(card) -> dict:
    explanation = getattr(card, "explanation", None)
    return explanation if isinstance(explanation, dict) else {}


def reject_cap_names(card) -> tuple[str, ...] | None:
    """Names of the card's REJECT caps, or None when its caps cannot be read."""
    caps = _explanation(card).get("caps")
    if not isinstance(caps, (list, tuple)) or not all(isinstance(c, dict) for c in caps):
        return None
    return tuple(str(c.get("name")) for c in caps if c.get("status") == "REJECT")


def classic_reject_cause_for(card, *, trend_unmeasured: bool) -> str | None:
    """The Classic cause both routers share: an unmeasured trend, else why the
    card is a REJECT, else None. The caller judges ``trend_unmeasured``."""
    if trend_unmeasured:
        return "trend_unmeasured"
    if card.status != "REJECT":
        return None
    caps = reject_cap_names(card)
    if caps is None:
        return "veto_unknown"
    return "veto" if caps else "composite_total"


def _reading(rule, weight) -> dict:
    score = getattr(rule, "score", None)
    detail = _detail(rule)
    if rule is None:
        reason = "rule_absent"
    elif not getattr(rule, "measured", True):
        reason = "not_measured"
    elif detail.get("reason") in PLACEHOLDER_REASONS:
        reason = detail["reason"]
    elif detail.get("scored") is False:
        reason = "unscored"
    elif score is None:
        reason = "no_score"
    elif not _is_finite(score):
        reason = "non_finite_score"
    else:
        reason = None
    return {
        "raw": score if _is_finite(score) else None,
        "weight": weight,
        "available": reason is None,
        "reason": reason,
    }


def _early_quality(components: dict) -> tuple[float | None, str | None]:
    """Weighted mean without the trigger; missing evidence is never renormalised away."""
    for name in QUALITY_COMPONENTS:
        if not components[name]["available"]:
            return None, f"missing_input:{name}"
    for name in QUALITY_COMPONENTS:
        weight = components[name]["weight"]
        if not _is_finite(weight) or weight < 0:
            return None, f"invalid_weight:{name}"
    total = sum(components[n]["weight"] for n in QUALITY_COMPONENTS)
    if total <= 0:
        return None, "zero_denominator"
    quality = sum(
        components[n]["weight"] * components[n]["raw"] for n in QUALITY_COMPONENTS
    ) / total
    if not math.isfinite(quality):
        return None, "non_finite_quality"
    return quality, None


def _trigger_state(rule, bar_count: int) -> tuple[str, str | None]:
    if rule is None:
        return "missing", "rule_absent"
    if not getattr(rule, "measured", True):
        return "missing", "not_measured"
    if bar_count < TRIGGER_MIN_BARS:
        return "missing", "insufficient_bars"
    detail = _detail(rule)
    if detail.get("momentum_count") == 0 and detail.get("candle") == "none":
        return "zero", None
    if getattr(rule, "status", None) == "PASS":
        return "complete", None
    if "momentum_count" not in detail or "candle" not in detail:
        return "missing", "malformed_detail"
    return "partial", None


def _primary_support(card) -> tuple[str | None, bool | None]:
    """(alignment label, primary thesis intact) from a multi_factor trend rule."""
    detail = _detail(_rules(card).get("trend"))
    label = detail.get("alignment")
    if detail.get("method") != "multi_factor" or not isinstance(label, str):
        return None, None
    if label in _INTACT_ALIGNMENTS:
        return label, True
    return label, False if label in _ADVERSE_ALIGNMENTS else None


def _stage(setup: SetupAssessment | None, trigger_state: str) -> tuple[str | None, str | None]:
    if setup is None:
        return None, "setup_not_computed"
    if setup.structural_state == "unavailable":
        return None, setup.reason
    if setup.setup_ended:
        return "Invalidated", None
    recovered = setup.correction is True and setup.recovery_qualified
    if trigger_state == "complete" and (setup.correction is False or recovered):
        return "Confirmed", None
    return ("Developing" if recovered else "Early"), None


def _check(passed: bool | None, operand) -> dict:
    result = "unknown" if passed is None else "pass" if passed else "fail"
    return {"result": result, "operand": operand}


def _no_veto(vetoes: tuple, unknown_vetoes: tuple) -> dict:
    passed = False if vetoes else None if unknown_vetoes else True
    return _check(passed, [*vetoes, *unknown_vetoes])


def _early_checks(
    rules: dict, components: dict, setup: SetupAssessment | None,
    thesis: bool | None, quality: float | None, no_veto: dict,
) -> dict:
    available = setup is not None and setup.structural_state != "unavailable"
    state = setup.structural_state if available else None
    risk = setup.risk if available else None
    trend = components["trend"]["raw"] if components["trend"]["available"] else None
    pullback = (
        getattr(rules.get("pullback"), "status", None)
        if components["pullback"]["available"] else None
    )
    return {
        "structure": _check(None if state is None else state in EARLY_STATES, state),
        "primary_support": _check(thesis, thesis),
        "trend_strength": _check(None if trend is None else trend >= EARLY_MIN_TREND, trend),
        "pullback_health": _check(None if pullback is None else pullback != "REJECT", pullback),
        "quality": _check(None if quality is None else quality >= EARLY_MIN_QUALITY, quality),
        "risk": _check(None if risk is None else risk in EARLY_RISKS, risk),
        "no_veto": no_veto,
    }


def _unmet(checks: dict) -> list[str]:
    return [
        f"{'failed' if c['result'] == 'fail' else 'unknown'}:{name}"
        for name, c in checks.items()
        if c["result"] != "pass"
    ]


def _veto_reasons(vetoes: tuple, unknown_vetoes: tuple) -> list[str]:
    return [f"veto:{v}" for v in vetoes] + [f"unknown_veto:{v}" for v in unknown_vetoes]


def _list_outcome(
    stage: str | None, stage_reason: str | None, setup: SetupAssessment | None,
    thesis: bool | None, checks: dict, confirmed_checks: dict,
    vetoes: tuple, unknown_vetoes: tuple,
) -> tuple[str, list[str]]:
    severe = setup is not None and setup.risk == "Severe"
    blocked = _veto_reasons(vetoes, unknown_vetoes)
    if stage == "Invalidated":
        blocked.append("invalidated")
    if severe:
        blocked.append("severe_risk")
    if blocked:
        return "diagnostic", blocked
    if stage is None:
        return "diagnostic", [stage_reason, *_unmet(checks)]
    if stage == "Confirmed":
        unmet = _unmet(confirmed_checks)
        return ("diagnostic", unmet) if unmet else ("confirmed", [])
    unmet = _unmet(checks)
    if not unmet:
        return "early", []
    if setup.risk == "Elevated" and setup.structural_state != "Broken" and thesis is True:
        return "recovery_watch", unmet
    return "diagnostic", unmet


def build_prefilter_evidence(
    card,
    setup: SetupAssessment | None,
    *,
    bar_count: int,
    direction: str,
    horizon_preset: str,
    instrument: str,
    router_vetoes=(),
    unknown_vetoes=(),
    classic_reject_cause: str | None = None,
) -> PrefilterEvidence:
    """Judge a scored card and its setup reading independently of the trigger."""
    if direction not in ("Bullish", "Bearish"):
        raise ValueError(f"unknown direction: {direction!r}")
    if horizon_preset not in BREAK_TOLERANCE_ATR:
        raise ValueError(f"unknown horizon_preset: {horizon_preset!r}")

    rules = _rules(card)
    weights = _explanation(card).get("weights")
    weights = weights if isinstance(weights, dict) else {}
    components = {name: _reading(rules.get(name), weights.get(name)) for name in COMPONENTS}
    quality, quality_reason = _early_quality(components)
    trigger_state, trigger_reason = _trigger_state(rules.get("trigger"), bar_count)

    caps = reject_cap_names(card)
    vetoes = tuple(sorted({*(caps or ()), *router_vetoes}))
    unknown = tuple(sorted({*unknown_vetoes, *(("card_caps",) if caps is None else ())}))
    alignment, thesis = _primary_support(card)
    stage, stage_reason = _stage(setup, trigger_state)

    no_veto = _no_veto(vetoes, unknown)
    checks = _early_checks(rules, components, setup, thesis, quality, no_veto)
    confirmed_checks = {
        "no_veto": no_veto,
        # rules.md alignment table: only Fully / Partially aligned may confirm.
        "alignment": _check(thesis, alignment),
    }
    outcome, outcome_reasons = _list_outcome(
        stage, stage_reason, setup, thesis, checks, confirmed_checks, vetoes, unknown
    )

    block = []
    if stage != "Confirmed":
        block.append("unconfirmed")
    if alignment == "Conflicting":
        block.append("conflicting_primary")
    elif stage == "Confirmed" and thesis is not True:
        block.append("primary_unknown" if thesis is None else "primary_not_supporting")
    block += _veto_reasons(vetoes, unknown)
    if not block and outcome != "confirmed":
        block += outcome_reasons
    contract_stage = None
    if instrument == "options":
        contract_stage = "not_evaluated"  # contract evaluation is P06
        block.append("no_eligible_contract_evaluated")

    return PrefilterEvidence(
        instrument=instrument,
        direction=direction,
        horizon_preset=horizon_preset,
        bar_count=bar_count,
        components=components,
        early_quality=quality,
        early_quality_reason=quality_reason,
        trigger_state=trigger_state,
        trigger_reason=trigger_reason,
        vetoes=vetoes,
        unknown_vetoes=unknown,
        alignment=alignment,
        primary_thesis_intact=thesis,
        stage=stage,
        stage_reason=stage_reason,
        checks=checks,
        confirmed_checks=confirmed_checks,
        list_outcome=outcome,
        outcome_reasons=tuple(outcome_reasons),
        pass_blocked=bool(block),
        pass_block_reasons=tuple(block),
        contract_stage=contract_stage,
        classic_status=getattr(card, "status", None),
        classic_score=getattr(card, "score", None),
        classic_reject_cause=classic_reject_cause,
    )


def retain_prefilter_evidence(
    sink: list | None,
    *,
    checkpoint: str,
    symbol: str,
    instrument: str,
    card,
    bars: list[dict],
    benchmark_bars: list[dict] | None,
    direction: str,
    horizon_preset: str | None,
    router_vetoes=(),
    unknown_vetoes=(),
    classic_reject_cause: str | None = None,
) -> None:
    """Append one checkpoint record to ``sink``; never raises into a router.

    ``sink is None`` is the production path and does nothing.
    """
    if sink is None:
        return
    record = {"symbol": symbol, "instrument": instrument, "checkpoint": checkpoint}
    try:
        # A request with no holding preset is scored on its scoring horizon.
        preset = horizon_preset or card.horizon
        row = load_trend_methods_config()["horizons"][preset]
        setup = None
        timeframe = row["pullback_timeframe"]
        if timeframe == "daily":
            alignment, thesis = _primary_support(card)
            setup = assess_setup(
                bars,
                direction=direction,
                horizon_preset=preset,
                swing_left=row["swing_left"],
                swing_right=row["swing_right"],
                primary_thesis_intact=thesis,
                alignment=alignment,
                benchmark_bars=benchmark_bars,
            )
        evidence = build_prefilter_evidence(
            card,
            setup,
            bar_count=len(bars),
            direction=direction,
            horizon_preset=preset,
            instrument=instrument,
            router_vetoes=router_vetoes,
            unknown_vetoes=unknown_vetoes,
            classic_reject_cause=classic_reject_cause,
        )
        if timeframe != "daily":
            # No pullback feed but daily exists here: never judge the wrong timeframe.
            reason = f"pullback_timeframe_not_supplied:{timeframe}"
            evidence = replace(
                evidence,
                stage_reason=reason,
                outcome_reasons=tuple(
                    reason if r == "setup_not_computed" else r for r in evidence.outcome_reasons
                ),
            )
        sink.append({
            **record,
            "classic_rejected": classic_reject_cause is not None,
            "evidence": evidence.to_dict(),
        })
    except Exception as exc:
        logger.warning("prefilter evidence failed for %s at %s: %s", symbol, checkpoint, exc)
        sink.append({**record, "error": "evidence_failed"})
