"""INDEX-LISTS-AUTO-UPDATE T2: membership service, parsers and safety rules (plan 3.2, 3.3).

No network: pages come from saved-page fixtures (tests/fixtures/wikipedia_*) or from pages built
here, and the fetch function and the yfinance lookup are passed in.
"""
from __future__ import annotations

import csv
import html as html_lib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from app.data import index_lists, sector_map
from app.services import index_membership_service as ims

FIX = Path(__file__).parent / "fixtures"
T0 = datetime(2026, 12, 14, 4, 0, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


def _fixture(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def _tickers(n: int, prefix: str = "") -> list[str]:
    return [prefix + chr(65 + i // 676 % 26) + chr(65 + i // 26 % 26) + chr(65 + i % 26) for i in range(n)]


# ── parsers on saved pages ───────────────────────────────────────────────────

def test_sp500_fixture_parses_symbol_name_sector_industry():
    rows = {r["symbol"]: r for r in ims.parse_sp500(_fixture("wikipedia_sp500_constituents_membership.html"))}
    assert len(rows) == 12
    assert rows["MMM"]["name"] == "3M"
    assert rows["MMM"]["sector"] == "Industrials"
    assert rows["MMM"]["industry"] == "Industrial Conglomerates"
    assert rows["BRK.B"]["symbol"] == "BRK.B"          # dot spelling
    assert rows["AAPL"]["sector"] == "Technology"      # GICS "Information Technology" -> canonical
    assert rows["JPM"]["sector"] == "Financials"


def test_ndx100_fixture_parses_icb_subsector_as_industry():
    rows = {r["symbol"]: r for r in ims.parse_ndx100(_fixture("wikipedia_ndx100_constituents_excerpt.html"))}
    assert len(rows) == 8
    assert rows["ADBE"]["name"] == "Adobe Inc."
    assert rows["ADBE"]["industry"] == "Software"
    assert rows["AMD"]["industry"] == "Semiconductors"


def test_dow30_fixture_parses_by_header_name_not_position():
    rows = ims.parse_dow30(_fixture("wikipedia_dow30_constituents.html"))
    assert len(rows) == 30
    by = {r["symbol"]: r for r in rows}
    assert by["MMM"]["name"] == "3M"                   # Company is column 0, Symbol column 2
    ims.validate_fetched("dow30", rows)                # the real page passes rule 1


def test_parser_rejects_page_without_constituents_table():
    with pytest.raises(ims.FetchRejected, match="constituents"):
        ims.parse_sp500("<html><body><table id='other'><tr><td>x</td></tr></table></body></html>")


def test_parser_rejects_missing_required_column():
    page = "<table id='constituents'><tr><th>Symbol</th><th>Security</th></tr><tr><td>AAA</td><td>A</td></tr></table>"
    with pytest.raises(ims.FetchRejected, match="GICS Sector"):
        ims.parse_sp500(page)


def test_parser_rejects_unmapped_sp500_sector():
    page = _sp_page([("AAA", "A Inc", "Space Mining", "Asteroids")])
    with pytest.raises(ims.FetchRejected, match="Space Mining"):
        ims.parse_sp500(page)


# ── fetch validation (rule 1) ────────────────────────────────────────────────

def _fetched(name: str, n: int, prefix: str = ""):
    return [{"symbol": s, "name": s, "sector": "Energy", "industry": ""} for s in _tickers(n, prefix)]


@pytest.mark.parametrize("name,n,ok", [
    ("sp500", 494, False), ("sp500", 495, True), ("sp500", 510, True), ("sp500", 511, False),
    ("ndx100", 97, False), ("ndx100", 98, True), ("ndx100", 105, True), ("ndx100", 106, False),
    ("dow30", 29, False), ("dow30", 30, True), ("dow30", 31, False),
])
def test_row_count_ranges(name, n, ok):
    rows = _fetched(name, n)
    if ok:
        ims.validate_fetched(name, rows)
    else:
        with pytest.raises(ims.FetchRejected, match="rows"):
            ims.validate_fetched(name, rows)


@pytest.mark.parametrize("bad", ["abc", "ABCDEF", "AB1", "BRK.BB", "BRK-B", "", "A B"])
def test_bad_ticker_rejects_the_fetch(bad):
    rows = _fetched("dow30", 30)
    rows[3]["symbol"] = bad
    with pytest.raises(ims.FetchRejected, match="ticker"):
        ims.validate_fetched("dow30", rows)


def test_duplicate_ticker_rejects_the_fetch():
    rows = _fetched("dow30", 30)
    rows[5]["symbol"] = rows[4]["symbol"]
    with pytest.raises(ims.FetchRejected, match="duplicate"):
        ims.validate_fetched("dow30", rows)


def test_http_error_is_a_rejection_not_a_crash(world):
    def boom(url):
        raise httpx.HTTPStatusError("403", request=httpx.Request("GET", url), response=httpx.Response(403))
    res = ims.refresh("manual", fetch=boom, now=T0)
    assert {o.status for o in res.lists.values()} == {"rejected"}
    assert all("403" in o.reason for o in res.lists.values())
    assert world.stored("dow30") == world.initial["dow30"]


# ── world: stored lists + served pages ───────────────────────────────────────

def _cell(v):
    return html_lib.escape(v)


def _sp_page(rows):
    body = "".join(f"<tr><td>{_cell(s)}</td><td>{_cell(n)}</td><td>{_cell(sec)}</td><td>{_cell(ind)}</td>"
                   f"<td>HQ</td><td>2000-01-01</td></tr>" for s, n, sec, ind in rows)
    return ("<table id='constituents'><tr><th>Symbol</th><th>Security</th><th>GICS Sector</th>"
            "<th>GICS Sub-Industry</th><th>Headquarters Location</th><th>Date added</th></tr>" + body + "</table>")


def _ndx_page(rows):
    body = "".join(f"<tr><td>{_cell(s)}</td><td>{_cell(n)}</td><td>ISIN</td><td>{_cell(ind1)}</td>"
                   f"<td>{_cell(ind2)}</td></tr>" for s, n, ind1, ind2 in rows)
    return ("<table id='constituents'><tr><th>Ticker</th><th>Company</th><th>ISIN</th>"
            "<th>ICB Industry [ 2 ]</th><th>ICB Subsector [ 2 ]</th></tr>" + body + "</table>")


def _dow_page(rows):
    body = "".join(f"<tr><td>{_cell(n)}</td><td>NYSE</td><td>{_cell(s)}</td><td>ISIN</td><td>{_cell(sec)}</td>"
                   f"<td>2000-01-01</td><td></td></tr>" for s, n, sec in rows)
    return ("<table id='constituents'><tr><th>Company</th><th>Exchange</th><th>Symbol</th><th>ISIN</th>"
            "<th>Sector</th><th>Date added</th><th>Notes</th></tr>" + body + "</table>")


class World:
    """Stored runtime lists plus the member specs the fake Wikipedia currently serves."""

    def __init__(self):
        self.sp = [(s, f"{s} Corp", "Energy", "Oil") for s in _tickers(500)]
        self.ndx = [(s, f"{s} Inc", "Technology", "Software") for s in _tickers(100, "N")]
        self.dow = [(s, f"{s} Co", "Industrials") for s in _tickers(30, "D")]
        index_lists.write_rows("sp500", [
            {"symbol": s, "sector": "Energy", "liquidity": "7.5", "name": n, "industry": ind} for s, n, _, ind in self.sp])
        index_lists.write_rows("ndx100", [
            {"symbol": s, "sector": "Technology", "liquidity": "", "name": n, "industry": ind} for s, n, _, ind in self.ndx])
        index_lists.write_rows("dow30", [
            {"symbol": s, "sector": "Industrials", "liquidity": "", "name": n, "industry": ""} for s, n, _ in self.dow])
        self.initial = {n: self.stored(n) for n in index_lists.LIST_NAMES}
        self.calls: list[str] = []

    def stored(self, name):
        return index_lists.load_rows(name)

    def members(self, name):
        return [r["symbol"] for r in self.stored(name)]

    def fetch(self, url):
        self.calls.append(url)
        if url == ims.PAGE_URLS["sp500"]:
            return _sp_page(self.sp)
        if url == ims.PAGE_URLS["ndx100"]:
            return _ndx_page(self.ndx)
        if url == ims.PAGE_URLS["dow30"]:
            return _dow_page(self.dow)
        raise AssertionError(url)

    # change helpers (the page changes, the stored list does not)
    def sp_swap(self, k, tag="X"):
        self.sp = self.sp[k:] + [(f"{tag}{s[1:]}", f"{tag}{s} Corp", "Energy", "Oil") for s in _tickers(k, "")]

    def dow_swap(self, old, new):
        self.dow = [(new, f"{new} Co", "Industrials") if s == old else (s, n, sec) for s, n, sec in self.dow]


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(index_lists, "SEED_DIR", tmp_path / "seed")
    (tmp_path / "seed").mkdir()
    monkeypatch.setattr(index_lists, "RUNTIME_DIR", tmp_path / "runtime")
    monkeypatch.setattr(sector_map, "_OVERRIDES_CSV", tmp_path / "sector_overrides.csv")
    monkeypatch.setattr(ims, "SETTINGS_YAML", tmp_path / "settings.yaml")
    sector_map._symbol_to_raw_sector.cache_clear()
    sector_map._seen_mtimes = None

    def no_network(*a, **k):
        raise AssertionError("network used in a test")
    monkeypatch.setattr(httpx, "get", no_network)
    monkeypatch.setattr(ims, "yfinance_sector", lambda sym: None)       # the real one would use the network
    w = World()
    yield w
    sector_map._symbol_to_raw_sector.cache_clear()
    sector_map._seen_mtimes = None


def _no_yf(sym):
    raise AssertionError(f"yfinance asked for {sym}")


# ── change limit (rule 2) ────────────────────────────────────────────────────

def test_change_over_limit_is_held_and_nothing_is_written(world):
    world.sp_swap(11)                       # 22 changes > 20
    res = ims.refresh("manual", fetch=world.fetch, yf_sector=_no_yf, now=T0)
    o = res.lists["sp500"]
    assert o.status == "held"
    assert len(o.added) == 11 and len(o.removed) == 11
    assert world.stored("sp500") == world.initial["sp500"]


def test_change_at_limit_is_applied_by_a_manual_run(world):
    world.sp_swap(10)                       # 20 changes = limit
    res = ims.refresh("manual", fetch=world.fetch, now=T0)
    assert res.lists["sp500"].status == "applied"
    assert set(world.members("sp500")) == {s for s, *_ in world.sp}


@pytest.mark.parametrize("swaps,status", [(2, "applied"), (3, "held")])
def test_dow_limit_is_four_changes(world, swaps, status):
    ds = _tickers(30, "D")
    for i in range(swaps):
        world.dow_swap(ds[i], "ZZ" + chr(65 + i))
    res = ims.refresh("manual", fetch=world.fetch, now=T0)
    assert res.lists["dow30"].status == status


def test_nasdaq_limit_is_twelve_changes(world):
    world.ndx = world.ndx[6:] + [(f"M{s[1:]}", "n", "Technology", "Software") for s in _tickers(6, "")]
    assert ims.refresh("manual", fetch=world.fetch, now=T0).lists["ndx100"].status == "applied"   # 12
    world.ndx = world.ndx[7:] + [(f"K{s[1:]}", "n", "Technology", "Software") for s in _tickers(7, "")]   # 14
    assert ims.refresh("manual", fetch=world.fetch, now=T0).lists["ndx100"].status == "held"


def test_skip_limit_applies_a_held_change(world):
    world.sp_swap(11)
    res = ims.refresh("manual", fetch=world.fetch, now=T0, skip_limit=True)
    assert res.lists["sp500"].status == "applied"


# ── two sightings (rule 3) ───────────────────────────────────────────────────

def test_scheduled_first_sighting_records_candidate_and_writes_nothing(world):
    world.sp_swap(3)
    res = ims.refresh("scheduled", fetch=world.fetch, now=T0)
    assert res.lists["sp500"].status == "waiting"
    assert world.stored("sp500") == world.initial["sp500"]
    st = ims.read_state()
    assert sorted(st["candidates"]["sp500"]["symbols"]) == sorted(s for s, *_ in world.sp)


def test_scheduled_second_identical_sighting_after_12h_applies(world):
    world.sp_swap(3)
    ims.refresh("scheduled", fetch=world.fetch, now=T0)
    res = ims.refresh("scheduled", fetch=world.fetch, now=T0 + 12 * HOUR)
    assert res.lists["sp500"].status == "applied"
    assert set(world.members("sp500")) == {s for s, *_ in world.sp}
    assert "sp500" not in ims.read_state().get("candidates", {})      # a write clears the candidate


def test_scheduled_second_sighting_under_12h_does_not_apply(world):
    world.sp_swap(3)
    ims.refresh("scheduled", fetch=world.fetch, now=T0)
    res = ims.refresh("scheduled", fetch=world.fetch, now=T0 + 11 * HOUR)
    assert res.lists["sp500"].status == "waiting"
    assert world.stored("sp500") == world.initial["sp500"]
    # an identical set keeps its first time, so one more hour later it applies
    res = ims.refresh("scheduled", fetch=world.fetch, now=T0 + 12 * HOUR)
    assert res.lists["sp500"].status == "applied"


def test_two_different_dow_changes_never_produce_29_or_31_members(world):
    ds = _tickers(30, "D")
    world.dow_swap(ds[0], "ZZA")
    ims.refresh("scheduled", fetch=world.fetch, now=T0)
    world.dow_swap(ds[1], "ZZB")                       # the page now carries BOTH changes
    ims.refresh("scheduled", fetch=world.fetch, now=T0 + 13 * HOUR)
    assert len(world.members("dow30")) == 30
    assert world.stored("dow30") == world.initial["dow30"]
    # a second sighting of that second set 13h later applies it as a whole
    ims.refresh("scheduled", fetch=world.fetch, now=T0 + 26 * HOUR)
    assert len(world.members("dow30")) == 30
    assert {ds[0], ds[1]}.isdisjoint(world.members("dow30")) and {"ZZA", "ZZB"} <= set(world.members("dow30"))


def test_a_revert_replaces_the_candidate_so_a_vandalised_set_does_not_count_twice(world):
    ds = _tickers(30, "D")
    world.dow_swap(ds[0], "ZZA")                       # day 1: vandalised
    ims.refresh("scheduled", fetch=world.fetch, now=T0)
    world.dow_swap("ZZA", ds[0])                       # day 2: reverted (equals the current list)
    ims.refresh("scheduled", fetch=world.fetch, now=T0 + 24 * HOUR)
    assert ims.read_state()["candidates"]["dow30"]["symbols"] == sorted(world.members("dow30"))
    world.dow_swap(ds[0], "ZZA")                       # day 3: vandalised again
    res = ims.refresh("scheduled", fetch=world.fetch, now=T0 + 48 * HOUR)
    assert res.lists["dow30"].status == "waiting"
    assert world.stored("dow30") == world.initial["dow30"]


def test_manual_run_applies_at_once_and_leaves_the_candidate_alone(world):
    world.sp_swap(3)
    ims.refresh("scheduled", fetch=world.fetch, now=T0)
    before = ims.read_state()
    world.sp_swap(2, tag="Y")                          # page changes again
    res = ims.refresh("manual", fetch=world.fetch, now=T0 + HOUR)
    assert res.lists["sp500"].status == "applied"      # no second sighting needed
    after = ims.read_state()
    assert after["candidates"] == before["candidates"]
    assert after["last_scheduled_run"] == before["last_scheduled_run"]


def test_preview_writes_nothing_and_leaves_the_candidate_alone(world):
    world.sp_swap(3)
    ims.refresh("scheduled", fetch=world.fetch, now=T0)
    before = ims.read_state()
    world.sp_swap(4, tag="Y")
    res = ims.refresh("preview", fetch=world.fetch, yf_sector=_no_yf, now=T0 + 20 * HOUR)
    o = res.lists["sp500"]
    assert o.status == "preview" and len(o.added) == 7 and len(o.removed) == 7
    assert world.stored("sp500") == world.initial["sp500"]
    assert ims.read_state() == before
    assert [r["symbol"] for r in o.fetched] == [s for s, *_ in world.sp]    # kept for Apply


def test_scheduled_run_records_its_time_even_when_every_fetch_fails(world):
    def boom(url):
        raise httpx.ConnectError("down")
    res = ims.refresh("scheduled", fetch=boom, now=T0)
    assert {o.status for o in res.lists.values()} == {"rejected"}
    assert ims.read_state()["last_scheduled_run"] == T0.isoformat()


def test_a_rejected_fetch_does_not_replace_the_candidate(world):
    world.sp_swap(3)
    ims.refresh("scheduled", fetch=world.fetch, now=T0)
    good = ims.read_state()["candidates"]["sp500"]

    def bad_fetch(url):
        return world.fetch(url) if url != ims.PAGE_URLS["sp500"] else _sp_page(world.sp[:100])
    res = ims.refresh("scheduled", fetch=bad_fetch, now=T0 + 13 * HOUR)
    assert res.lists["sp500"].status == "rejected"
    assert ims.read_state()["candidates"]["sp500"] == good


def test_a_rejected_list_does_not_block_the_others(world):
    world.dow_swap(_tickers(30, "D")[0], "ZZA")

    def fetch(url):
        return "<html>no table</html>" if url == ims.PAGE_URLS["sp500"] else world.fetch(url)
    res = ims.refresh("manual", fetch=fetch, now=T0)
    assert res.lists["sp500"].status == "rejected"
    assert res.lists["dow30"].status == "applied"
    assert "ZZA" in world.members("dow30")


def test_apply_with_prefetched_pages_skips_limit_and_sightings_and_clears_candidate(world):
    world.sp_swap(11)
    ims.refresh("scheduled", fetch=world.fetch, now=T0)                       # held, candidate noted
    prev = ims.refresh("preview", fetch=world.fetch, now=T0 + HOUR)
    res = ims.refresh("apply", fetched={n: o.fetched for n, o in prev.lists.items()}, now=T0 + 2 * HOUR)
    assert res.lists["sp500"].status == "applied"
    assert set(world.members("sp500")) == {s for s, *_ in world.sp}
    assert "sp500" not in ims.read_state().get("candidates", {})
    assert world.calls.count(ims.PAGE_URLS["sp500"]) == 2                     # apply fetched nothing


# ── sectors, industry, names, liquidity (3.2) ────────────────────────────────

def test_surviving_symbol_keeps_liquidity_and_new_symbol_gets_empty(world):
    world.sp_swap(2)
    ims.refresh("manual", fetch=world.fetch, now=T0)
    rows = {r["symbol"]: r for r in world.stored("sp500")}
    kept = _tickers(500)[5]
    assert rows[kept]["liquidity"] == "7.5"
    new = [s for s in rows if s not in {r["symbol"] for r in world.initial["sp500"]}]
    assert len(new) == 2 and all(rows[s]["liquidity"] == "" for s in new)


def test_known_values_are_not_overwritten_by_nothing(world):
    world.sp = [(s, "", "Energy", "") if i == 7 else (s, n, sec, ind) for i, (s, n, sec, ind) in enumerate(world.sp)]
    ims.refresh("manual", fetch=world.fetch, now=T0)
    row = {r["symbol"]: r for r in world.stored("sp500")}[_tickers(500)[7]]
    assert row["name"] == f"{row['symbol']} Corp"
    assert row["industry"] == "Oil"
    assert row["liquidity"] == "7.5"


def test_sp500_sector_change_on_an_unchanged_member_set_is_written(world):
    sym = _tickers(500)[9]
    world.sp = [(s, n, "Utilities" if s == sym else sec, ind) for s, n, sec, ind in world.sp]
    res = ims.refresh("scheduled", fetch=world.fetch, now=T0)
    assert res.lists["sp500"].status == "updated"
    assert {r["symbol"]: r for r in world.stored("sp500")}[sym]["sector"] == "Utilities"


def test_nasdaq_member_in_the_sp500_takes_the_sp500_sector_and_industry(world):
    shared = world.ndx[0][0]
    world.sp = world.sp[:-1] + [(shared, "Shared Inc", "Utilities", "Systems Software")]
    # the S&P list swaps one member for `shared`: 2 changes, applied by a manual run
    res = ims.refresh("manual", fetch=world.fetch, now=T0)
    assert res.lists["sp500"].status == "applied"
    assert res.lists["ndx100"].status == "updated"
    ndx_row = {r["symbol"]: r for r in world.stored("ndx100")}[shared]
    assert ndx_row["sector"] == "Utilities"
    assert ndx_row["industry"] == "Systems Software"          # S&P sub-industry beats the ICB subsector


def test_yfinance_is_asked_only_for_unresolved_symbols_and_failure_keeps_the_known_sector(world):
    # a Nasdaq-only symbol stored with Unknown, one stored with a known sector, one brand-new
    rows = world.stored("ndx100")
    rows[0]["sector"] = "Unknown"
    index_lists.write_rows("ndx100", rows)
    unknown_sym, known_sym = rows[0]["symbol"], rows[1]["symbol"]
    world.ndx = world.ndx[:-1] + [("NEWW", "New Inc", "Technology", "Software")]
    asked: list[str] = []

    def yf(sym):
        asked.append(sym)
        return "Health Care" if sym == "NEWW" else None          # night 1: unknown stays unknown
    ims.refresh("manual", fetch=world.fetch, yf_sector=yf, now=T0)
    assert sorted(asked) == sorted([unknown_sym, "NEWW"])
    by = {r["symbol"]: r for r in world.stored("ndx100")}
    assert by["NEWW"]["sector"] == "Health Care"
    assert by[unknown_sym]["sector"] == "Unknown"
    assert by[known_sym]["sector"] == "Technology"

    asked.clear()

    def yf_fails(sym):
        asked.append(sym)
        return None
    ims.refresh("manual", fetch=world.fetch, yf_sector=yf_fails, now=T0 + 24 * HOUR)
    assert asked == [unknown_sym]                                 # NEWW is known now: not re-queried
    assert {r["symbol"]: r for r in world.stored("ndx100")}["NEWW"]["sector"] == "Health Care"


def test_sector_overrides_csv_resolves_before_yfinance(world, tmp_path):
    (tmp_path / "sector_overrides.csv").write_text(
        "symbol,sector,source,as_of\nNEWW,Financials,wikipedia-gics,2026-10-09\n", encoding="utf-8")
    world.ndx = world.ndx[:-1] + [("NEWW", "New Inc", "Technology", "Software")]
    ims.refresh("manual", fetch=world.fetch, yf_sector=_no_yf, now=T0)
    assert {r["symbol"]: r for r in world.stored("ndx100")}["NEWW"]["sector"] == "Financials"


def test_never_had_a_sector_is_written_as_unknown(world):
    world.ndx = world.ndx[:-1] + [("NEWW", "New Inc", "Technology", "Software")]
    ims.refresh("manual", fetch=world.fetch, yf_sector=lambda s: None, now=T0)
    assert {r["symbol"]: r for r in world.stored("ndx100")}["NEWW"]["sector"] == "Unknown"


def test_removed_symbols_keep_their_sector_in_retired_csv(world):
    gone = _tickers(500)[0]
    world.sp_swap(2)
    ims.refresh("manual", fetch=world.fetch, now=T0)
    assert gone not in world.members("sp500")
    retired = {r["symbol"]: r for r in index_lists.read_retired()}
    assert retired[gone]["sector"] == "Energy"
    assert retired[gone]["removed_on"] == "2026-12-14"
    assert sector_map.sector_for_symbol(gone)[0] is not None


def test_preview_calls_no_yfinance_and_writes_no_retired_file(world):
    world.ndx = world.ndx[:-1] + [("NEWW", "New Inc", "Technology", "Software")]
    ims.refresh("preview", fetch=world.fetch, yf_sector=_no_yf, now=T0)
    assert not index_lists.retired_path().exists()


# ── backups and writes (rule 5) ──────────────────────────────────────────────

def _backups(name):
    return sorted(index_lists.RUNTIME_DIR.glob(ims.BACKUP_GLOB.format(name=name)))


def test_membership_write_makes_a_timestamped_backup_of_the_old_file(world):
    old_text = index_lists.runtime_path("sp500").read_text(encoding="utf-8")
    world.sp_swap(2)
    ims.refresh("manual", fetch=world.fetch, now=T0)
    (b,) = _backups("sp500")
    assert b.read_text(encoding="utf-8") == old_text
    assert "20261214T040000" in b.name


def test_same_second_backups_get_a_suffix_and_are_not_overwritten(world):
    for tag in "BCD":
        world.sp_swap(1, tag=tag)
        ims.refresh("manual", fetch=world.fetch, now=T0)
    assert len(_backups("sp500")) == 3
    assert len({b.name for b in _backups("sp500")}) == 3


def test_only_the_newest_14_membership_backups_are_kept_and_the_volume_bak_is_untouched(world):
    bak = index_lists.runtime_path("sp500").with_suffix(".csv.bak")
    bak.write_text("volume backup", encoding="utf-8")
    for i in range(17):
        world.sp_swap(1, tag=chr(66 + i))
        ims.refresh("manual", fetch=world.fetch, now=T0 + i * timedelta(days=1))
    kept = _backups("sp500")
    assert len(kept) == 14
    assert kept[-1].name.startswith("sp500.csv.20261230")           # newest survives
    assert bak.read_text(encoding="utf-8") == "volume backup"
    assert bak not in kept


def test_unchanged_list_writes_nothing_and_makes_no_backup(world):
    mtimes = {n: index_lists.runtime_path(n).stat().st_mtime_ns for n in index_lists.LIST_NAMES}
    res = ims.refresh("manual", fetch=world.fetch, now=T0)
    assert {o.status for o in res.lists.values()} == {"unchanged"}
    assert mtimes == {n: index_lists.runtime_path(n).stat().st_mtime_ns for n in index_lists.LIST_NAMES}
    assert not any(_backups(n) for n in index_lists.LIST_NAMES)


def test_write_is_validated_again_and_a_bad_result_leaves_the_old_list(world, monkeypatch):
    world.sp_swap(2)
    real = ims.validate_fetched

    def strict(name, rows):
        if any("liquidity" in r for r in rows):        # only the rows about to be written carry liquidity
            raise ims.FetchRejected("planted: the written list is invalid")
        return real(name, rows)
    monkeypatch.setattr(ims, "validate_fetched", strict)
    res = ims.refresh("manual", fetch=world.fetch, now=T0)
    assert res.lists["sp500"].status == "rejected"
    assert "planted" in res.lists["sp500"].reason
    assert world.stored("sp500") == world.initial["sp500"]
    assert not _backups("sp500")


# ── User-Agent ───────────────────────────────────────────────────────────────

def test_default_user_agent_is_the_public_repo_string_from_fill_sectors(world):
    import importlib.util
    spec = importlib.util.spec_from_file_location("fs", Path(__file__).parents[1] / "scripts" / "fill_sectors.py")
    fs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fs)
    assert ims.get_user_agent() == fs.USER_AGENT


def test_user_agent_can_be_overridden_in_settings_yaml(world, tmp_path):
    (tmp_path / "settings.yaml").write_text("index_lists:\n  user_agent: my-agent/2.0 (me@example.org)\n", encoding="utf-8")
    assert ims.get_user_agent() == "my-agent/2.0 (me@example.org)"


def test_default_fetch_sends_the_user_agent_and_raises_on_http_error(world, monkeypatch):
    seen = {}

    def fake_get(url, headers=None, timeout=None, follow_redirects=None):
        seen["headers"], seen["url"] = headers, url
        return httpx.Response(200, text="<html>ok</html>", request=httpx.Request("GET", url))
    monkeypatch.setattr(httpx, "get", fake_get)
    assert ims.fetch_page(ims.PAGE_URLS["dow30"]) == "<html>ok</html>"
    assert seen["headers"]["User-Agent"] == ims.get_user_agent()

    monkeypatch.setattr(httpx, "get", lambda url, **k: httpx.Response(403, request=httpx.Request("GET", url)))
    with pytest.raises(httpx.HTTPStatusError):
        ims.fetch_page(ims.PAGE_URLS["dow30"])


def test_state_file_keeps_keys_it_does_not_know(world):
    index_lists.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    (index_lists.RUNTIME_DIR / "state.json").write_text(json.dumps({"previews": {"p1": {"x": 1}}}), encoding="utf-8")
    ims.refresh("scheduled", fetch=world.fetch, now=T0)
    assert ims.read_state()["previews"] == {"p1": {"x": 1}}
