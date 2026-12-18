"""T12 (#913): `python -m app.cli.valuation_coverage`, the read-only valuation coverage count.

Fixed fixtures, one per reason. Prices live in a private SQLite file; the EPS and split
caches are real JSON files in a temp dir (written through edgar's own writer); every
network entry point is replaced by a counter so "no SEC or provider traffic" is checked
directly. Nothing touches the app database.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.cli import valuation_coverage as vc
from app.data import edgar
from app.data.edgar import ConceptSeries
from app.models.ohlcv_daily import OhlcvBase, OhlcvDailyModel
from app.services import valuation_section as vs
from app.services.valuation import Split
from tests.test_analyze_valuation import NEWEST, START, N_DAYS, _eps, _price
from tests.test_valuation import qfig, quarter_ends

FETCHED = datetime(2026, 12, 16, tzinfo=timezone.utc)   # after NEWEST: a cached split list is current


class World:
    def __init__(self, monkeypatch, tmp_path):
        self.tmp = tmp_path
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'ohlcv.db'}", poolclass=NullPool)
        self.maker = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)
        asyncio.run(self._create())
        monkeypatch.setattr(vs, "AsyncSessionLocal", self.maker)
        monkeypatch.setattr(edgar, "VALUATION_CACHE_DIR", tmp_path / "cache")
        self.traffic: list[str] = []

        def _trap(name):
            def f(*a, **k):
                self.traffic.append(name)
                raise AssertionError(f"network entry point {name} must not be used")
            return f
        monkeypatch.setattr(edgar, "ticker_to_cik", _trap("ticker_to_cik"))
        monkeypatch.setattr(edgar, "fetch_company_facts", _trap("fetch_company_facts"))
        monkeypatch.setattr(edgar, "_fetch_splits_from_history", _trap("fetch_splits"))
        self.monkeypatch = monkeypatch

    async def _create(self):
        async with self.engine.begin() as conn:
            await conn.run_sync(OhlcvBase.metadata.create_all)

    def prices(self, symbol, n=N_DAYS, start=START, price=_price, source="alpaca"):
        rows = [OhlcvDailyModel(symbol=symbol, date=start + timedelta(days=i), open=1, high=1, low=1,
                                close=round(price(i), 4), volume=1, source=source) for i in range(n)]

        async def _go():
            async with self.maker() as db:
                db.add_all(rows)
                await db.commit()
        asyncio.run(_go())

    def cache_eps(self, symbol, series):
        edgar._write_json_atomic(edgar._cache_path("eps", symbol),
                                 {"fetched_at": FETCHED.isoformat(), "series": edgar._series_to_json(series)})

    def cache_splits(self, symbol, splits):
        edgar._write_json_atomic(edgar._cache_path("splits", symbol), {
            "fetched_at": FETCHED.isoformat(), "splits": [[s.ex_date.isoformat(), s.ratio] for s in splits]})

    def stock(self, symbol, *, eps=None, splits=(), **price_kw):
        """A fully cached stock (normal unless a keyword says otherwise)."""
        self.prices(symbol, **price_kw)
        self.cache_eps(symbol, eps if eps is not None else _eps())
        if splits is not None:
            self.cache_splits(symbol, list(splits))

    def run(self, symbols, fetch=False):
        return asyncio.run(vc.collect(symbols, fetch=fetch))

    def cache_files(self):
        d = self.tmp / "cache"
        return sorted(p.name for p in d.glob("*")) if d.exists() else []


@pytest.fixture
def world(monkeypatch, tmp_path):
    return World(monkeypatch, tmp_path)


def test_a_normal_stock_gets_a_reading(world):
    world.stock("GOOD")
    r = world.run(["GOOD"])
    assert (r.total, r.readings, dict(r.reasons)) == (1, 1, {})


def test_every_no_valuation_reason_is_counted_once(world):
    world.stock("FEWQ", eps=_eps(n=3))
    world.stock("LOSS", eps=_eps(eps_of=lambda i: 0.5 if i < 8 else -0.4))
    world.stock("ZERO", eps=_eps(eps_of=lambda i: 1.0 if i < 9 else 0.0025))
    world.stock("RAW", n=20, start=NEWEST - timedelta(days=19), source="yfinance")   # non-raw rows excluded
    world.stock("NEWL", n=20, start=NEWEST - timedelta(days=19))                      # new listing: too few raw bars
    world.stock("NOSPL", splits=None)                                   # no split cache: unknown
    ex = START + timedelta(days=600)
    world.stock("INCON", price=lambda i: _price(i) * (1.0 if START + timedelta(days=i) < ex else 0.25))
    world.stock("STALE", eps=_eps(first="2022-03-31"))
    late = quarter_ends("2026-03-31", 4)
    world.stock("NOREAD", eps={"eps": ConceptSeries(quarters=[
        qfig(str(e), 1.0, str(NEWEST + timedelta(days=30))) for e in late])})
    world.stock("GOOD")
    syms = ["FEWQ", "LOSS", "ZERO", "RAW", "NEWL", "NOSPL", "INCON", "STALE", "NOREAD", "GOOD"]
    r = world.run(syms)
    assert r.total == 10 and r.readings == 1
    assert dict(r.reasons) == {
        "too_few_quarters": 1, "losing_money": 1, "near_zero": 1, "price_history_not_raw": 1,
        "thin_window": 1, "split_history_unknown": 1, "split_history_inconsistent": 1, "stale_eps": 1,
        "no_reading_today": 1}
    assert world.traffic == []


def test_an_unlisted_split_is_not_a_reading(world):
    ex = START + timedelta(days=600)
    world.stock("INCON", price=lambda i: _price(i) * (1.0 if START + timedelta(days=i) < ex else 0.25))
    r = world.run(["INCON"])
    assert r.readings == 0 and dict(r.reasons) == {"split_history_inconsistent": 1}


def test_a_cached_split_list_older_than_the_newest_price_is_unknown_not_empty(world):
    world.stock("OLD", splits=None)
    edgar._write_json_atomic(edgar._cache_path("splits", "OLD"), {
        "fetched_at": datetime(2026, 12, 1, tzinfo=timezone.utc).isoformat(), "splits": []})
    r = world.run(["OLD"])
    assert r.readings == 0 and dict(r.reasons) == {"split_history_unknown": 1}


def test_a_listed_split_is_still_a_reading(world):
    ex = START + timedelta(days=600)
    ends = quarter_ends("2023-09-30", 13)
    eps = {"eps": ConceptSeries(quarters=[
        qfig(str(e), (1.0 + 0.04 * i) * (1.0 if e + timedelta(days=35) <= ex else 0.5),
             str(e + timedelta(days=35))) for i, e in enumerate(ends)])}
    world.stock("SPL", eps=eps, splits=[Split(ex, 2.0)],
                price=lambda i: _price(i) * (1.0 if START + timedelta(days=i) < ex else 0.5))
    assert world.run(["SPL"]).readings == 1


def test_cache_only_never_touches_the_network_and_counts_a_missing_cache(world):
    world.prices("NEW")                                   # prices but no EPS cache at all
    r = world.run(["NEW"])
    assert r.readings == 0 and dict(r.reasons) == {"eps_fetch_failed": 1}
    assert world.traffic == []


def test_fetch_flag_uses_the_fetchers_and_separates_no_cik(world, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(vs, "get_eps_series", lambda s, **k: calls.append(("eps", s)) or (None, "no_cik"))
    monkeypatch.setattr(vs, "get_splits", lambda s, n=None, **k: calls.append(("splits", s)) or [])
    world.prices("FUND")
    r = world.run(["FUND"], fetch=True)
    assert dict(r.reasons) == {"no_cik": 1} and calls == [("eps", "FUND")]


def test_without_fetch_the_fetchers_are_not_called(world, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("fetch used without --fetch")
    world.stock("GOOD")
    world.monkeypatch.setattr(edgar, "get_eps_series", boom)
    world.monkeypatch.setattr(edgar, "get_splits", boom)
    assert world.run(["GOOD"]).readings == 1
    assert vs.get_eps_series is not boom        # the section's own names are restored after the run


def test_the_run_writes_nothing(world):
    world.stock("GOOD")
    world.stock("LOSS", eps=_eps(eps_of=lambda i: 0.5 if i < 8 else -0.4))
    before_files = world.cache_files()
    before_mtimes = {p.name: p.stat().st_mtime_ns for p in (world.tmp / "cache").glob("*")}

    async def snapshot():
        async with world.maker() as db:
            tables = (await db.execute(text("select name from sqlite_master order by name"))).all()
            rows = (await db.execute(text("select count(*) from ohlcv_daily"))).scalar()
        return tables, rows
    s1 = asyncio.run(snapshot())
    world.run(["GOOD", "LOSS", "NONE"])
    assert asyncio.run(snapshot()) == s1
    assert world.cache_files() == before_files
    assert {p.name: p.stat().st_mtime_ns for p in (world.tmp / "cache").glob("*")} == before_mtimes


def test_the_block_is_plain_numbers(world):
    world.stock("GOOD")
    world.stock("LOSS", eps=_eps(eps_of=lambda i: 0.5 if i < 8 else -0.4))
    out = vc.format_block(world.run(["GOOD", "LOSS"]), fetch=False)
    lines = out.splitlines()
    assert "Stocks checked: 2" in lines
    assert "Got a valuation reading: 1" in lines
    assert "Got no valuation reading: 1" in lines
    for label in ("No company filings (no CIK)", "Too few reported quarters", "Losing money",
                  "Earnings near zero", "Price history not raw", "Split history unknown",
                  "Split history inconsistent", "Earnings report too old", "No reading for today's price"):
        assert any(l.strip().startswith(label + ":") for l in lines), label
    assert "  Losing money: 1" in lines
    assert "  Too few reported quarters: 0" in lines
    assert "nothing fetched" in lines[0].lower()


def test_an_unlisted_reason_code_is_shown_with_its_code(world):
    r = vc.Coverage(total=2, readings=1, reasons={"thin_window": 1})
    assert "  thin_window: 1" in vc.format_block(r, fetch=True).splitlines()


def test_main_uses_the_given_symbols_and_prints_the_block(world, capsys, monkeypatch):
    world.stock("GOOD")
    monkeypatch.setattr(vc, "_check_database", lambda: None)
    assert vc.main(["--symbols", "GOOD,good"]) == 0
    out = capsys.readouterr().out
    assert "Stocks checked: 1" in out and "Got a valuation reading: 1" in out
