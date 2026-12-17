"""T4 (#905): raw price reader and the `valuation` section of POST /api/analyze-stock.

Seam 1: through the endpoint, with the SEC and split fetches patched (no network) and
a private SQLite file for `ohlcv_daily` (no writes to the app database).
Ratio convention (yfinance): 4-for-1 = 4.0, 1-for-10 = 0.1.
"""
from __future__ import annotations

import asyncio
import math
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.data.edgar import ConceptSeries
from app.models.ohlcv_daily import OhlcvBase, OhlcvDailyModel
from app.routers import stock_scan as ss
from app.services import valuation_section as vs
from app.services.valuation import Split
from tests.test_stock_scan_earnings_veto import _in, client, lookups  # noqa: F401 -- fixtures
from tests.test_valuation import D, qfig, quarter_ends

NEWEST = date(2026, 12, 14)
N_DAYS = 1095
START = NEWEST - timedelta(days=N_DAYS - 1)


def _price(i: int) -> float:
    return 25 + 3 * math.sin(i / 9)


def _eps(eps_of=lambda i: 1.0 + 0.04 * i, n=13, first="2023-09-30", lag=35) -> dict:
    ends = quarter_ends(first, n)
    return {"eps": ConceptSeries(quarters=[qfig(str(e), eps_of(i), str(e + timedelta(days=lag)))
                                           for i, e in enumerate(ends)])}


class Env:
    """Private DB plus patched fetches for one test."""

    def __init__(self, monkeypatch, tmp_path):
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'ohlcv.db'}", poolclass=NullPool)
        self.maker = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)
        asyncio.run(self._create())
        monkeypatch.setattr(vs, "AsyncSessionLocal", self.maker)
        self.eps = (_eps(), None)
        self.splits: object = []
        self.split_calls: list = []
        self.forced: list = []                 # replies to a forced (cache-bypassing) split fetch
        self.live: float | None = None         # live quote; None = the last seeded close
        self.last_close: float | None = None
        monkeypatch.setattr(vs, "get_eps_series", lambda sym, **k: self.eps)

        def _get_splits(sym, newest=None, **k):
            self.split_calls.append((sym, newest, bool(k.get("force_refresh"))))
            if k.get("force_refresh"):
                reply = self.forced.pop(0) if self.forced else self.splits
                if isinstance(reply, Exception):
                    raise reply
                return reply
            if isinstance(self.splits, Exception):
                raise self.splits
            return self.splits
        monkeypatch.setattr(vs, "get_splits", _get_splits)
        monkeypatch.setattr(ss, "fetch_quotes", lambda syms: {
            s: {"last": self.live if self.live is not None else self.last_close} for s in syms})
        self.monkeypatch = monkeypatch

    async def _create(self):
        async with self.engine.begin() as conn:
            await conn.run_sync(OhlcvBase.metadata.create_all)

    def seed(self, symbol="TEST", n=N_DAYS, start=START, price=_price, source="alpaca", **extra):
        rows = [OhlcvDailyModel(symbol=symbol, date=start + timedelta(days=i), open=1, high=1, low=1,
                                close=Decimal(str(round(price(i), 4))), volume=1, source=source, **extra)
                for i in range(n)]

        self.last_close = round(price(n - 1), 4)
        async def _go():
            async with self.maker() as db:
                db.add_all(rows)
                await db.commit()
        asyncio.run(_go())


@pytest.fixture
def env(monkeypatch, tmp_path):
    return Env(monkeypatch, tmp_path)


