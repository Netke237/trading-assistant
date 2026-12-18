"""T3 (#904): quarterly EPS data path (network + cache + nightly) and the split list.

No network, no database: every fetch is patched. The split-data criteria of the plan
("Mandatory acceptance: the split-data path") are pinned here first.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest
import requests

from app.data import edgar
from app.data.edgar import ConceptSeries, PeriodFigure
from app.services.valuation import Split

FIX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def cache_dir(tmp_path, monkeypatch):
    d = tmp_path / "valuation_cache"
    monkeypatch.setattr(edgar, "VALUATION_CACHE_DIR", d)
    return d


@pytest.fixture
def acme() -> dict:
    return json.loads((FIX / "edgar_quarterly_acme.json").read_text())


# ---------------------------------------------------------------- EPS path

class _Facts:
    """Counts calls of the patched SEC fetch."""
    def __init__(self, facts):
        self.facts, self.calls = facts, 0

    def __call__(self, cik, timeout=30):
        self.calls += 1
        return self.facts


@pytest.fixture
def sec(monkeypatch, acme):
    f = _Facts(acme)
    monkeypatch.setattr(edgar, "ticker_to_cik", lambda s: "0000000001")
    monkeypatch.setattr(edgar, "fetch_company_facts", f)
    return f


def test_eps_fetch_then_cache_hit(sec):
    series, reason = edgar.get_eps_series("ACME", now=NOW)
    assert reason is None and series["eps"].quarters
    again, reason2 = edgar.get_eps_series("ACME", now=NOW + timedelta(hours=100))
    assert reason2 is None and sec.calls == 1
    assert [(q.end, q.val, q.first_filed) for q in again["eps"].quarters] == \
           [(q.end, q.val, q.first_filed) for q in series["eps"].quarters]
    assert isinstance(again["eps"].quarters[0], PeriodFigure)
    assert isinstance(again["eps"].quarters[0].val, Decimal)


def test_eps_stale_after_168_hours_refetches(sec):
    edgar.get_eps_series("ACME", now=NOW)
    edgar.get_eps_series("ACME", now=NOW + timedelta(hours=169))
    assert sec.calls == 2


def test_eps_cache_is_json_and_written_atomically(sec, cache_dir):
    edgar.get_eps_series("ACME", now=NOW)
    files = list(cache_dir.iterdir())
    assert [f.suffix for f in files] == [".json"]          # no leftover temp file
    json.loads(files[0].read_text())


def test_eps_timeout_gives_a_reason_and_caches_nothing(monkeypatch, cache_dir):
    monkeypatch.setattr(edgar, "ticker_to_cik", lambda s: "0000000001")

    def boom(*a, **k):
        raise requests.Timeout("slow")
    monkeypatch.setattr(edgar.requests, "get", boom)
    series, reason = edgar.get_eps_series("ACME", now=NOW)
    assert series is None and reason == "eps_fetch_failed"
    assert not cache_dir.exists() or not list(cache_dir.iterdir())


def test_eps_no_cik_reason(monkeypatch):
    monkeypatch.setattr(edgar, "ticker_to_cik", lambda s: None)
    assert edgar.get_eps_series("ZZZZ", now=NOW) == (None, "no_cik")


def test_eps_corrupt_cache_refetches(sec, cache_dir):
    edgar.get_eps_series("ACME", now=NOW)
    next(cache_dir.iterdir()).write_text("{not json")
    series, reason = edgar.get_eps_series("ACME", now=NOW)
    assert reason is None and sec.calls == 2


# ---------------------------------------------------------------- split path

def _frame(days, closes, splits):
    idx = pd.DatetimeIndex([pd.Timestamp(d, tz="America/New_York") for d in days])
    return pd.DataFrame({"Close": closes, "Stock Splits": splits}, index=idx)


class FakeTicker:
    """Stands in for yfinance.Ticker. `frame` is returned by history(); `.splits`
    always claims there are none (the hidden-failure trap the plan forbids)."""
    frame = None
    raises = None
    history_calls = 0
    forbidden_calls = 0
    history_kwargs = None

    def __init__(self, symbol):
        self.symbol = symbol

    def history(self, **kw):
        type(self).history_calls += 1
        type(self).history_kwargs = kw
        if type(self).raises:
            raise type(self).raises
        return type(self).frame

    @property
    def splits(self):
        type(self).forbidden_calls += 1
        return pd.Series(dtype=float)

    @property
    def actions(self):
        type(self).forbidden_calls += 1
        return pd.DataFrame()

    def get_splits(self, *a, **k):
        type(self).forbidden_calls += 1
        return pd.Series(dtype=float)


@pytest.fixture
def yf(monkeypatch):
    import yfinance
    FakeTicker.frame, FakeTicker.raises = None, None
    FakeTicker.history_calls = FakeTicker.forbidden_calls = 0
    monkeypatch.setattr(yfinance, "Ticker", FakeTicker)
    return FakeTicker


DAYS = ["2026-12-14", "2026-12-15", "2026-12-16"]
WITH_SPLIT = lambda: _frame(DAYS, [10.0, 10.5, 11.0], [0.0, 4.0, 0.0])
NO_SPLIT = lambda: _frame(DAYS, [10.0, 10.5, 11.0], [0.0, 0.0, 0.0])


def test_split_comes_from_history_frame_even_if_splits_property_is_empty(yf):
    yf.frame = WITH_SPLIT()
    got = edgar.get_splits("ACME", None, now=NOW)
    assert got == [Split(date(2026, 12, 15), 4.0)]
    assert yf.forbidden_calls == 0
    assert yf.history_calls == 1
    assert yf.history_kwargs == {"period": "max", "actions": True}


def test_reverse_split_ratio_convention(yf):
    yf.frame = _frame(DAYS, [10.0, 100.0, 101.0], [0.0, 0.1, 0.0])
    assert edgar.get_splits("ACME", None, now=NOW) == [Split(date(2026, 12, 15), 0.1)]


def test_empty_price_frame_is_unknown_and_not_cached(yf, cache_dir):
    yf.frame = pd.DataFrame()
    assert edgar.get_splits("ACME", None, now=NOW) is None
    assert not cache_dir.exists() or not list(cache_dir.iterdir())
    yf.frame = NO_SPLIT()          # the next call must fetch again, not read a cached []
    assert edgar.get_splits("ACME", None, now=NOW) == []
    assert yf.history_calls == 2


def test_raised_error_is_unknown_and_not_cached(yf, cache_dir):
    yf.raises = RuntimeError("yahoo down")
    assert edgar.get_splits("ACME", None, now=NOW) is None
    assert not cache_dir.exists() or not list(cache_dir.iterdir())


def test_non_empty_frame_without_split_rows_is_cached_empty_list(yf):
    yf.frame = NO_SPLIT()
    assert edgar.get_splits("ACME", None, now=NOW) == []
    assert edgar.get_splits("ACME", None, now=NOW + timedelta(hours=1)) == []
    assert yf.history_calls == 1


def test_frame_without_split_column_is_unknown(yf):
    yf.frame = pd.DataFrame({"Close": [1.0]},
                            index=pd.DatetimeIndex([pd.Timestamp("2026-12-16", tz="UTC")]))
    assert edgar.get_splits("ACME", None, now=NOW) is None


def test_split_cache_refetches_after_one_day_while_eps_cache_is_fresh(yf, sec):
    yf.frame = NO_SPLIT()
    edgar.get_eps_series("ACME", now=NOW)
    edgar.get_splits("ACME", None, now=NOW)
    later = NOW + timedelta(hours=25)
    edgar.get_eps_series("ACME", now=later)
    edgar.get_splits("ACME", None, now=later)
    assert sec.calls == 1                 # EPS still inside 168 h
    assert yf.history_calls == 2          # split list older than 1 day


def test_newer_raw_bar_forces_split_refetch(yf):
    """The 3-for-2 case: a cached empty list from before the split must be
    refetched once a raw bar on or after the fetch date exists."""
    yf.frame = NO_SPLIT()
    assert edgar.get_splits("ACME", date(2026, 12, 16), now=NOW) == []   # bar before fetch day: cached
    assert edgar.get_splits("ACME", date(2026, 12, 16), now=NOW + timedelta(hours=1)) == []
    assert yf.history_calls == 1
    yf.frame = _frame(DAYS, [10.0, 7.0, 7.1], [0.0, 1.5, 0.0])           # 3-for-2 appeared
    got = edgar.get_splits("ACME", date(2026, 12, 17), now=NOW + timedelta(hours=2))
    assert got == [Split(date(2026, 12, 15), 1.5)]
    assert yf.history_calls == 2


def test_failed_refetch_never_serves_the_old_cached_list(yf):
    yf.frame = NO_SPLIT()
    edgar.get_splits("ACME", None, now=NOW)
    yf.frame = pd.DataFrame()
    assert edgar.get_splits("ACME", date(2026, 12, 18), now=NOW + timedelta(hours=2)) is None


def test_force_refresh_bypasses_a_fresh_cache_and_stores_the_new_list(yf):
    """Ex-date morning: cache fetched on D (no split yet), newest bar D-1 -> normally reused."""
    yf.frame = NO_SPLIT()
    assert edgar.get_splits("ACME", None, now=NOW) == []
    assert edgar.get_splits("ACME", date(2026, 12, 16), now=NOW + timedelta(hours=1)) == []
    assert yf.history_calls == 1
    yf.frame = WITH_SPLIT()
    got = edgar.get_splits("ACME", date(2026, 12, 16), now=NOW + timedelta(hours=2), force_refresh=True)
    assert got == [Split(date(2026, 12, 15), 4.0)]
    assert yf.history_calls == 2
    assert edgar.get_splits("ACME", date(2026, 12, 16), now=NOW + timedelta(hours=3)) == got
    assert yf.history_calls == 2          # the forced result was cached


def test_failed_forced_fetch_is_unknown_never_the_cached_list_never_stored(yf):
    yf.frame = NO_SPLIT()
    assert edgar.get_splits("ACME", None, now=NOW) == []
    yf.frame = pd.DataFrame()
    assert edgar.get_splits("ACME", None, now=NOW + timedelta(hours=1), force_refresh=True) is None
    yf.frame = NO_SPLIT()
    assert edgar.get_splits("ACME", None, now=NOW + timedelta(hours=2)) == []   # old cache untouched, still valid


# ---------------------------------------------------------------- nightly hook

def test_prefetch_universe_fills_the_valuation_caches(sec, yf, cache_dir, monkeypatch):
    from app.services import fundamentals_store as fs

    async def fake_get_fundamentals(symbol, staleness_days=90, _session_maker=None):
        return object()
    monkeypatch.setattr(fs, "get_fundamentals", fake_get_fundamentals)
    yf.frame = NO_SPLIT()
    fs.prefetch_universe(["ACME"])
    names = sorted(p.name for p in cache_dir.iterdir())
    assert len(names) == 2 and any("eps" in n for n in names) and any("split" in n for n in names)
    assert fs.get_prefetch_status()["done"] >= 1


def test_prefetch_valuation_failure_does_not_fail_the_symbol(yf, monkeypatch):
    from app.services import fundamentals_store as fs

    async def fake_get_fundamentals(symbol, staleness_days=90, _session_maker=None):
        return object()
    monkeypatch.setattr(fs, "get_fundamentals", fake_get_fundamentals)

    def boom(symbol):
        raise RuntimeError("boom")
    monkeypatch.setattr(edgar, "prefetch_valuation_inputs", boom)
    fs.prefetch_universe(["ACME"])
    assert fs.get_prefetch_status()["failed"] == 0
