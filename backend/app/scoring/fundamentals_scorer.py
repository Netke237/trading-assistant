"""Fundamental health scorer — pure function, no I/O."""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Optional

from app.data.edgar import FundamentalsSnapshot
from app.scoring.signal_confidence import _cfg as _load_yaml_cfg


# ---------------------------------------------------------------------------
# Output dataclass
# ---------------------------------------------------------------------------

@dataclass
class FundamentalHealth:
    # None = withheld: the filing does not carry enough data (never filled in).
    score: Optional[int]               # 0-100
    quality_label: Optional[str]       # "Strong" | "Neutral" | "Weak"
    risk_label: Optional[str]          # "Low" | "Medium" | "High"
    growth_score: Optional[int]        # 0-100
    quality_score: Optional[int]       # 0-100
    risk_score: Optional[int]          # 0-100
    safety_flags: list[str] = field(default_factory=list)
    detail: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _usable(value) -> bool:
    """A metric counts only when it is a finite number."""
    return value is not None and math.isfinite(value)


def _group_score(*scores: Optional[int]) -> Optional[int]:
    """Mean of the metric scores that exist; None when the group has none."""
    present = [s for s in scores if s is not None]
    return round(sum(present) / len(present)) if present else None


def _metric_score(
    value: Optional[float],
    strong: float,
    weak: float,
    invert: bool = False,
) -> Optional[int]:
    """Map a metric to 0-100 (None if unusable). invert=True means lower is better."""
    if not _usable(value):
        return None
    if invert:
        # For debt/share dilution: strong=low value, weak=high value
        if value <= strong:
            return 100
        if value >= weak:
            return 0
        return round(100 * (weak - value) / (weak - strong))
    else:
        if value >= strong:
            return 100
        if value <= weak:
            return 0
        return round(100 * (value - weak) / (strong - weak))


def _thr(cfg: dict, metric: str, key: str, default: float) -> float:
    """Threshold lookup: cfg['thresholds'][metric][key], falling back per-key to
    the scorer's historical hardcoded values (which match scoring_rules.yaml's
    fundamentals_gate.thresholds block). Tolerates a missing 'thresholds' block
    and missing per-metric keys, so partial/custom cfgs keep working. Malformed
    values fall back too, because a bad local YAML edit must not crash a scan."""
    thresholds = cfg.get("thresholds")
    metric_cfg = thresholds.get(metric) if isinstance(thresholds, Mapping) else None
    value = metric_cfg.get(key) if isinstance(metric_cfg, Mapping) else default
    if isinstance(value, bool):
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed if math.isfinite(parsed) else default


