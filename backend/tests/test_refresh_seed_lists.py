"""#1106: scripts/refresh_seed_lists.py rewrites the committed seed lists from Wikipedia.

Plan docs/superpowers/plans/2026-12-24-index-seed-refresh-plan.md, sections 2 and 5. No network:
pages are built here, and every file the script can touch lives under tmp_path.
"""
from __future__ import annotations

import csv
import importlib.util
import sys
from datetime import date
from pathlib import Path

import httpx
import pytest
import respx

from app.data import index_lists, sector_map
from app.services import index_membership_service as ims

_BACKEND = Path(__file__).resolve().parent.parent
TODAY = date(2027, 1, 8)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


rsl = _load("refresh_seed_lists_under_test", _BACKEND / "scripts" / "refresh_seed_lists.py")
evidence = _load("check_pr_evidence_for_seed_report", _BACKEND.parent / "scripts" / "check_pr_evidence.py")


def _tickers(n: int, prefix: str) -> list[str]:
    return [prefix + chr(65 + i // 676 % 26) + chr(65 + i // 26 % 26) + chr(65 + i % 26) for i in range(n)]


def _table(header: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{h}</th>" for h in header)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table id='constituents'><tr>{head}</tr>{body}</table>"


class World:
    """``sp``/``ndx``/``dow`` are {symbol: sector} of the committed seeds; ``page`` holds what
    Wikipedia serves. A test edits them, calls :meth:`commit`, then runs the script."""

    def __init__(self, root: Path):
        self.root = root
        self.sp = {s: "Energy" for s in _tickers(500, "S")}
        self.ndx = {s: "Technology" for s in _tickers(100, "N")}
        self.dow = {s: "Industrials" for s in _tickers(30, "D")}
        self.overrides = ["SAAA,Energy,wikipedia-gics,2026-10-09", "ZZZ,Utilities,yfinance,2026-10-09"]
        self.page = {"sp500": dict(self.sp), "ndx100": list(self.ndx), "dow30": list(self.dow)}
        self.broken: set[str] = set()
        self.yf_calls: list[str] = []
        self.yf_answers: dict[str, str] = {}

    # ── setting up ──
    def both(self, name: str, symbol: str, sector: str, *, drop: str) -> None:
        """Put ``symbol`` into seed and page of ``name`` in place of the filler ``drop``."""
        seed = {"sp500": self.sp, "ndx100": self.ndx, "dow30": self.dow}[name]
        del seed[drop]
        seed[symbol] = sector
        page = self.page[name]
        if name == "sp500":
            del page[drop]
            page[symbol] = sector
        else:
            page[page.index(drop)] = symbol

    def page_swap(self, name: str, old: str, new: str, sector: str = "Materials") -> None:
        page = self.page[name]
        if name == "sp500":
            del page[old]
            page[new] = sector
        else:
            page[page.index(old)] = new

    def commit(self) -> None:
        def write(name, header, lines):
            index_lists.seed_path(name).write_bytes(("\n".join([header, *lines]) + "\n").encode())

        write("sp500", "symbol,sector,liquidity", [f"{s},{sec},7.5" for s, sec in self.sp.items()])
        for name, members in (("ndx100", self.ndx), ("dow30", self.dow)):
            write(name, "symbol,sector,liquidity,name,industry",
                  [f"{s},{sec},,{s} Inc," for s, sec in members.items()])
        sector_map._OVERRIDES_CSV.write_bytes(
            ("\n".join(["symbol,sector,source,as_of", *self.overrides]) + "\n").encode())

    # ── the fake network ──
    def fetch(self, url: str) -> str:
        name = next(n for n, u in ims.PAGE_URLS.items() if u == url)
        if name in self.broken:
            return "<html>no table</html>"
        if name == "sp500":
            return _table(["Symbol", "Security", "GICS Sector", "GICS Sub-Industry"],
                          [[s, f"{s} Corp", sec, "Sub"] for s, sec in self.page[name].items()])
        if name == "ndx100":
            return _table(["Ticker", "Company", "ICB Subsector"], [[s, f"{s} Inc", "Software"] for s in self.page[name]])
        return _table(["Symbol", "Company", "Sector"], [[s, f"{s} Co", "Industry"] for s in self.page[name]])

    def yf(self, symbol: str):
        self.yf_calls.append(symbol)
        return self.yf_answers.get(symbol)

    def run(self, **kw):
        return rsl.refresh_seeds(fetch=self.fetch, yf_sector=self.yf, **kw)

    # ── reading back ──
    def seed(self, name: str) -> dict[str, dict]:
        with open(index_lists.seed_path(name), newline="", encoding="utf-8") as f:
            return {r["symbol"]: r for r in csv.DictReader(f)}

    def override_lines(self) -> list[str]:
        return sector_map._OVERRIDES_CSV.read_text(encoding="utf-8").splitlines()[1:]

    def snapshot(self) -> dict[str, bytes]:
        return {str(p.relative_to(self.root)): p.read_bytes() for p in sorted(self.root.rglob("*")) if p.is_file()}


def _exit_code(outcomes) -> int:
    return 1 if any(o.status in ("held", "rejected") for o in outcomes.values()) else 0


@pytest.fixture
def world(tmp_path, monkeypatch):
    (tmp_path / "seed").mkdir()
    (tmp_path / "runtime").mkdir()
    monkeypatch.setattr(index_lists, "SEED_DIR", tmp_path / "seed")
    monkeypatch.setattr(index_lists, "RUNTIME_DIR", tmp_path / "runtime")
    monkeypatch.setattr(sector_map, "_OVERRIDES_CSV", tmp_path / "sector_overrides.csv")
    monkeypatch.setattr(ims, "SETTINGS_YAML", tmp_path / "settings.yaml")
    return World(tmp_path)


# ── membership ───────────────────────────────────────────────────────────────

def test_changed_list_writes_the_new_seed_with_header_and_liquidity_kept(world):
    world.page_swap("sp500", "SAAB", "NEWA")
    world.commit()

    res = world.run()

    assert res["sp500"].status == "updated"
    assert res["sp500"].added == ["NEWA"]
    assert res["sp500"].removed == ["SAAB"]
    assert _exit_code(res) == 0
    text = index_lists.seed_path("sp500").read_bytes()
    assert text.startswith(b"symbol,sector,liquidity\n") and b"\r" not in text
    seed = world.seed("sp500")
    assert list(seed) == list(world.page["sp500"])          # page order
    assert seed["SAAC"]["liquidity"] == "7.5"
    assert seed["NEWA"] == {"symbol": "NEWA", "sector": "Materials", "liquidity": ""}
    assert res["sp500"].no_liquidity == ["NEWA"]


def test_unchanged_lists_keep_their_bytes(world):
    world.commit()
    before = world.snapshot()

    res = world.run()

    assert {o.status for o in res.values()} == {"unchanged"}
    assert _exit_code(res) == 0
    assert world.snapshot() == before


def test_bad_page_leaves_that_membership_and_writes_the_others(world):
    world.broken.add("sp500")
    world.page_swap("sp500", "SAAB", "NEWA")
    world.page_swap("ndx100", "NAAB", "NEWN")
    world.commit()
    sp_before = index_lists.seed_path("sp500").read_bytes()

    res = world.run()

    assert res["sp500"].status == "rejected"
    assert "constituents" in res["sp500"].reason
    assert res["ndx100"].status == "updated"
    assert "NEWN" in world.seed("ndx100")
    assert index_lists.seed_path("sp500").read_bytes() == sp_before
    assert _exit_code(res) == 1


def test_over_the_limit_is_held_and_written_with_force(world):
    for i in range(3):                                       # 6 changes, the Dow limit is 4
        world.page_swap("dow30", world.page["dow30"][i], f"NEW{'ABC'[i]}")
    world.commit()
    before = world.snapshot()

    held = world.run()

    assert held["dow30"].status == "held"
    assert "6 changes" in held["dow30"].reason
    assert _exit_code(held) == 1
    assert world.snapshot() == before

    forced = world.run(force=True)

    assert forced["dow30"].status == "updated"
    assert {"NEWA", "NEWB", "NEWC"} <= set(world.seed("dow30"))


def test_runtime_files_and_retired_csv_are_never_read_or_written(world):
    world.page_swap("ndx100", "NAAB", "NEWN")
    world.commit()
    # A runtime ndx100 that already holds NEWN, and a retired.csv that knows its sector.
    runtime = index_lists.RUNTIME_DIR
    index_lists.runtime_path("ndx100").write_text(
        "symbol,sector\n" + "".join(f"{s},Utilities\n" for s in world.page["ndx100"]), encoding="utf-8")
    index_lists.retired_path().write_text("symbol,sector,industry,removed_on\nNEWN,Utilities,,2026-01-01\n",
                                          encoding="utf-8")
    before = {p.name: p.read_bytes() for p in runtime.iterdir()}

    res = world.run()

    assert res["ndx100"].added == ["NEWN"]
    assert world.seed("ndx100")["NEWN"]["sector"] == "Unknown"
    assert res["ndx100"].unplaced == ["NEWN"]
    assert world.yf_calls == ["NEWN"]
    assert {p.name: p.read_bytes() for p in runtime.iterdir()} == before


# ── sector sync ──────────────────────────────────────────────────────────────

def test_sync_updates_kept_seed_rows_from_the_sp500_page(world):
    world.both("sp500", "SHRD", "Energy", drop="SAAZ")
    world.both("dow30", "SHRD", "Energy", drop="DAAB")
    world.overrides = ["SHRD,Energy,yfinance,2026-10-09", "ZZZ,Utilities,yfinance,2026-10-09"]
    world.page["sp500"]["SHRD"] = "Information Technology"
    world.page_swap("ndx100", "NAAB", "NEWN")                # the membership change; dow30 has none
    world.commit()

    res = world.run()

    assert res["dow30"].status == "unchanged"
    assert res["sp500"].status == "unchanged"
    assert world.seed("dow30")["SHRD"]["sector"] == "Technology"
    assert world.seed("sp500")["SHRD"] == {"symbol": "SHRD", "sector": "Technology", "liquidity": "7.5"}
    assert list(world.seed("sp500")) == list(world.sp)       # order kept
    assert world.override_lines() == world.overrides         # never edited
    assert any("SHRD" in c for c in res["dow30"].sector_notes)


def test_a_different_spelling_of_the_same_sector_is_not_a_change(world):
    world.both("sp500", "HLTH", "Healthcare", drop="SAAZ")
    world.page["sp500"]["HLTH"] = "Health Care"
    world.overrides = ["HLTH,Healthcare,yfinance,2026-10-09"]
    world.page_swap("ndx100", "NAAB", "NEWN")
    world.commit()
    sp_before = index_lists.seed_path("sp500").read_bytes()

    res = world.run()

    assert index_lists.seed_path("sp500").read_bytes() == sp_before
    assert world.override_lines()[0] == "HLTH,Healthcare,yfinance,2026-10-09"
    assert res["sp500"].sector_notes == []


def test_no_membership_change_writes_nothing_sectors_included(world):
    world.page["sp500"]["SAAA"] = "Utilities"
    world.commit()
    before = world.snapshot()

    res = world.run()

    assert {o.status for o in res.values()} == {"unchanged"}
    assert world.snapshot() == before


def test_only_a_held_list_changing_writes_nothing(world):
    world.page["sp500"]["SAAA"] = "Utilities"
    for i in range(3):
        world.page_swap("dow30", world.page["dow30"][i], f"NEW{'ABC'[i]}")
    world.commit()
    before = world.snapshot()

    world.run()

    assert world.snapshot() == before


@pytest.mark.parametrize("ndx_case", ["changed", "unchanged", "held"])
def test_symbol_leaving_sp500_but_staying_in_ndx100_keeps_its_sector(world, ndx_case):
    world.both("sp500", "MOVE", "Health Care", drop="SAAZ")
    world.both("ndx100", "MOVE", "Technology", drop="NAAZ")
    world.page_swap("sp500", "MOVE", "NEWA")
    if ndx_case == "changed":
        world.page_swap("ndx100", "NAAB", "NEWN")
    elif ndx_case == "held":
        for i in range(7):                                   # 14 changes, the limit is 12
            world.page_swap("ndx100", world.page["ndx100"][i], f"NEW{chr(66 + i)}")
    world.commit()

    res = world.run()

    assert res["ndx100"].status == {"changed": "updated", "unchanged": "unchanged", "held": "held"}[ndx_case]
    assert "MOVE" not in world.seed("sp500")
    assert world.seed("ndx100")["MOVE"]["sector"] == "Health Care"
    assert world.override_lines() == world.overrides
    assert not any("MOVE" in x for o in res.values() for x in o.sector_lost + o.override_differs)


def test_a_held_list_gets_corrected_sector_cells_so_a_forced_run_cannot_restore_the_old_one(world):
    world.both("sp500", "SHRD", "Energy", drop="SAAZ")
    world.both("ndx100", "SHRD", "Energy", drop="NAAZ")
    world.page["sp500"]["SHRD"] = "Utilities"
    for i in range(7):
        world.page_swap("ndx100", world.page["ndx100"][i], f"NEW{chr(66 + i)}")
    world.page_swap("dow30", "DAAB", "NEWD")                 # the written membership change
    world.commit()
    members = list(world.ndx)

    res = world.run()

    assert res["ndx100"].status == "held"
    assert _exit_code(res) == 1
    assert list(world.seed("ndx100")) == members
    assert world.seed("ndx100")["SHRD"]["sector"] == "Utilities"
    assert world.seed("ndx100")["NAAG"] == {"symbol": "NAAG", "sector": "Technology", "liquidity": "",
                                            "name": "NAAG Inc", "industry": ""}

    # SHRD leaves the S&P 500, then the held list is forced through.
    world.page_swap("sp500", "SHRD", "NEWA")
    world.run(force=True)

    assert world.seed("ndx100")["SHRD"]["sector"] == "Utilities"


# ── sector_overrides.csv is never edited: the stored verdicts hash it ────────

def test_a_refresh_leaves_the_overrides_file_bytes_unchanged(world):
    world.both("sp500", "GONE", "Healthcare", drop="SAAZ")
    world.both("sp500", "SHRD", "Energy", drop="SAAY")
    world.overrides = ["SHRD,Energy,yfinance,2026-10-09", "ZZZ,Utilities,yfinance,2026-10-09"]
    world.page["sp500"]["SHRD"] = "Utilities"                # a sector correction
    world.page_swap("sp500", "GONE", "NEWA")                 # and a removal
    for i in range(3):
        world.page_swap("dow30", world.page["dow30"][i], f"NEW{'ABC'[i]}")
    world.commit()
    path = sector_map._OVERRIDES_CSV
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n").rstrip())   # odd endings survive too
    before = path.read_bytes()

    res = world.run(force=True)

    assert res["sp500"].status == "updated" and res["dow30"].status == "updated"
    assert path.read_bytes() == before
    assert not path.with_name(path.name + ".tmp").exists()


def test_removed_symbols_left_without_or_with_another_sector_are_reported(world):
    for i, (sym, sector) in enumerate([("LOST", "Healthcare"), ("DIFF", "Energy"),
                                       ("SAME", "Health Care"), ("NONE", "Unknown")]):
        world.both("sp500", sym, sector, drop=f"SAA{'ZYXW'[i]}")
        world.page["sp500"][sym] = "Materials"
    world.overrides = ["DIFF,Utilities,wikipedia-gics,2026-12-01", "SAME,Healthcare,yfinance,2026-10-09"]
    for sym in ("LOST", "DIFF", "SAME", "NONE"):
        world.page_swap("sp500", sym, f"NEW{sym[0]}")
    world.commit()

    res = world.run()

    assert res["sp500"].sector_lost == ["LOST (Health Care)"]
    assert res["sp500"].override_differs == ["DIFF (seed Energy, override Utilities)"]
    report = rsl.build_report(res, TODAY, False)
    assert "Removed, now without a sector (1): LOST (Health Care)" in report
    assert "Removed, sector now from a differing override (1): DIFF (seed Energy, override Utilities)" in report


def test_report_says_the_overrides_file_is_not_edited_and_why(world):
    world.commit()

    report = rsl.build_report(world.run(), TODAY, False)

    assert "`sector_overrides.csv` is deliberately not edited" in report
    assert "verdict" in report


# ── report and command line ──────────────────────────────────────────────────

@pytest.fixture
def offline(world, monkeypatch):
    monkeypatch.setattr(rsl, "fetch_page", world.fetch)
    monkeypatch.setattr(ims, "yfinance_sector", world.yf)
    return world


def test_report_passes_the_pr_evidence_check_and_says_how_to_start_ci(offline, tmp_path):
    offline.page_swap("sp500", "SAAB", "NEWA")
    offline.page_swap("ndx100", "NAAB", "NEWN")
    for i in range(3):
        offline.page_swap("dow30", offline.page["dow30"][i], f"NEW{'ABC'[i]}")
    offline.commit()
    report = tmp_path / "out" / "report.md"

    code = rsl.main(["--report", str(report)])

    body = report.read_text(encoding="utf-8")
    ok, messages = evidence.check(body, ["backend/app/data/sp500.csv"], "someone", "User")
    assert ok, messages
    assert code == 1                                          # dow30 is held
    assert "Door: one-way (removes symbols from the committed lists; Kenneth merges)" in body
    for text in ("Approve workflows to run", "close and reopen", "SAAB", "NEWA", "held", "6 changes",
                 ims.PAGE_URLS["dow30"]):
        assert text in body, text


def test_main_force_writes_a_held_list_and_exits_zero(offline, tmp_path):
    for i in range(3):
        offline.page_swap("dow30", offline.page["dow30"][i], f"NEW{'ABC'[i]}")
    offline.commit()

    code = rsl.main(["--report", str(tmp_path / "report.md"), "--force"])

    assert code == 0
    assert "NEWA" in offline.seed("dow30")


def test_default_fetch_sends_a_generic_user_agent(world):
    """The app's default User-Agent names a person's account; this script must not send it."""
    world.commit()
    with respx.mock() as mock:
        route = mock.get(url__startswith="https://en.wikipedia.org/").mock(
            side_effect=lambda req: httpx.Response(200, text=world.fetch(str(req.url))))

        res = rsl.refresh_seeds(yf_sector=world.yf)

    assert [c.request.headers["user-agent"] for c in route.calls] == ["index-seed-refresh/1.0"] * 3
    assert {o.status for o in res.values()} == {"unchanged"}
