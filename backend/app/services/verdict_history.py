"""Verdict history writer (ANALYSIS-REDESIGN-P1 T13, #914).

Runs after the analysis response is built (a FastAPI background task), in its own session.
Best effort: any failure is logged and swallowed; it can never fail or delay the analysis.
It only reads the finished response, so the score, stock_status and gate flags are untouched.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.verdict_history import VerdictHistory

logger = logging.getLogger(__name__)


def build_snapshot(out, strategy: str) -> dict:
    """The row content for one finished StockAnalysisOut. No live price and no days-to-earnings
    (both change every day without the verdict changing); the earnings DATE is stored instead."""
    v = out.verdict
    lanes = {"setup": v.setup.model_dump(mode="json"), "valuation": v.valuation.model_dump(mode="json"),
             "timing": v.timing.model_dump(mode="json")}
    val = out.valuation
    _score_unavailable = bool(getattr(out.stock_explanation, "composite_score_unavailable", False))
    inputs = {
        "stock_status": out.stock_status,
        "stock_score": None if _score_unavailable else out.stock_score,
        "cell_state": getattr(getattr(out, "cell_verdict", None), "state", None),
        "gate_flags": [{"gate": g.gate, "status": g.status} for g in out.gate_flags],
        "earnings_veto": out.earnings_veto, "earnings_hold": out.earnings_hold,
        "valuation_available": bool(val and val.available), "valuation_reason": val.reason if val else None,
        "reasons": list(v.reasons),
        "held_back": [h.model_dump(mode="json") for h in v.held_back],
    }
    if _score_unavailable:
        inputs["composite_score_unavailable"] = True
    snap = {
        "symbol": out.symbol, "horizon": v.horizon, "direction": v.direction, "strategy": strategy,
        "verdict": v.outcome, "scoring_version": v.scoring_version,
        "lanes": lanes, "inputs": inputs,
        "prices_as_of": val.price_as_of if val else None,
        "eps_as_of": val.eps_as_of if val else None,
        "earnings_date": out.earnings_detail.date if out.earnings_detail else None,
    }
    # The hash ignores free text that embeds "N days to earnings" (reasons, gate detail): it moves
    # every day without anything material changing. The stored row keeps the full text.
    hashed_inputs = {k: val_ for k, val_ in inputs.items() if k not in ("reasons", "held_back")}
    hashed_inputs["held_back"] = [{"gate": h["gate"], "status": h["status"]} for h in inputs["held_back"]]
    content = {"verdict": snap["verdict"], "lanes": lanes, "inputs": hashed_inputs,
               "prices_as_of": str(snap["prices_as_of"]), "eps_as_of": str(snap["eps_as_of"]),
               "earnings_date": str(snap["earnings_date"])}
    snap["content_hash"] = hashlib.sha256(
        json.dumps(content, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    return snap


async def record_verdict_snapshot(out, strategy: str) -> None:
    """Append a row unless the latest row of the same key already has the same content."""
    try:
        snap = build_snapshot(out, strategy)
        async with AsyncSessionLocal() as db:
            latest = (await db.execute(
                select(VerdictHistory.content_hash)
                .where(VerdictHistory.symbol == snap["symbol"], VerdictHistory.horizon == snap["horizon"],
                       VerdictHistory.direction == snap["direction"], VerdictHistory.strategy == snap["strategy"],
                       VerdictHistory.scoring_version == snap["scoring_version"])
                .order_by(VerdictHistory.id.desc()).limit(1))).scalar_one_or_none()
            if latest == snap["content_hash"]:
                return
            db.add(VerdictHistory(
                symbol=snap["symbol"], analyzed_at=datetime.now(timezone.utc), horizon=snap["horizon"],
                direction=snap["direction"], strategy=snap["strategy"], verdict=snap["verdict"],
                lanes_json=json.dumps(snap["lanes"], sort_keys=True), inputs_json=json.dumps(snap["inputs"], sort_keys=True),
                scoring_version=snap["scoring_version"], prices_as_of=snap["prices_as_of"],
                eps_as_of=snap["eps_as_of"], earnings_date=snap["earnings_date"],
                content_hash=snap["content_hash"]))
            await db.commit()
    except Exception as exc:  # noqa: BLE001 -- best effort: never fail the analysis
        logger.warning("verdict history write failed for %s: %s", getattr(out, "symbol", "?"), exc)
