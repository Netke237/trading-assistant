"""The phone's view of a scheduled scan run (MOBILE-SCHEDULED-RESULTS T1).

Pure, no database: turns one ScheduledScanRunModel row plus its schedule entry
into the same summary shape a phone job has (`scan_job_store.to_summary`),
tagged `origin: "schedule"`, and decides which run of an entry is the latest.

Plan `2026-12-08-mobile-scheduled-results-plan.md`:
* D3 - ordering: a live phone job is newest; otherwise the later finish time;
  an exact tie puts the phone job first (`order_runs`).
* D4 - a run's error is only ever a fixed code, never the stored text.
* D5 - a stored result is shown only when its values still mean what the phone
  says they mean (`trusted_result`); otherwise it is "result unavailable",
  never zeros. Every value of a shown card is type-checked.
"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone

from app.models.scan_job import LIVE_STATUSES
from app.schemas import SCAN_RESULT_SCHEMA_VERSION
from app.services import income_saved_scan
from app.services.scan_job_store import ERROR_MESSAGES
from app.services.scan_job_results import STATUS_KEYS, candidate_status_counts, derive_regime, is_stale

MODES = ("options", "stocks", "income")
LABEL_MAX = 64
# The ticker pattern scan_report_lifecycle.project keeps a symbol under.
_TICKER = re.compile(r"[A-Z][A-Z0-9.\-^]{0,14}")
# The text the scheduler stores for _LegacyCapUnitsError (the same words as the job code's message).
_LEGACY_CAP_MESSAGE = ERROR_MESSAGES["legacy_cap_units"]
_STATUS = {"success": "succeeded", "error": "failed"}
# The list line on each card (MOBILE-ORDER-BLOCK-REASONS T4): the states and the
# codes `phone_order.order_hint` can give from stored data. Kept here, not in
# phone_order, because phone_order imports this module.
ORDER_HINT_STATES = frozenset({"blocked", "confirm", "open_card", "not_phone"})
ORDER_HINT_CODES = frozenset({"stale_run", "bearish", "spread_card", "earnings_red",
                              "earnings_unverifiable", "no_contract", "put_contract",
                              "reject_unconfirmed", "identity_unverified"})


def _get(d, *path):
    for key in path:
        if not isinstance(d, dict):
            return None
        d = d.get(key)
    return d


def compact_candidate(card: dict, mode: str) -> dict:
    """Stored fields only, renamed to one shape; a missing field is None.
    (The phone job detail uses this unchanged; a scheduled run's cards also go
    through `_sanitise_card`.)"""
    if mode == "stocks":
        return {
            "symbol": card.get("symbol"), "price": card.get("price"), "score": card.get("stock_score"),
            "status": card.get("stock_status"), "regime_alignment": _get(card, "sentiment", "alignment"),
            "iv_rank": None, "event_days": card.get("next_event_days"),
            "event_label": card.get("next_event_label"), "event_veto": card.get("earnings_veto"),
            "reward_risk": _get(card, "strategy", "rr_ratio"),
        }
    return {
        "symbol": card.get("symbol"), "price": card.get("price"), "score": card.get("stockScore"),
        "status": card.get("finalStatus"), "regime_alignment": _get(card, "sentiment", "alignment"),
        "iv_rank": _get(card, "contractDetails", "ivRank"), "event_days": card.get("nextEventDays"),
        "event_label": card.get("nextEventLabel"), "event_veto": card.get("earningsVeto"),
        "reward_risk": card.get("rrRatio"),
    }


def trusted_result(result_json, mode) -> dict | None:
    """The parsed stored result when it may be shown, else None (D5).

    (a) unparseable JSON, a non-dict root or a non-list `candidates` -> None;
    (b) options: `(schema_version or 0) < SCAN_RESULT_SCHEMA_VERSION` -> None
        (a comparison, never `is None`, as routers/tradecards.py); a version
        that is not an int cannot be compared -> None;
    (c) stocks carry no version: only the `persisted_result` format (its
        top-level `fields_unavailable` list) is trusted;
    any other mode -> None."""
    if not isinstance(result_json, (str, bytes)):
        return None
    try:
        result = json.loads(result_json)
    except (ValueError, TypeError, RecursionError):
        return None
    return trusted_parsed(result, mode)


def trusted_parsed(result, mode) -> dict | None:
    """`trusted_result` for an already-parsed result dict (rules (a)-(c) above)."""
    if not isinstance(result, dict) or not isinstance(result.get("candidates"), list):
        return None
    if mode == "options":
        version = result.get("schema_version") or 0
        if isinstance(version, bool) or not isinstance(version, int):
            return None
        return result if version >= SCAN_RESULT_SCHEMA_VERSION else None
    if mode == "stocks":
        return result if isinstance(result.get("fields_unavailable"), list) else None
    return None


def _number(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return v if math.isfinite(v) else None


def _label(v):
    return v[:LABEL_MAX] if isinstance(v, str) else None


def _order_hint(hint):
    """The card's order hint only with a known state, a known code (or none) and a string text."""
    if (not isinstance(hint, dict) or hint.get("state") not in ORDER_HINT_STATES
            or not (hint.get("code") is None or hint.get("code") in ORDER_HINT_CODES)
            or not isinstance(hint.get("text"), str)):
        return None
    return {"state": hint["state"], "code": hint.get("code"), "text": hint["text"]}


