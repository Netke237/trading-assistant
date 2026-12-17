"""Volume step of the index-list pipeline: refreshes the sp500 list's liquidity column from yfinance.

Reads and writes go through app.data.index_lists (runtime file backend/data/index_lists/sp500.csv,
seed app/data/sp500.csv), so the nightly rewrite never touches a Git-tracked file. The entry point that
starts a run (membership, then this step, then follow-up ingestion) is index_lists_pipeline."""
from __future__ import annotations

import logging
import shutil
import threading
from datetime import datetime, timezone
from typing import Any

from app.data import index_lists

logger = logging.getLogger(__name__)

_PERIOD = "1mo"

# This is the unattended nightly cron path (sp500_scheduler.py calls
# start_update_task() with nobody watching stdout/logs in real time) — if
# yfinance has a bad night (rate-limited, outage, schema change) and most
# symbols come back with liquidity=0, writing that over the good existing
# CSV would silently degrade the sector heatmap / liquidity filters until
# someone notices. Abort the write instead and keep the last-known-good file.
_ZERO_LIQUIDITY_ABORT_THRESHOLD = 0.5

_state: dict[str, Any] = {
    "status": "idle",       # idle | running | done | failed
    "last_updated": None,
    "symbols_updated": 0,
    "error": None,
    "in_progress": False,
}
_lock = threading.Lock()


def get_update_state() -> dict:
    with _lock:
        return dict(_state)


def _yf_key(symbol: str) -> str:
    return symbol.replace(".", "-")


def _calc_dollar_vol(data: Any, key: str, single: bool) -> float:
    if single:
        closes  = data["Close"].dropna()
        volumes = data["Volume"].dropna()
    else:
        closes  = data[key]["Close"].dropna()
        volumes = data[key]["Volume"].dropna()
    if len(closes) == 0 or len(volumes) == 0:
        return 0.0
    return round(float((closes * volumes).mean()) / 1_000_000, 2)


def _fetch_liquidity(symbols: list[str]) -> dict[str, float]:
    import yfinance as yf

    yf_syms = [_yf_key(s) for s in symbols]
    sym_map  = {_yf_key(s): s for s in symbols}

    logger.info("sp500_update_service: downloading %s OHLCV for %d symbols", _PERIOD, len(yf_syms))
    data = yf.download(
        tickers=yf_syms,
        period=_PERIOD,
        auto_adjust=True,
        progress=False,
        group_by="ticker",
    )

    result: dict[str, float] = {}
    is_single = len(yf_syms) == 1
    for yf_sym in yf_syms:
        orig = sym_map[yf_sym]
        try:
            result[orig] = _calc_dollar_vol(data, yf_sym, is_single)
        except Exception as exc:
            logger.warning("sp500_update_service: %s — %s", orig, exc)
            result[orig] = 0.0

    zeros = [s for s, v in result.items() if v == 0.0]
    if zeros:
        logger.info("sp500_update_service: retrying %d zero-result symbols individually", len(zeros))
        for orig in zeros:
            yf_sym = _yf_key(orig)
            try:
                d = yf.download(yf_sym, period=_PERIOD, auto_adjust=True, progress=False)
                result[orig] = _calc_dollar_vol(d, yf_sym, True)
            except Exception:
                result[orig] = 0.0

    return result


def _set_state(**changes: Any) -> None:
    with _lock:
        _state.update(changes)


def try_begin() -> bool:
    """Claim the in-process "a run is in progress" flag; False when it is already taken."""
    with _lock:
        if _state.get("in_progress"):
            return False
        _state["in_progress"] = True
        return True


def abort_begin() -> None:
    """Give the flag back when a claimed run never started (lock busy, thread not created)."""
    _set_state(in_progress=False)


def mark_running() -> None:
    _set_state(status="running", in_progress=True, error=None)


def finish(result: dict) -> None:
    """Publish a finished run (``result`` as returned by :func:`run_volume_step`) and clear the flag."""
    if result.get("status") == "done":
        _set_state(status="done", last_updated=datetime.now(timezone.utc).isoformat(),
                   symbols_updated=result.get("updated", 0), error=None, in_progress=False)
    else:
        _set_state(status="failed", error=result.get("error"), in_progress=False)


def run_volume_step() -> dict:
    """The volume update over the current S&P list; touches no lock and not ``in_progress``.

    The caller holds the writer lock (the pipeline) or accepts the risk (``_run``). After the
    download the list is **re-read** and only the ``liquidity`` column is merged by symbol, so a
    membership write made while the download ran survives, and a symbol that arrived meanwhile
    keeps the liquidity it already has. Returns ``{"status": "done"|"failed", "updated", "error"}``.
    """
    try:
        source, rows = index_lists.load_rows_with_path("sp500")
        symbols = [r["symbol"] for r in rows]
        liquidity = _fetch_liquidity(symbols)

        zero_count = sum(1 for s in symbols if liquidity.get(s, 0.0) == 0.0)
        zero_fraction = (zero_count / len(symbols)) if symbols else 0.0

        if zero_fraction > _ZERO_LIQUIDITY_ABORT_THRESHOLD:
            # Fetch looks mostly-empty (yfinance outage/rate-limit/schema change)
            # — do not overwrite a good file with garbage. Nobody watches this
            # unattended path in real time, so this must be loud (logger.error)
            # and observable via get_update_state(), not a silent no-op.
            msg = (
                f"aborted write: {zero_count}/{len(symbols)} symbols "
                f"({zero_fraction:.0%}) returned liquidity=0 — looks like a bad "
                f"fetch, not real data. Left {source.name} untouched."
            )
            logger.error("sp500_update_service: %s", msg)
            return {"status": "failed", "updated": 0, "error": msg}

        # Pre-write backup: even a fetch that passes the sanity check above
        # could still be a partial/degraded update — keep one last-known-good
        # copy recoverable regardless (of the file that was read, runtime or seed).
        backup = index_lists.runtime_path("sp500").with_suffix(".csv.bak")
        if source.exists():
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, backup)

        # Re-read: the set of rows is whatever the list is NOW; only liquidity changes, by symbol.
        _, current = index_lists.load_rows_with_path("sp500")
        for row in current:
            if row["symbol"] in liquidity:
                row["liquidity"] = liquidity[row["symbol"]]
        index_lists.write_rows("sp500", current)

        updated = sum(1 for s in symbols if liquidity.get(s, 0) > 0)
        logger.info("sp500_update_service: done — %d/%d symbols have liquidity > 0", updated, len(symbols))
        return {"status": "done", "updated": updated, "error": None}
    except Exception as exc:
        logger.error("sp500_update_service: update failed — %s", exc, exc_info=True)
        return {"status": "failed", "updated": 0, "error": str(exc)}


def _run() -> None:
    """The volume step alone, with its status published. Takes no lock: the pipeline
    (``index_lists_pipeline``) is the entry point that does."""
    mark_running()
    finish(run_volume_step())


def start_update_task(mode: str = "manual", *, loop: Any = None, **options: Any) -> bool:
    """Start the Run pipeline (membership, volume, follow-up) in a background thread.

    Returns False when a run is already in progress or another process holds the writer lock.
    ``loop`` is the app's running event loop, for the follow-up ingestion."""
    from app.services import index_lists_pipeline
    return index_lists_pipeline.start_run(mode, loop=loop, **options) == "started"
