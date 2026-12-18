"""The phone's view of the PC's last manual scans (MOBILE-SCAN-RESULTS-812 T2).

Pure, no database, no FastAPI. The router hands in the in-memory result of each
mode (`scan._last_result`, `stock_scan._last_stock_result`) and says whether it
is trusted; nothing here reads a module global.

* options: shown only at `schema_version >= SCAN_RESULT_SCHEMA_VERSION` (the
  `trusted_parsed` comparison; an unversioned result is untrusted);
* stocks: a `StockScanResult` carries no version, so the ROUTER trusts it only
  while its scan_id equals the id this process completed (`_completed_scan_id`);
  anything else is "result unavailable", never zeros.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from app.services import phone_trade_card as card_view
from app.services import scheduled_run_view as run_view
from app.services.scan_job_results import candidate_status_counts, derive_regime, is_stale

MODES = ("options", "stocks")
# The ticker pattern a symbol in a URL must match (uppercase); a wrong case or shape is a 404.
SYMBOL = re.compile(r"[A-Z][A-Z0-9.\-^]{0,14}")
# A scan id as the server makes it: options `YYYYMMDD-xxxxxxxx`, stocks `REC-YYYYMMDD-XXXXXXXX`.
SCAN_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")
SUMMARY_TEXT = "Manual run on the PC"


def _finished(timestamp) -> datetime | None:
    if not isinstance(timestamp, str):
        return None
    try:
        parsed = datetime.fromisoformat(timestamp)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def manual_view(result, mode: str, *, stocks_marker_ok: bool = False,
                now: datetime | None = None) -> tuple[dict, dict | None] | None:
    """(summary, trusted result as a JSON-mode dict or None) for the held result of `mode`,
    or None when no scan has run. `result` is the pydantic result object."""
    if result is None or mode not in MODES:
        return None
    dump = result.model_dump(mode="json")
    if mode == "options":
        trusted = run_view.trusted_parsed(dump, "options")
    else:
        trusted = dump if stocks_marker_ok and isinstance(dump.get("candidates"), list) else None
    finished = _finished(dump.get("timestamp"))
    summary = {
        "id": dump.get("scan_id"), "entry_id": None, "profile_id": None, "profile_name": None,
        "mode": mode, "status": "succeeded", "created_at": None, "started_at": None,
        "finished_at": finished.isoformat() if finished is not None else None, "error": None,
        "candidate_count": None, "status_counts": None, "regime": None,
        "summary": SUMMARY_TEXT, "stale": False, "result_unavailable": trusted is None,
        "origin": "manual",
    }
    if trusted is not None:
        summary["candidate_count"] = len([c for c in trusted["candidates"] if isinstance(c, dict)])
        summary["status_counts"] = candidate_status_counts(trusted, mode)
        summary["regime"] = derive_regime(trusted)
        summary["stale"] = is_stale(finished, now=now)
    return summary, trusted


def manual_detail(summary: dict, trusted: dict | None, *, now: datetime | None = None) -> dict:
    """The summary plus sanitised compact candidates ([] when the result is not shown),
    each with its order hint (MOBILE-ORDER-BLOCK-REASONS T4)."""
    cards = trusted["candidates"] if trusted is not None else []
    # Late import: phone_order imports this module.
    from app.services.phone_order import order_hint

    run_id = summary.get("id")
    # The order path loads a manual card only under an id it accepts (phone_order._load_result).
    orderable = isinstance(run_id, str) and SCAN_ID.fullmatch(run_id) is not None
    return {**summary, "candidates": [
        run_view._sanitise_card({
            **run_view.compact_candidate(c, summary["mode"]),
            "order_hint": order_hint(trusted, c, summary["mode"], origin="manual", run_id=run_id,
                                     finished_at=summary["finished_at"], now=now) if orderable else None,
        })
        for c in cards if isinstance(c, dict)]}


def find_card(result: dict | None, symbol: str) -> dict | None:
    """The first candidate whose `symbol` equals `symbol` (a result is one card per symbol)."""
    for c in (result or {}).get("candidates") or []:
        if isinstance(c, dict) and c.get("symbol") == symbol:
            return c
    return None


def card_for_mode(card: dict, mode: str) -> dict | None:
    return card_view.options_card_view(card) if mode == "options" else card_view.stock_card_view(card)
