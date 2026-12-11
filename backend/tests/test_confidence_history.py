"""OPTIONS-CONFIDENCE-NIGHTLY T1 (#854): Options confidence uses the configured
years of history, and a value computed on less than that is never cached.

The scan still scores, filters and picks contracts on its 441-day list; only the
confidence input is longer.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from unittest.mock import patch

import pytest

from app.services import historical_store as hs
from tests.test_adjustment_refresh import _conf_stub, _keys_for, conf_cache  # noqa: F401
from tests.test_scan_endpoint import (
    _MOCK_CANDLES, _enter_mock_patches, _force_passing_stock_score, _rr_test_chain,
)

# int(history_years * 252) + n_days, from scoring_rules.yaml's confidence_backtest.
MAX_BARS = {"Intraday": 2 * 252 + 5, "Swing": 4 * 252 + 10, "Position": 5 * 252 + 40}
SCAN_DAYS = int(1.75 * 252)  # the scan's own 441-day window


def _weekday_bars(start: date, end: date) -> list[dict]:
    days = (start + timedelta(days=i) for i in range((end - start).days + 1))
    return [{"time": d.isoformat(), "open": 185.0, "high": 186.0, "low": 184.0,
             "close": 185.0, "volume": 1_000_000}
            for d in days if d.weekday() < 5]


def _store(stored: list[dict], requests: list):
    """A get_bars over ``stored``: like the real one, it returns the requested range."""
    async def get_bars(symbol, start, end):
        requests.append((symbol, start, end))
        return [b for b in stored if start.isoformat() <= b["time"] <= end.isoformat()]
    return get_bars


# ── The window ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("horizon", ["Intraday", "Swing", "Position"])
def test_window_covers_max_bars(horizon):
    from app.services.confidence_history import window_start

    end = date(2026, 6, 10)
    start = window_start(horizon, end)

    assert (end - start).days == math.ceil(MAX_BARS[horizon] * 365 / 252) + 30
    # Enough sessions even after taking out ten exchange holidays a year.
    weekdays = len(_weekday_bars(start, end))
    holidays = math.ceil((end - start).days / 365 * 10)
    assert weekdays - holidays >= MAX_BARS[horizon]


def test_widest_window_is_the_earliest_of_the_three():
    from app.services.confidence_history import widest_window_start, window_start

    end = date(2026, 6, 10)
    assert widest_window_start(end) == min(window_start(h, end) for h in MAX_BARS)


@pytest.mark.parametrize("horizon", ["Intraday", "Swing", "Position"])
def test_history_is_complete_only_at_max_bars(horizon):
    from app.services.confidence_history import has_complete_history

    assert has_complete_history(horizon, [{}] * MAX_BARS[horizon])
    assert not has_complete_history(horizon, [{}] * (MAX_BARS[horizon] - 1))


def test_confidence_basis_is_b5():
    import app.data.confidence_cache as cc

    assert cc.BARS_BASIS_VERSION == "b5"


# ── The scan ─────────────────────────────────────────────────────────────────

def _scan(client, get_bars, calls: list, inputs: list):
    """POST /api/scan for AAPL; ``inputs`` collects the bars compute_confidence got.
    Returns (response, the score_stock mock)."""
    stub = _conf_stub(calls)

    def compute(bars, **kw):
        inputs.append(bars)
        return stub(bars, **kw)

    with _enter_mock_patches(price=185.0, candles=_MOCK_CANDLES, chain=_rr_test_chain(),
                             company="Co"), \
         patch("app.routers.scan.fetch_quotes", return_value={}), \
         patch("app.services.historical_store.get_bars", get_bars), \
         patch("app.routers.scan.compute_confidence", compute), \
         _force_passing_stock_score() as score:
        r = client.post("/api/scan", json={
            "universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing", "overrides": {},
        })
    assert r.status_code == 200, r.text
    return r, score


def _scored_lists(score) -> list[list[dict]]:
    return [c.args[3] if len(c.args) > 3 else c.kwargs["bars"] for c in score.call_args_list]


def test_scan_gives_confidence_the_long_list_and_scoring_the_441_day_list(client, conf_cache):
    from app.services.confidence_history import window_start

    today = date.today()
    stored = _weekday_bars(today - timedelta(days=2200), today)
    requests: list = []
    calls: list = []
    inputs: list = []

    r, score = _scan(client, _store(stored, requests), calls, inputs)

    long_start = window_start("Swing", today)
    assert requests == [("AAPL", long_start, today)]
    assert inputs == [[b for b in stored if b["time"] >= long_start.isoformat()]]
    assert len(inputs[0]) >= MAX_BARS["Swing"]

    short_start = (today - timedelta(days=SCAN_DAYS)).isoformat()
    short = [b for b in stored if b["time"] >= short_start]
    scored = _scored_lists(score)
    assert scored and all(bars == short for bars in scored)

    mem, db = _keys_for(conf_cache, "AAPL")
    assert len(mem) == len(db) == 1
    assert r.json()["candidates"][0]["symbol"] == "AAPL"


def test_scan_does_not_cache_when_only_441_days_are_stored(client, conf_cache):
    today = date.today()
    stored = _weekday_bars(today - timedelta(days=SCAN_DAYS), today)
    calls: list = []
    inputs: list = []

    r, _ = _scan(client, _store(stored, []), calls, inputs)

    assert inputs == [stored]                      # still computed ...
    assert r.json()["candidates"][0]["symbol"] == "AAPL"
    assert _keys_for(conf_cache, "AAPL") == ([], [])   # ... but not cached


def test_scan_provider_fallback_computes_from_candles_and_does_not_cache(client, conf_cache):
    """Stored bars all older than the 441-day window: a miss, as before."""
    today = date.today()
    stored = _weekday_bars(today - timedelta(days=1400), today - timedelta(days=SCAN_DAYS + 30))
    calls: list = []
    inputs: list = []

    _, score = _scan(client, _store(stored, []), calls, inputs)

    assert inputs == [_MOCK_CANDLES]
    assert all(bars == _MOCK_CANDLES for bars in _scored_lists(score))
    assert _keys_for(conf_cache, "AAPL") == ([], [])


# ── The prefetch ─────────────────────────────────────────────────────────────

async def _prefetch_one_year(monkeypatch, stored: list[dict]):
    requests: list = []
    seen: list[tuple[str, str, list]] = []

    def compute(bars, **kw):
        seen.append((kw["scoring_mode"], kw["horizon"], bars))
        return _conf_stub([])(bars)

    monkeypatch.setattr(hs, "get_bars", _store(stored, requests))
    monkeypatch.setattr(hs, "compute_confidence", compute)
    monkeypatch.setattr(hs, "_prefetch_state", {})
    await hs._run_prefetch(["SYM"], 1, 0)
    return requests, seen


def _modes_cached(cc) -> list[str]:
    mem, db = _keys_for(cc, "SYM")
    assert sorted(mem) == db
    return sorted(k.split("|")[4] for k in mem)


async def test_prefetch_one_year_gives_options_the_long_list(monkeypatch, conf_cache):
    from app.services.confidence_history import widest_window_start

    today = date.today()
    stored = _weekday_bars(today - timedelta(days=2200), today)

    requests, seen = await _prefetch_one_year(monkeypatch, stored)

    long_start = widest_window_start(today)
    assert requests == [("SYM", long_start, today)]
    long = [b for b in stored if b["time"] >= long_start.isoformat()]
    year = [b for b in stored if b["time"] >= (today - timedelta(days=365)).isoformat()]
    assert len(seen) == 12
    for mode, _, bars in seen:
        assert bars == (long if mode == "options" else year)
    assert _modes_cached(conf_cache) == ["options"] * 6 + ["stock"] * 6


async def test_prefetch_does_not_cache_options_on_short_history(monkeypatch, conf_cache):
    today = date.today()
    stored = _weekday_bars(today - timedelta(days=SCAN_DAYS), today)

    _, seen = await _prefetch_one_year(monkeypatch, stored)

    assert len(seen) == 12
    # 441 days is about 316 bars: under every horizon's max_bars. Stock caching is unchanged.
    assert _modes_cached(conf_cache) == ["stock"] * 6


async def test_prefetch_caches_each_options_horizon_by_its_own_max_bars(monkeypatch, conf_cache):
    today = date.today()
    # About 780 weekdays: enough for Intraday (509), not for Swing (1018) or Position (1300).
    stored = _weekday_bars(today - timedelta(days=1092), today)

    await _prefetch_one_year(monkeypatch, stored)

    mem, _ = _keys_for(conf_cache, "SYM")
    options = sorted(k.split("|")[2] for k in mem if k.split("|")[4] == "options")
    assert options == ["intraday", "intraday"]