def _sanitise_card(card: dict) -> dict:
    """Every value type-checked. A bad symbol becomes None (the card is kept,
    so the card list always matches candidate_count)."""
    symbol = card.get("symbol")
    return {
        "symbol": symbol if isinstance(symbol, str) and _TICKER.fullmatch(symbol) else None,
        "price": _number(card.get("price")),
        "score": _number(card.get("score")),
        "status": card.get("status") if card.get("status") in STATUS_KEYS else None,
        "regime_alignment": _label(card.get("regime_alignment")),
        "iv_rank": _number(card.get("iv_rank")),
        "event_days": _number(card.get("event_days")),
        "event_label": _label(card.get("event_label")),
        "event_veto": card.get("event_veto") if isinstance(card.get("event_veto"), bool) else None,
        "reward_risk": _number(card.get("reward_risk")),
        "order_hint": _order_hint(card.get("order_hint")),
    }


def error_code(stored) -> str:
    """D4: only a fixed code; anything not recognised (including old rows that
    stored exception text) is scan_failed."""
    return "legacy_cap_units" if stored == _LEGACY_CAP_MESSAGE else "scan_failed"


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)   # SQLite returns naive UTC


def _mode(row, entry) -> str | None:
    if row.mode in MODES:
        return row.mode
    mode = entry.get("mode") if isinstance(entry, dict) else None
    return mode if mode in MODES else None


def _view(row, entry, now):
    """(summary, trusted result or None), or None when the mode is unresolvable."""
    mode = _mode(row, entry)
    if mode is None:
        return None
    from app.services.scan_job_runner import summary_text

    status = _STATUS.get(row.status, "failed")
    result = None
    if status == "succeeded":
        result = (income_saved_scan.trusted_json(row.result_json) if mode == "income"
                  else trusted_result(row.result_json, mode))
    fired_at = _utc(row.fired_at)
    summary = {
        "id": row.id, "entry_id": row.schedule_entry_id,
        "profile_id": entry.get("profile_id"), "profile_name": entry.get("profile_name"),
        "mode": mode, "status": status, "created_at": None, "started_at": None,
        "finished_at": fired_at.isoformat() if fired_at is not None else None,
        "error": error_code(row.error) if status == "failed" else None,
        "candidate_count": None, "status_counts": None, "regime": None,
        "summary": summary_text(entry), "stale": False,
        # A failed run has no result to be unavailable; only a succeeded run
        # whose stored result is not trusted is "result unavailable".
        "result_unavailable": status == "succeeded" and result is None,
        "origin": "schedule",
    }
    if result is not None:
        if mode == "income":
            # No status counts and no regime: an Income candidate has neither.
            summary["candidate_count"] = income_saved_scan.candidate_count(result)
        else:
            summary["candidate_count"] = len([c for c in result["candidates"] if isinstance(c, dict)])
            summary["status_counts"] = candidate_status_counts(result, mode)
            summary["regime"] = derive_regime(result)
        summary["stale"] = is_stale(fired_at, now=now)
    return summary, result


def run_summary(row, entry: dict, *, now: datetime | None = None) -> dict | None:
    """The job summary shape for a scheduled run, or None (the run is omitted)
    when neither the row nor the entry has a known mode."""
    view = _view(row, entry, now)
    return view[0] if view is not None else None


def run_detail(row, entry: dict, *, now: datetime | None = None, checked: dict | None = None) -> dict | None:
    """run_summary plus `candidates` (trusted and sanitised; [] otherwise).

    An Income run has no compact cards: `candidates` is [] and `income` is its
    trusted result. `checked` is the trusted result after the linked-read check
    (`linked_reads.check`, #936): when given for a non-Income run, the cards and
    their order hints come from it, so the list reads what the order path loads.
    The router always passes it for non-Income runs."""
    view = _view(row, entry, now)
    if view is None:
        return None
    summary, result = view
    if summary["mode"] == "income":
        return {**summary, "candidates": [], "income": result}     # before order_hint, on purpose
    if result is not None and checked is not None:
        result = checked
    cards = result["candidates"] if result is not None else []
    # Late import: phone_order imports this module. A listed card comes from a
    # trusted result only, the order path's trust rule for a scheduled run.
    from app.services.phone_order import order_hint

    summary["candidates"] = [_sanitise_card({
        **compact_candidate(c, summary["mode"]),
        "order_hint": order_hint(result, c, summary["mode"], origin="schedule", run_id=row.id,
                                 finished_at=summary["finished_at"], now=now),
    }) for c in cards if isinstance(c, dict)]
    return summary


def _finished(summary: dict) -> datetime | None:
    raw = summary.get("finished_at")
    try:
        return _utc(datetime.fromisoformat(raw)) if isinstance(raw, str) else None
    except ValueError:
        return None


def order_runs(job: dict | None, run: dict | None) -> list[dict]:
    """D3, newest first: a live phone job; else the later finish (a phone job's
    finished_at, a scheduled run's fired_at); an exact tie puts the phone job
    first."""
    if job is None or run is None:
        return [r for r in (job, run) if r is not None]
    if job.get("status") in LIVE_STATUSES:
        return [job, run]
    job_at, run_at = _finished(job), _finished(run)
    if run_at is not None and (job_at is None or run_at > job_at):
        return [run, job]
    return [job, run]
