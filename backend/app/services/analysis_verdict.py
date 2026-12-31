"""The Analysis-page verdict engine (ANALYSIS-REDESIGN-P1 T6, #907). Pure: no I/O, no config reads.

Decision table (plan "Decision table implemented"):

1. Setup lane, from the response's own final `stock_status`: PASS -> Buy now (Short now),
   CAUTION -> Watch, REJECT -> Avoid. A cell that is UNVALIDATED or BLOCKED_BEARISH gives at
   most Watch. Only this lane can produce Avoid.
2. Valuation lane: may only lower Buy now / Short now to Watch. Never Watch to Avoid, never
   raises. Counts for the long horizons, informational for Swing, never lowers for Intraday.
   No usable valuation = "not assessed", neither lowers nor supports.
3. Timing lane: may only lower Buy now / Short now to Watch, using the scan's own red/yellow
   earnings zones. Unknown date = no downgrade, shown as unknown.
4. Result = the lowest outcome. At most three reasons, in order of effect.

Maturity and reversal risk are always "not available" in Phase 1. The verdict never feeds back
into the score, ranking, gates or orders.
"""
from __future__ import annotations

from typing import Optional, Sequence

from app.schemas.stock_scan import (
    GateFlag, ValuationOut, VerdictHeldBackOut, VerdictLaneOut, VerdictNotAvailableOut, VerdictOut,
)
from app.scoring.stock_scorer import SCORING_VERSION
from app.services.horizon_profiles import TUNED_HORIZONS

MAX_REASONS = 3
CAPPED_CELLS = ("UNVALIDATED", "BLOCKED_BEARISH")

# How a horizon treats the valuation lane. The long horizons come from the existing horizon
# config (TUNED_HORIZONS); Swing is shown but informational, Intraday is hidden. A name this
# module does not know never lowers anything.
_VALUATION_MODE: dict[str, str] = {h: "full" for h in TUNED_HORIZONS}
_VALUATION_MODE["Swing"] = "informational"
_VALUATION_MODE["Intraday"] = "hidden"

MATURITY_REASON = "Setup maturity is not measured yet; it comes in a later phase."
REVERSAL_REASON = "Reversal risk is not measured yet; it comes in a later phase."


def _actionable(direction: str) -> str:
    return "Short now" if direction == "Bearish" else "Buy now"


def _is_actionable(outcome: str) -> bool:
    return outcome in ("Buy now", "Short now")


# ------------------------------------------------------------------ valuation reading

def _read_valuation(valuation: Optional[ValuationOut], direction: str, price: float,
                    stretched_percentile: Optional[float]) -> tuple[Optional[bool], Optional[str], Optional[float], Optional[float], Optional[str]]:
    """(stretched, not-assessed reason, relevant line, fair line, line name).

    Evidence: the longest window with a current reading (price against its cheap/rich line)
    and the long-history percentile of today's P/E. No evidence at all = not assessed."""
    if valuation is None:
        return None, "no valuation was produced", None, None, None
    if not valuation.available:
        return None, valuation.reason_text or valuation.reason or "valuation unavailable", None, None, None
    if valuation.stale_eps:
        return None, "the latest earnings report is too old to value against", None, None, None
    bullish = direction != "Bearish"
    line = fair = None
    line_name = "rich line" if bullish else "cheap line"
    stretched: Optional[bool] = None
    current = [w for w in valuation.windows if w.available and w.current and w.points]
    if current:
        w = max(current, key=lambda x: x.years)
        pt = max(w.points, key=lambda p: p.day)
        line = pt.rich if bullish else pt.cheap
        fair = pt.fair
        stretched = price > pt.rich if bullish else price < pt.cheap
    pct = valuation.percentile
    if pct is not None and stretched_percentile is not None:
        by_pct = (pct.richer_than if bullish else pct.cheaper_than) >= stretched_percentile
        stretched = by_pct if stretched is None else (stretched or by_pct)
    if stretched is None:
        return None, "no valuation reading for today's price", None, None, None
    return stretched, None, line, fair, line_name


# ---------------------------------------------------------------------- the verdict

