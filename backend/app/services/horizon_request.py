"""The horizon fields of a scan request: the contract a ``horizon_settings``
block must satisfy, and the preset both scan routers score it as.

It lives outside ``horizon_profiles`` because that file is hashed whole by
``config/verdict_files.lock.json``. No lock member may import this module.
"""
from __future__ import annotations

from app.services.horizon_profiles import (
    _INTRADAY_HOLD_MAX,
    TUNED_HORIZONS,
    resolve_params_horizon,
    tuned_params_horizon,
)

# (min, max) calendar days of every fixed preset, and the horizon the scorer
# runs it as. Both mirror HORIZON_PRESETS and are read by the request contract
# (check_horizon_settings). Intraday is here and not in HOLD_MAX_DAYS: it has
# no tuned parameters.
PRESET_HOLD_RANGES: dict[str, tuple[int, int]] = {
    "Intraday": (0, 2),
    "Swing": (5, 15),
    "Position": (15, 45),
    "Quarterly": (45, 60),
    "SemiAnnual": (90, 105),
    "Annual": (165, 200),
}
PRESET_SCORING_HORIZON: dict[str, str] = {
    "Intraday": "Intraday",
    "Swing": "Swing",
    "Position": "Position",
    "Quarterly": "Position",
    "SemiAnnual": "Position",
    "Annual": "Position",
}

# Upper hold bound at or below which a Custom range scores as Swing
# (horizonPresets.ts scoringHorizonForHold).
_SWING_HOLD_MAX = 20


def scoring_horizon_for_hold(hold_max_days: int) -> str:
    """The scoring horizon of a Custom range with this upper bound."""
    if hold_max_days <= _INTRADAY_HOLD_MAX:
        return "Intraday"
    return "Swing" if hold_max_days <= _SWING_HOLD_MAX else "Position"


def check_horizon_settings(
    preset: str, hold_min_days: int, hold_max_days: int,
    horizon: str, params_horizon: str | None,
) -> None:
    """Raise ``ValueError`` unless the fields of a ``horizon_settings`` block
    agree: a fixed preset holds its own range, and ``horizon`` and
    ``params_horizon`` are the ones that preset (or the Custom range) gives.
    ``preset`` is one of PRESET_HOLD_RANGES' keys or "Custom"."""
    if hold_min_days > hold_max_days:
        raise ValueError("hold_min_days must not be above hold_max_days")
    if preset == "Custom":
        scoring = scoring_horizon_for_hold(hold_max_days)
        tuned = tuned_params_horizon(hold_max_days)
    else:
        if (hold_min_days, hold_max_days) != PRESET_HOLD_RANGES[preset]:
            lo, hi = PRESET_HOLD_RANGES[preset]
            raise ValueError(f"the {preset} preset holds {lo} to {hi} days")
        scoring = PRESET_SCORING_HORIZON[preset]
        tuned = preset if preset in TUNED_HORIZONS else None
    if horizon != scoring:
        raise ValueError(f"horizon must be {scoring!r} for this selection")
    if params_horizon != tuned:
        raise ValueError(f"params_horizon must be {tuned!r} for this selection")


def effective_horizon_preset(req) -> str | None:
    """Resolve the holding preset key shared across both scan routers."""
    hs = getattr(req, "horizon_settings", None)
    if hs is not None:
        return hs.horizon_preset
    hp = getattr(req, "horizon_preset", None)
    if hp is not None:
        return hp
    if getattr(req, "params_horizon", None) is not None or getattr(req, "hold_max_days", None) is not None:
        return resolve_params_horizon(
            getattr(req, "params_horizon", None),
            req.horizon,
            getattr(req, "hold_max_days", None),
        )
    return None
