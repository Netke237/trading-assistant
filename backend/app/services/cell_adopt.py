"""Adopt one validated cell (STOCKS-HORIZON-T2, ticket T2-D; plan 2.2).

Called only by ``routers/horizon_cells.py``, i.e. only by Kenneth's click: no scheduler, scan,
watch or agent path reaches it (a test greps for callers). Every precondition is enforced here,
server-side, each a distinct 4xx. The write goes through ``strategy_param_store.adopt_cell``: one
atomic write of ``active.<dir>.<horizon>`` and the sibling ``adopted.<dir>.<horizon>`` provenance
block, under the store's write lock, with a compare-and-set on the cell's state version.
"""
from __future__ import annotations

import inspect
from datetime import datetime, timezone
from pathlib import Path

from app.services import horizon_verdicts as hv
from app.services import strategy_param_store as store
from app.services.strategy_engine import _multi_variant_fns

ROOT: Path = hv.BACKEND_ROOT        # tests point this (and store.CFG) at a temp copy


class AdoptError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def state_version(strategy: str, direction: str, horizon: str) -> str:
    return store.current_cell_state_version(strategy, hv._direction(direction), horizon)


def verdict_view(strategy: str, direction: str, horizon: str) -> dict:
    v = hv.cell_verdict(strategy, direction, horizon, root=ROOT)
    return {"cell_verdict": v.as_dict(), "state_version": state_version(strategy, direction, horizon)}


def _ignored_keys(strategy: str, direction: str, params: dict) -> list[str]:
    """The keys of ``params`` a scan would not read, so the cell would say ADOPTED and trade
    something else. A multi scan reads ``variants``, ``min_confirmations`` and the named parameters
    of the variants it runs; every other strategy's scan cannot read a dotted key."""
    if strategy != "mean_reversion_multi":
        return sorted(k for k in params if "." in k)
    variants = params["variants"] if "variants" in params else store.get_active(strategy, direction).get("variants")
    # multi_signal skips an unknown name and rejects the intraday VWAP one.
    fns = {name: fn for name, fn in _multi_variant_fns().items() if name != "mean_reversion_vwap"}
    applied = {"min_confirmations"}
    if isinstance(variants, list) and all(v in fns for v in variants):
        applied.add("variants")
    else:
        variants = [v for v in variants if v in fns] if isinstance(variants, list) else []
    for variant in variants:
        names = set(inspect.signature(fns[variant]).parameters) - {"bars", "direction", "current_price"}
        applied |= {f"{variant}.{name}" for name in names}
    return sorted(k for k in params if k not in applied)


def adopt(strategy: str, direction: str, horizon: str, *, evidence_sha256: str,
          expected_state_version: str) -> dict:
    direction = hv._direction(direction)
    if horizon not in hv.TUNED_HORIZONS:
        raise AdoptError(404, "unknown_horizon", f"{horizon!r} is not a tuned horizon")
    if direction == "Bearish":
        raise AdoptError(403, "bearish_blocked", "Bearish cells are never adoptable (P0B)")
    if strategy in hv.RESEARCH_ONLY_STRATEGIES:
        raise AdoptError(409, "research_only", f"{strategy} is research only and never adoptable")
    with store.write_lock():
        cell = (hv.load_cells(ROOT / hv.VERDICTS_RELPATH) or {}).get((strategy, direction, horizon))
        if cell is None:
            raise AdoptError(404, "no_evidence", "no published evidence for this cell")
        if cell.get("research_only"):
            raise AdoptError(409, "research_only", "this cell is research only and never adoptable")
        if evidence_sha256 != hv.evidence_sha256(cell):
            raise AdoptError(409, "stale_evidence_click",
                             "the evidence changed since it was shown; reload before adopting")
        if hv.cell_verdict(strategy, direction, horizon, root=ROOT).state == hv.ADOPTED:
            return {"ok": True, "already_adopted": True, **verdict_view(strategy, direction, horizon)}
        if not cell["passes_bar"]:
            raise AdoptError(409, "fails_bar", "this cell failed the validation bar")
        stale = hv.stale_members(cell, ROOT)
        if stale:
            raise AdoptError(409, "stale_evidence", f"the evidence is stale ({len(stale)} dependency change(s))")
        params = cell.get("final_params")
        if not isinstance(params, dict):
            raise AdoptError(409, "no_params", "the stored cell carries no validated parameters")
        ignored = _ignored_keys(strategy, direction, params)
        if ignored:
            raise AdoptError(409, "params_not_applied",
                             f"scans would ignore these validated parameters: {', '.join(ignored)}")
        provenance = {"adopted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      "evidence_sha256": hv.evidence_sha256(cell),
                      "params_hash": cell["final_params_hash"],
                      "report_path": cell["evidence"]["report_path"]}
        try:
            store.adopt_cell(strategy, direction, horizon, hv.stored_params(strategy, params), provenance,
                             expected_state_version=expected_state_version)
        except store.StateVersionConflict:
            raise AdoptError(409, "state_version_mismatch",
                             "the cell changed since it was read (repeated or concurrent click); reload") from None
        return {"ok": True, "already_adopted": False, **verdict_view(strategy, direction, horizon)}