def _post(client, symbol="TEST", **extra):
    body = {"symbol": symbol, "direction": "Bullish", "horizon": "Position",
            "strategy": "pullback_ema", **extra}
    r = client.post("/api/analyze-stock", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _val(client, **kw):
    return _post(client, **kw)["valuation"]


# ----------------------------------------------------------------- the reader

def test_reader_returns_only_raw_alpaca_and_tiingo_closes(env):
    env.seed(n=3, start=D("2026-01-05"), source="alpaca")
    env.seed(n=3, start=D("2026-01-10"), source="tiingo")
    env.seed(n=2, start=D("2026-01-20"), source="yfinance")
    env.seed(n=2, start=D("2026-01-25"), source="tiingo_legacy")
    env.seed(n=1, start=D("2026-01-30"), source=None)
    env.seed(symbol="OTHER", n=4, start=D("2026-01-05"), source="alpaca")
    bars, non_raw = asyncio.run(vs.read_raw_bars("test"))
    assert [b.day for b in bars] == [D("2026-01-05") + timedelta(d) for d in (0, 1, 2)] + \
                                    [D("2026-01-10") + timedelta(d) for d in (0, 1, 2)]
    assert non_raw == 5


def test_reader_never_uses_adj_or_split_factor(env):
    env.seed(n=3, start=D("2026-01-05"), price=lambda i: 40.0,
             adj_factor=Decimal("0.5"), split_factor=Decimal("4.0"))
    bars, _ = asyncio.run(vs.read_raw_bars("TEST"))
    assert [b.close for b in bars] == [40.0, 40.0, 40.0]


# ------------------------------------------------------------- through the API

def test_normal_symbol_gets_lines_and_a_percentile(client, lookups, env):
    env.seed()
    v = _val(client)
    assert v["available"] is True and v["reason"] is None
    assert v["price_as_of"] == NEWEST.isoformat()
    assert v["stale_eps"] is False and v["eps_as_of"] is not None
    assert v["latest_ttm_eps"] is not None and v["latest_ttm_eps"] > 0
    assert [w["years"] for w in v["windows"]] == [1, 3, 5]
    one = v["windows"][0]
    assert one["available"] and one["points"] and one["readings"] > 0
    p = one["points"][-1]
    assert p["cheap"] < p["fair"] < p["rich"]
    assert all(q["pe"] > 0 and q["cheap"] > 0 for w in v["windows"] for q in w["points"])
    assert 0 <= v["percentile"]["richer_than"] <= 1
    assert v["splits"] == []
    assert "not a price target" in v["note"]


def test_pe_uses_the_raw_close_not_the_adjustment_factor(client, lookups, env):
    env.seed(adj_factor=Decimal("0.5"), split_factor=Decimal("4.0"))
    v = _val(client)
    last = v["windows"][0]["points"][-1]
    assert last["pe"] == pytest.approx(_price(N_DAYS - 1) / v["latest_ttm_eps"], rel=1e-3)


def test_amzn_style_near_zero_earnings_is_unavailable(client, lookups, env):
    env.eps = (_eps(eps_of=lambda i: 1.0 if i < 9 else 0.0025), None)
    env.seed()
    v = _val(client)
    assert v["available"] is False and v["reason"] == "near_zero"
    assert "close to zero" in v["reason_text"]
    assert v["windows"] == [] and v["percentile"] is None


def test_hims_style_losses_is_unavailable(client, lookups, env):
    env.eps = (_eps(eps_of=lambda i: 0.5 if i < 8 else -0.4), None)
    env.seed()
    v = _val(client)
    assert v["available"] is False and v["reason"] == "losing_money"
    assert v["windows"] == []


def test_a_listed_split_keeps_the_pe_continuous(client, lookups, env):
    ex = START + timedelta(days=600)
    env.seed(price=lambda i: _price(i) * (1.0 if START + timedelta(days=i) < ex else 0.5))
    # the business is unchanged: EPS first filed on/before the ex-date is pre-split, later EPS is post-split
    ends = quarter_ends("2023-09-30", 13)
    env.eps = ({"eps": ConceptSeries(quarters=[
        qfig(str(e), (1.0 + 0.04 * i) * (1.0 if e + timedelta(days=35) <= ex else 0.5),
             str(e + timedelta(days=35))) for i, e in enumerate(ends)])}, None)
    env.splits = [Split(ex, 2.0)]
    v = _val(client)
    assert v["available"] is True
    assert v["splits"] == [{"ex_date": ex.isoformat(), "ratio": 2.0}]
    pes = [q["pe"] for q in v["windows"][-1]["points"]]
    assert max(pes) / min(pes) < 2.5           # a missed restatement would give a 2x step
    # the newest bar must have been asked with its date (a split since the fetch is refetched)
    assert env.split_calls[-1] == ("TEST", NEWEST, False)


def test_an_unlisted_split_is_inconsistent_not_a_number(client, lookups, env):
    ex = START + timedelta(days=600)
    env.seed(price=lambda i: _price(i) * (1.0 if START + timedelta(days=i) < ex else 0.25))
    env.splits = []
    v = _val(client)
    assert v["available"] is False and v["reason"] == "split_history_inconsistent"
    assert v["windows"] == []


@pytest.mark.parametrize("failure", [None, RuntimeError("yfinance down")])
def test_a_failed_split_fetch_is_unavailable_never_as_reported(client, lookups, env, failure):
    env.seed()
    env.splits = failure                       # None = T3's "split history unknown"; or a raise
    v = _val(client)
    assert v["available"] is False and v["reason"] == "split_history_unknown"
    assert "split history" in v["reason_text"]
    assert v["windows"] == [] and v["percentile"] is None and v["latest_ttm_eps"] is None


def test_no_cik_ticker(client, lookups, env):
    env.eps = (None, "no_cik")
    env.seed()
    v = _val(client)
    assert v["available"] is False and v["reason"] == "no_cik"


def test_etf_has_no_filings(client, lookups, env):
    env.eps = (None, "no_cik")
    env.seed(symbol="ARKK")
    v = _val(client, symbol="ARKK")
    assert v["available"] is False and v["reason"] == "no_cik"


def test_index_is_unavailable_without_any_fetch(client, lookups, env, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("an index must not trigger a fetch")
    monkeypatch.setattr(vs, "get_eps_series", boom)
    env.seed(symbol="SPX")
    v = _val(client, symbol="SPX")
    assert v["available"] is False and v["reason"] == "index"
    assert env.split_calls == []


def test_a_failed_eps_fetch_is_unavailable(client, lookups, env):
    env.eps = (None, "eps_fetch_failed")
    env.seed()
    v = _val(client)
    assert v["available"] is False and v["reason"] == "eps_fetch_failed"
    assert "SEC" in v["reason_text"]


def test_an_eps_lookup_that_raises_is_unavailable_and_the_card_survives(client, lookups, env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(vs, "get_eps_series", boom)
    env.seed()
    data = _post(client)
    assert data["valuation"]["available"] is False and data["valuation"]["reason"] == "eps_fetch_failed"
    assert data["stock_status"] == "PASS"


def test_stale_eps(client, lookups, env):
    env.eps = (_eps(first="2022-03-31"), None)     # newest report filed in 2024
    env.seed()
    v = _val(client)
    assert v["available"] is False and v["reason"] == "stale_eps" and v["stale_eps"] is True
    assert v["eps_as_of"] is not None and v["windows"] == []


def test_thin_window_is_unavailable(client, lookups, env):
    # four quarters, the fourth filed 10 days before the newest bar: far fewer readings than min_bars
    ends = quarter_ends("2026-03-31", 4)
    env.eps = ({"eps": ConceptSeries(quarters=[qfig(str(e), 1.0, str(NEWEST - timedelta(days=10))) for e in ends])}, None)
    env.seed()
    v = _val(client)
    assert v["available"] is False and v["reason"] == "thin_window"


def test_too_few_raw_bars_and_nothing_excluded_says_thin_window(client, lookups, env):
    env.seed(n=20, start=NEWEST - timedelta(days=19))      # a new listing: nothing non-raw was stored
    v = _val(client)
    assert v["available"] is False and v["reason"] == "thin_window"
    assert env.split_calls == []


def test_too_few_raw_bars_with_non_raw_rows_excluded_says_price_history_not_raw(client, lookups, env):
    env.seed(n=20, start=NEWEST - timedelta(days=19))
    env.seed(n=5, start=NEWEST - timedelta(days=60), source="yfinance")
    v = _val(client)
    assert v["available"] is False and v["reason"] == "price_history_not_raw"
    assert env.split_calls == []


def test_yfinance_rows_are_never_readings(client, lookups, env):
    env.seed(source="yfinance")                    # adjusted closes: not raw
    v = _val(client)
    assert v["available"] is False and v["reason"] == "price_history_not_raw"


def test_non_raw_rows_before_the_raw_run_are_excluded_and_counted(client, lookups, env):
    env.seed(symbol="TEST", n=200, start=START - timedelta(days=200), price=lambda i: 3.0, source="yfinance")
    env.seed()
    v = _val(client)
    assert v["available"] is True and v["non_raw_bars"] == 200
    five = v["windows"][-1]["points"]
    assert min(p["day"] for p in five) >= START.isoformat()
    assert all(p["pe"] > 3 for p in five)           # a 3.0 close would give a P/E under 1


def test_the_score_and_status_are_the_same_with_and_without_valuation(client, lookups, env, monkeypatch):
    env.seed()
    with_val = _post(client)
    assert with_val["valuation"]["available"] is True

    async def _none(symbol, *, is_index, live_price=None):
        return None
    monkeypatch.setattr(ss, "build_valuation", _none)
    without = _post(client)
    assert without["valuation"] is None
    for key in ("stock_score", "stock_status", "gate_flags", "earnings_days", "earnings_veto",
                "earnings_hold", "rules", "cell_verdict", "strategy", "price"):
        assert with_val[key] == without[key], key
    assert {k for k in with_val if k != "valuation"} == {k for k in without if k != "valuation"}


def test_an_unavailable_valuation_does_not_change_the_card_either(client, lookups, env):
    env.seed()
    ok = _post(client)
    env.splits = None
    bad = _post(client)
    assert bad["valuation"]["available"] is False
    for key in ("stock_score", "stock_status", "gate_flags"):
        assert ok[key] == bad[key], key


# ------------------------------------------- F1: live price jumps off the last raw close

EX = NEWEST + timedelta(days=1)         # ex-date is today; the newest raw bar is yesterday


def _pre_split_world(env):
    env.seed()                           # raw bars all on the pre-split basis, newest = NEWEST
    ends = quarter_ends("2023-09-30", 13)
    env.eps = ({"eps": ConceptSeries(quarters=[
        qfig(str(e), 1.0 + 0.04 * i, str(e + timedelta(days=35))) for i, e in enumerate(ends)])}, None)
    env.splits = []                      # cached list written before the split was published
    env.live = env.last_close / 2        # the 2-for-1 is live today


def test_live_price_half_the_last_close_refetches_and_restates(client, lookups, env):
    _pre_split_world(env)
    env.forced = [[Split(EX, 2.0)]]
    v = _val(client)
    assert v["available"] is True
    assert v["splits"] == [{"ex_date": EX.isoformat(), "ratio": 2.0}]
    assert [c[2] for c in env.split_calls] == [False, True]
    ttm_unrestated = sum(1.0 + 0.04 * i for i in range(9, 13))
    assert v["latest_ttm_eps"] == pytest.approx(ttm_unrestated / 2)       # EPS on the post-split basis
    w = v["windows"][-1]
    last = max(w["points"], key=lambda p: p["day"])
    assert last["cheap"] < last["fair"] < last["rich"]
    assert last["fair"] == pytest.approx(env.live, rel=0.5)               # lines near the live price, not 2x it


def test_jump_still_unexplained_after_refetch_is_split_history_inconsistent(client, lookups, env):
    _pre_split_world(env)
    env.forced = [[]]
    v = _val(client)
    assert v["available"] is False and v["reason"] == "split_history_inconsistent"
    assert v["windows"] == [] and v["percentile"] is None and v["latest_ttm_eps"] is None
    assert "split" in v["reason_text"]


def test_jump_explained_only_by_an_old_split_is_still_inconsistent(client, lookups, env):
    _pre_split_world(env)
    env.forced = [[Split(NEWEST - timedelta(days=400), 2.0)]]      # ex-date before the last raw bar
    assert _val(client)["reason"] == "split_history_inconsistent"


@pytest.mark.parametrize("failure", [None, RuntimeError("yahoo down")])
def test_failed_forced_fetch_is_split_history_unknown(client, lookups, env, failure):
    _pre_split_world(env)
    env.forced = [failure]
    v = _val(client)
    assert v["available"] is False and v["reason"] == "split_history_unknown"
    assert [c[2] for c in env.split_calls] == [False, True]


def test_a_normal_five_percent_day_makes_no_extra_fetch(client, lookups, env):
    env.seed()
    env.live = env.last_close * 1.05
    v = _val(client)
    assert v["available"] is True
    assert [c[2] for c in env.split_calls] == [False]


def test_reverse_split_morning_is_explained_by_the_listed_ratio(client, lookups, env):
    _pre_split_world(env)
    env.live = env.last_close * 10       # 1-for-10 today
    env.forced = [[Split(EX, 0.1)]]
    v = _val(client)
    assert v["available"] is True and v["splits"] == [{"ex_date": EX.isoformat(), "ratio": 0.1}]
