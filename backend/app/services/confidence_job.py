"""Nightly Options confidence job (OPTIONS-CONFIDENCE-NIGHTLY, #852).

Computes and caches the Options confidence of every nightly-universe symbol, for both
directions, every horizon and the ATR pairs a scan is likely to ask for, so the first
scan of the day finds it in ``confidence_cache`` instead of computing it.

Order per symbol: bring stored bars up to date, capture the cache generation (after
that step, which may itself evict), read the rows, compute. Writes use exactly the
scan's key (``scoring_mode="options"``) and its complete-history rule
(``services/confidence_history.py``).
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import date, datetime, timezone
from typing import Any

from app.data import confidence_cache, tiingo_budget
from app.database import AsyncSessionLocal
from app.scoring.signal_confidence import compute_confidence, load_backtest_cfg
from app.services import historical_store as hs
from app.services.confidence_history import has_complete_history, widest_window_start
from app.services.historical_store import get_bars
from app.services.ingestion_job import get_ingestion_state, nightly_universe
from app.services.scheduling_tz import MARKET_TZ

logger = logging.getLogger(__name__)

HORIZONS = ("Intraday", "Swing", "Position")
DIRECTIONS = ("Bullish", "Bearish")
_POLL_SECS = 60
_MAX_WAIT_SECS = 3 * 3600

_state: dict[str, Any] = {}
_task: asyncio.Task | None = None
_started_mono: float | None = None


def reset_state_for_tests() -> None:
    global _task, _started_mono
    _task = None
    _started_mono = None
    _state.clear()
    _state.update(
        status="idle", total=0, done=0, failed=0, no_data=0,
        current_symbol=None, started_at=None, elapsed_secs=0,
    )


reset_state_for_tests()


def get_state() -> dict:
    out = dict(_state)
    if _started_mono is not None and out["status"] in ("waiting", "running"):
        out["elapsed_secs"] = round(time.monotonic() - _started_mono)
    return out


def _is_busy() -> bool:
    return _state["status"] in ("waiting", "running") or (_task is not None and not _task.done())


def start_if_idle() -> bool:
    """Create the run as an asyncio task; False when one is already waiting or running."""
    global _task
    if _is_busy():
        return False
    _begin()
    _task = asyncio.create_task(run_confidence_job())
    return True


def _begin() -> None:
    global _started_mono
    _state.update(
        status="waiting", total=0, done=0, failed=0, no_data=0, current_symbol=None,
        started_at=datetime.now(timezone.utc).isoformat(), elapsed_secs=0,
    )
    _started_mono = time.monotonic()


def _default_pair(horizon: str) -> tuple[float, float]:
    bt = load_backtest_cfg(horizon)
    return float(bt["atr_mult_target"]), float(bt["atr_mult_stop"])


def _saved_options_pairs() -> dict[str, set[tuple[float, float]]]:
    """Complete ATR target/stop pairs of the saved Options scan schedules, per horizon."""
    from app.services.scan_schedule_store import scan_schedule_store
    out: dict[str, set[tuple[float, float]]] = {}
    for entry in scan_schedule_store.list():
        if not isinstance(entry, dict) or entry.get("mode") != "options":
            continue
        req = entry.get("resolved_request") or {}
        horizon = str(req.get("horizon", "")).title()
        target = req.get("confidence_atr_mult_target")
        stop = req.get("confidence_atr_mult_stop")
        if horizon not in HORIZONS or target is None or stop is None:
            continue
        try:
            out.setdefault(horizon, set()).add((float(target), float(stop)))
        except (TypeError, ValueError):
            continue
    return out


def _pairs_by_horizon() -> dict[str, list[tuple[float, float]]]:
    saved = _saved_options_pairs()
    out: dict[str, list[tuple[float, float]]] = {}
    for h in HORIZONS:
        pairs = {_default_pair(h)} | set(saved.get(h, ()))
        out[h] = sorted(pairs)
    return out


async def _read_rows(symbol: str, start: date, end: date) -> list[dict]:
    from app.services.history_basis import history_lock
    async with history_lock(symbol):
        async with AsyncSessionLocal() as db:
            return await hs._read_bars(symbol, start, end, db)


async def _wait_for_ingestion() -> bool:
    """True when ingestion is not running (any more); False after the 3 h cap."""
    waited = 0
    while get_ingestion_state().get("status") == "running":
        if waited >= _MAX_WAIT_SECS:
            return False
        await asyncio.sleep(_POLL_SECS)
        waited += _POLL_SECS
    return True


async def _do_symbol(symbol: str, pairs: dict[str, list[tuple[float, float]]],
                     start: date, end: date) -> bool:
    """False when the symbol has no stored rows."""
    # 1. Bring stored bars up to date, as the nightly caller of the Tiingo budget.
    with tiingo_budget.caller("nightly"):
        await get_bars(symbol, start, end, require_through=end)
    # 2. After step 1, which may itself evict this symbol's cached values.
    gen = confidence_cache.generation()
    # 3. The rows to compute from.
    rows = await _read_rows(symbol, start, end)
    if not rows:
        return False
    for horizon in HORIZONS:
        default = _default_pair(horizon)
        complete = has_complete_history(horizon, rows)
        for target, stop in pairs[horizon]:
            for direction in DIRECTIONS:
                res = await asyncio.to_thread(
                    compute_confidence, rows, direction=direction, horizon=horizon,
                    atr_mult_target=target, atr_mult_stop=stop,
                )
                if not complete:
                    continue
                value = {"confidence": res.confidence, "sample_size": res.sample_size}
                keys = [confidence_cache.cache_key(symbol, direction, horizon, target, stop,
                                                   scoring_mode="options")]
                if (target, stop) == default:
                    keys.append(confidence_cache.cache_key(symbol, direction, horizon, None, None,
                                                           scoring_mode="options"))
                for key in keys:
                    await confidence_cache.set_cached(key, value, bars_generation=gen)
    return True


async def run_confidence_job() -> None:
    global _started_mono
    if _state["status"] != "waiting":
        _begin()
    t0 = time.monotonic()
    try:
        if not await _wait_for_ingestion():
            _state["status"] = "skipped"
            logger.warning(
                "confidence_job: ingestion still running after %d h, run skipped", _MAX_WAIT_SECS // 3600,
            )
            return
        _state["status"] = "running"
        universe = await nightly_universe()
        _state["total"] = len(universe)
        pairs = _pairs_by_horizon()
        end = hs.last_settle_boundary().astimezone(MARKET_TZ).date()
        start = widest_window_start(end)
        for symbol in universe:
            _state["current_symbol"] = symbol
            try:
                if not await _do_symbol(symbol, pairs, start, end):
                    _state["no_data"] += 1
            except Exception as exc:
                _state["failed"] += 1
                logger.warning("confidence_job: %s failed — %s", symbol, exc)
            _state["done"] += 1
        _state["status"] = "completed"
    except Exception as exc:
        _state["status"] = "failed"
        logger.error("confidence_job: run failed — %s", exc)
    finally:
        _state["current_symbol"] = None
        _state["elapsed_secs"] = round(time.monotonic() - t0)
        _started_mono = None
        if _state["status"] == "completed":
            logger.info(
                "confidence_job: done %d, failed %d, no_data %d, %d s",
                _state["done"], _state["failed"], _state["no_data"], _state["elapsed_secs"],
            )
