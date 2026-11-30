"""The pooled per-cell gate for stock candidates (STOCKS-HORIZON-T2, ticket T2-C; plan 1, 2.3, 2.4).

The cell verdict (``horizon_verdicts``) decides PASS eligibility: strategy x direction x tuned
horizon. Anything but ``ADOPTED`` (Unvalidated for any reason, Bearish blocked) caps a PASS at
CAUTION and carries the ``unvalidated`` gate flag; it never lowers a REJECT and never drops a
candidate (Unvalidated rows stay visible for research). An adopted cell whose parameters the user
overrode in the Step-4 panel is capped at CAUTION too (``profile_overridden``): the evidence was for
the adopted parameters, not the override.

The per-symbol confidence check is NOT here: it is an enough-data check only (stock_scan.py).
"""
from __future__ import annotations

from pathlib import Path

from app.services import horizon_verdicts as hv
from app.services.unvalidated import BEARISH_UNVALIDATED_MESSAGE

_REASON_TEXT = {
    hv.NO_EVIDENCE: "no published tuning evidence for this strategy x direction x horizon cell",
    hv.STALE_EVIDENCE: "the tuning evidence is stale (code or config it depends on changed, or the adoption no longer matches it)",
    hv.FAILS_BAR: "this cell failed the validation bar",
    hv.PASSES_NOT_ADOPTED: "this cell passed the validation bar but has not been Adopted",
    hv.RESEARCH_ONLY: "this strategy is research only and is never adoptable",
    hv.PARAMS_MISMATCH: "the active parameters differ from the validated parameters",
}

PROFILE_OVERRIDDEN_MESSAGE = (
    "A horizon profile value was overridden in the scan parameters: the Adopted evidence covers the "
    "adopted parameters, not this override. Capped at CAUTION.")


def verdict_for(strategy: str, direction: str, params_horizon: str | None, *,
                root: Path | str | None = None, verdicts_path: Path | str | None = None) -> hv.CellVerdict:
    """The cell's verdict for a request. No tuned horizon means no cell: ``UNVALIDATED(no_evidence)``
    (Bearish is still reported as blocked). Never raises."""
    if params_horizon is None:
        if hv._direction(direction) == "Bearish":
            return hv.CellVerdict(hv.BLOCKED_BEARISH, hv.BEARISH_BLOCKED)
        if strategy in hv.RESEARCH_ONLY_STRATEGIES:
            return hv.CellVerdict(hv.UNVALIDATED, hv.RESEARCH_ONLY)
        return hv.CellVerdict(hv.UNVALIDATED, hv.NO_EVIDENCE)
    return hv.cell_verdict(strategy, direction, params_horizon, root=root, verdicts_path=verdicts_path)


def unvalidated_detail(verdict: hv.CellVerdict) -> str:
    if verdict.state == hv.BLOCKED_BEARISH:
        return BEARISH_UNVALIDATED_MESSAGE
    text = _REASON_TEXT.get(verdict.reason or "", "no validation evidence")
    if verdict.reason == hv.FAILS_BAR and verdict.failed_criteria:
        text += f" ({', '.join(verdict.failed_criteria)})"
    return (f"Unvalidated: {text}. Visible for research; no PASS, no auto-trade, "
            "no opening order until the cell is Adopted.")


def apply_cell_policy(status: str, verdict: hv.CellVerdict, profile_overridden: bool) -> tuple[str, list[dict]]:
    """``(status, gate_flags)``: a PASS becomes CAUTION unless the cell is ADOPTED (and not overridden);
    a CAUTION or REJECT is returned unchanged. The flags are the scan's gate-flag dicts."""
    flags: list[dict] = []
    if verdict.state != hv.ADOPTED:
        flags.append({"gate": "unvalidated", "status": "CAUTION", "detail": unvalidated_detail(verdict)})
    elif profile_overridden:
        flags.append({"gate": "profile_overridden", "status": "CAUTION", "detail": PROFILE_OVERRIDDEN_MESSAGE})
    if flags and status == "PASS":
        status = "CAUTION"
    return status, flags