def _threshold_pair(
    cfg: dict,
    metric: str,
    strong_default: float,
    weak_default: float,
    *,
    invert: bool = False,
) -> tuple[float, float]:
    """Read and validate one metric's strong/weak pair.

    Higher-is-better metrics need strong > weak; inverted metrics need strong <
    weak. If a partial config violates that ordering, use the complete known-good
    pair rather than producing a misleading or negative score.
    """
    strong = _thr(cfg, metric, "strong", strong_default)
    weak = _thr(cfg, metric, "weak", weak_default)
    valid = strong < weak if invert else strong > weak
    return (strong, weak) if valid else (strong_default, weak_default)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def score_fundamentals(
    snap: FundamentalsSnapshot,
    direction: str,
    cfg: Optional[dict] = None,
) -> FundamentalHealth:
    """
    Score a FundamentalsSnapshot into a FundamentalHealth result.

    Pure function — no I/O, no side effects.

    Args:
        snap:      FundamentalsSnapshot from edgar.get_snapshot()
        direction: "Bullish" or "Bearish" (reserved for future directional logic)
        cfg:       Gate config dict from scoring_rules.yaml[fundamentals_gate].
                   Defaults to scoring_rules.yaml[fundamentals_gate] if None.

    Returns:
        FundamentalHealth with score, labels, safety flags, and detail dict.
    """
    if cfg is None:
        # Load from scoring_rules.yaml[fundamentals_gate] — same cached loader as signal_confidence.
        # The YAML dict includes extra keys (cautionAbove, rejectAbove) not in the old _DEFAULT_CFG;
        # these are unused by score_fundamentals but harmless.
        raw = _load_yaml_cfg()
        cfg = raw.get("fundamentals_gate")
        if cfg is None:
            raise KeyError(
                "Missing 'fundamentals_gate' key in scoring_rules.yaml — "
                "check backend/config/scoring_rules.yaml"
            )

    # ---- Growth bucket -------------------------------------------------------
    rev_strong, rev_weak = _threshold_pair(cfg, "revenue_growth_yoy", 0.15, 0.0)
    eps_strong, eps_weak = _threshold_pair(cfg, "eps_growth_yoy", 0.15, 0.0)
    rev_s = _metric_score(
        snap.revenue_growth_yoy,
        strong=rev_strong,
        weak=rev_weak,
    )
    eps_s = _metric_score(
        snap.eps_growth_yoy,
        strong=eps_strong,
        weak=eps_weak,
    )
    growth_score = _group_score(rev_s, eps_s)

    # ---- Quality bucket ------------------------------------------------------
    gm_strong, gm_weak = _threshold_pair(cfg, "gross_margin", 0.40, 0.20)
    om_strong, om_weak = _threshold_pair(cfg, "operating_margin", 0.15, 0.0)
    gm_s = _metric_score(
        snap.gross_margin,
        strong=gm_strong,
        weak=gm_weak,
    )
    om_s = _metric_score(
        snap.operating_margin,
        strong=om_strong,
        weak=om_weak,
    )
    quality_score = _group_score(gm_s, om_s)

    # ---- Risk bucket (lower metrics = better = invert where applicable) ------
    de_strong, de_weak = _threshold_pair(
        cfg, "debt_to_equity", 0.5, 2.0, invert=True,
    )
    cr_strong, cr_weak = _threshold_pair(cfg, "current_ratio", 2.0, 1.0)
    sg_strong, sg_weak = _threshold_pair(
        cfg, "share_growth_yoy", 0.0, 0.03, invert=True,
    )
    # Negative equity turns debt-to-equity negative, which the inverted metric
    # would score 100. Same test as Income's summarize_fundamentals_snapshot.
    negative_equity = (
        (_usable(snap.stockholders_eq) and snap.stockholders_eq < 0)
        or (_usable(snap.debt_to_equity) and snap.debt_to_equity < 0)
    )
    debt_to_equity = None if negative_equity else snap.debt_to_equity
    de_s = _metric_score(
        debt_to_equity,
        strong=de_strong,
        weak=de_weak,
        invert=True,
    )
    cr_s = _metric_score(
        snap.current_ratio,
        strong=cr_strong,
        weak=cr_weak,
    )  # higher is better
    sg_s = _metric_score(
        snap.share_growth_yoy,
        strong=sg_strong,
        weak=sg_weak,
        invert=True,
    )
    risk_score = _group_score(de_s, cr_s, sg_s)

    # ---- Combined weighted score ---------------------------------------------
    weights = cfg.get("weights", {"growth": 0.35, "quality": 0.35, "risk": 0.30})
    score: Optional[int] = None
    if not negative_equity and None not in (growth_score, quality_score, risk_score):
        score = round(
            weights["growth"] * growth_score
            + weights["quality"] * quality_score
            + weights["risk"] * risk_score
        )
        score = max(0, min(100, score))

    # ---- Labels --------------------------------------------------------------
    label_thresholds = cfg.get("quality_label_thresholds", {"strong": 65, "neutral": 40})
    quality_label: Optional[str]
    if gm_s is None or om_s is None:
        quality_label = None
    elif quality_score >= label_thresholds["strong"]:
        quality_label = "Strong"
    elif quality_score >= label_thresholds["neutral"]:
        quality_label = "Neutral"
    else:
        quality_label = "Weak"

    # Boundaries align with _metric_score's inclusive invert branch (score 100
    # at <= strong, 0 at >= weak) so the label can never contradict the score.
    risk_label: Optional[str]
    if de_s is None:
        risk_label = None
    elif debt_to_equity <= de_strong:
        risk_label = "Low"
    elif debt_to_equity >= de_weak:
        risk_label = "High"
    else:
        risk_label = "Medium"

    # ---- Safety flags --------------------------------------------------------
    safety_flags: list[str] = []
    safety_cfg = cfg.get("safety", {})

    if (
        snap.stockholders_eq is not None
        and snap.stockholders_eq < 0
        and safety_cfg.get("reject_on_negative_equity", True)
    ):
        safety_flags.append("negative_equity")

    if (
        snap.debt_to_equity is not None
        and snap.debt_to_equity >= safety_cfg.get("debt_to_equity_reject", 3.0)
    ):
        safety_flags.append("extreme_leverage")

    # ---- Detail dict ---------------------------------------------------------
    missing_metrics = [
        name for name, metric_score in (
            ("revenue_growth_yoy", rev_s),
            ("eps_growth_yoy", eps_s),
            ("gross_margin", gm_s),
            ("operating_margin", om_s),
            ("debt_to_equity", de_s),
            ("current_ratio", cr_s),
            ("share_growth_yoy", sg_s),
        ) if metric_score is None
    ]
    detail: dict = {
        "growth_score": growth_score,
        "quality_score": quality_score,
        "risk_score": risk_score,
        "revenue_growth_yoy": snap.revenue_growth_yoy,
        "eps_growth_yoy": snap.eps_growth_yoy,
        "gross_margin": snap.gross_margin,
        "operating_margin": snap.operating_margin,
        "debt_to_equity": snap.debt_to_equity,
        "current_ratio": snap.current_ratio,
        "share_growth_yoy": snap.share_growth_yoy,
        "missing_metrics": missing_metrics,
        "score_withheld": score is None,
    }

    return FundamentalHealth(
        score=score,
        quality_label=quality_label,
        risk_label=risk_label,
        growth_score=growth_score,
        quality_score=quality_score,
        risk_score=risk_score,
        safety_flags=safety_flags,
        detail=detail,
    )