def build_verdict(*, direction: str, horizon: str, stock_status: str, stock_score: int,
                  cell_state: Optional[str], gate_flags: Sequence[GateFlag],
                  earnings_veto: bool, earnings_hold: bool, earnings_days: Optional[int],
                  valuation: Optional[ValuationOut], price: float,
                  stretched_percentile: Optional[float],
                  composite_score_unavailable: bool = False) -> VerdictOut:
    # stretched_percentile None = the config was unreadable: only the price-against-line reading counts.
    """`horizon` is the tuned horizon the scan read (Position, Quarterly, ...), else the scoring horizon."""
    action = _actionable(direction)

    # 1. Setup lane.
    base = {"PASS": action, "CAUTION": "Watch", "REJECT": "Avoid"}.get(stock_status, "Watch")
    setup_outcome = base
    capped = False
    if cell_state in CAPPED_CELLS and _is_actionable(base):
        setup_outcome, capped = "Watch", True
    setup = VerdictLaneOut(
        lane="setup", state=stock_status, outcome=setup_outcome,
        reason=("this strategy, direction and horizon has not been validated for a PASS" if capped else None))

    # 2. Valuation lane.
    stretched, why_not, line, fair, line_name = _read_valuation(valuation, direction, price, stretched_percentile)
    mode = _VALUATION_MODE.get(horizon, "hidden")
    if why_not is not None:
        val_lane = VerdictLaneOut(lane="valuation", state="not_assessed", reason=why_not)
    elif mode == "hidden":
        val_lane = VerdictLaneOut(lane="valuation", state="hidden", stretched=stretched,
                                  reason="does not count for this horizon")
    elif mode == "informational":
        val_lane = VerdictLaneOut(lane="valuation", state="informational", stretched=stretched,
                                  reason="shown for information; it does not count for a swing")
    else:
        val_lane = VerdictLaneOut(lane="valuation", state="stretched" if stretched else "not_stretched",
                                  stretched=stretched)
    val_lowers = (mode == "full" and why_not is None and bool(stretched) and _is_actionable(setup_outcome))
    val_lane.lowers = val_lowers

    # 3. Timing lane.
    in_zone = bool(earnings_veto or earnings_hold)
    if in_zone:
        timing = VerdictLaneOut(lane="timing", state="inside_window")
    elif earnings_days is None:
        timing = VerdictLaneOut(lane="timing", state="unknown", reason="next earnings date is not known")
    else:
        timing = VerdictLaneOut(lane="timing", state="clear")
    timing.lowers = in_zone and _is_actionable(setup_outcome)

    # 4. Result: the lowest outcome. Valuation and timing can only move an actionable result to Watch.
    outcome = "Watch" if (val_lowers or timing.lowers) else setup_outcome

    # Reasons: what lowered it first, then the setup basis, then notes. Max three.
    lowering: list[str] = []
    if capped:
        lowering.append("This strategy and horizon is not validated yet, so the most it can say is Watch.")
    if timing.lowers:
        when = f"in {earnings_days} days" if earnings_days is not None else "inside the holding window"
        lowering.append(f"Earnings {when} fall inside the holding window.")
    if val_lowers:
        lowering.append("Valuation is stretched for the direction." if direction != "Bearish"
                        else "Valuation is already cheap for a short.")
    basis = {"PASS": "The scan passes this setup.", "CAUTION": "The scan flags this setup with a caution.",
             "REJECT": "The scan rejects this setup."}.get(stock_status, "The scan status is unclear.")
    notes: list[str] = []
    if val_lane.state == "not_assessed":
        notes.append("Valuation not assessed: " + (why_not or "no data") + ".")
    elif val_lane.state == "informational" and stretched:
        notes.append("Valuation looks stretched but does not count for a swing.")
    if timing.state == "unknown":
        notes.append("Next earnings date unknown.")
    reasons = (lowering + [basis] + notes)[:MAX_REASONS]

    held_back = [VerdictHeldBackOut(gate=g.gate, status=g.status, detail=g.detail)
                 for g in gate_flags if g.status != "PASS"]

    # Entry / change-my-mind: Phase 1 facts only.
    if composite_score_unavailable:
        parts = [f"The scan status is {stock_status}; composite score is unavailable because trend measurement is withheld."]
    else:
        parts = [f"The scan confirms this setup at {stock_status} (score {stock_score})."]
    if line is not None and fair is not None:
        side = "above" if direction != "Bearish" else "below"
        parts.append(f"The valuation {line_name} is {line:.2f} and the fair line {fair:.2f}; the verdict "
                     f"changes if the price moves {side} the {line_name}.")
    else:
        parts.append("There is no valuation line to compare with right now.")
    parts.append("The verdict also changes if the scan status moves.")
    parts.append("Support and resistance levels come in a later phase.")

    return VerdictOut(
        outcome=outcome, direction=direction, horizon=horizon, setup=setup, valuation=val_lane,
        timing=timing, reasons=reasons, held_back=held_back, entry_note=" ".join(parts),
        maturity=VerdictNotAvailableOut(reason=MATURITY_REASON),
        reversal_risk=VerdictNotAvailableOut(reason=REVERSAL_REASON),
        scoring_version=SCORING_VERSION)
