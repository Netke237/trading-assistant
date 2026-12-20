"""INDEX-LISTS-AUTO-UPDATE T5: the API of the index lists (plan 3.7, 3.8, 3.9).

Preview (fetch + diff, writes no list, stores the preview server-side under an id), Apply (takes
that id; refuses an unknown, old or stale id; runs the same pipeline from the previewed
membership), Run now, the report endpoint and the member counts of Step 2. Real files in a temp
directory, the real writer lock, the real router; only Wikipedia (parsers), yfinance (volume) and
the ingestion body are replaced.
"""
from __future__ import annotations

import asyncio
import csv
import json
import time
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.data import index_lists, universe_exclusions
from app.data.index_lists_lock import WriterLock
from app.services import fundamentals_store, index_lists_pipeline as pipeline
from app.services import index_membership_service as ims
from app.services import ingestion_job as job
from app.services import sp500_update_service as svc

LIVE: dict[str, list[dict]] = {}          # what "Wikipedia" says right now
FIELDS = ("symbol", "sector", "liquidity", "name", "industry")


def _write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(FIELDS), lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})


def _read_csv(path):
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _row(sym, sector="Technology", liquidity="100.0"):
    return {"symbol": sym, "sector": sector, "liquidity": liquidity, "name": sym + " Inc", "industry": "X"}


SP = [_row("AAPL"), _row("MSFT"), _row("KO", "Consumer Staples")]
NDX = [_row("AAPL", liquidity=""), _row("MSFT", liquidity="")]
DOW = [_row("AAPL", liquidity=""), _row("KO", "Consumer Staples", "")]
# what "Wikipedia" says: NVDA joins the S&P 500, KO leaves; the other two lists are unchanged
PAGES = {
    "sp500": [{"symbol": s, "name": s + " Inc", "sector": sec, "industry": "X"}
              for s, sec in (("AAPL", "Technology"), ("MSFT", "Technology"), ("NVDA", "Technology"))],
    "ndx100": [{"symbol": s, "name": s + " Inc", "sector": "", "industry": "X"} for s in ("AAPL", "MSFT")],
    "dow30": [{"symbol": s, "name": s + " Inc", "sector": "", "industry": ""} for s in ("AAPL", "KO")],
}


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    seed, runtime = tmp_path / "seed", tmp_path / "runtime"
    monkeypatch.setattr(index_lists, "SEED_DIR", seed)
    monkeypatch.setattr(index_lists, "RUNTIME_DIR", runtime)
    monkeypatch.setattr(index_lists, "FLOORS", {n: 1 for n in index_lists.LIST_NAMES})
    _write_csv(seed / "sp500.csv", SP)
    _write_csv(seed / "ndx100.csv", NDX)
    _write_csv(seed / "dow30.csv", DOW)
    monkeypatch.setattr(ims, "ROW_RANGES", {n: (1, 20) for n in index_lists.LIST_NAMES})
    monkeypatch.setattr(ims, "fetch_page", lambda url: "")
    monkeypatch.setattr(ims, "PARSERS", {n: (lambda html, n=n: [dict(r) for r in LIVE[n]])
                                         for n in index_lists.LIST_NAMES})
    monkeypatch.setattr(ims, "yfinance_sector", lambda symbol: None)
    LIVE.clear()
    LIVE.update({n: [dict(r) for r in rows] for n, rows in PAGES.items()})
    with svc._lock:
        svc._state.update({"status": "idle", "last_updated": None, "symbols_updated": 0,
                           "error": None, "in_progress": False})
    monkeypatch.setattr(fundamentals_store, "prefetch_universe", lambda symbols, *a, **k: None)
    monkeypatch.setattr(job, "_state", dict(job._state))
    monkeypatch.setattr(job, "_task", None)
    monkeypatch.setattr(universe_exclusions, "load_exclusions", lambda *a, **k: {})

    async def no_channels(subject, plain, html):
        return False
    monkeypatch.setattr(pipeline, "_default_notify", no_channels)
    volume_calls: list[list[str]] = []
    monkeypatch.setattr(svc, "_fetch_liquidity",
                        lambda symbols: volume_calls.append(list(symbols)) or {s: 222.0 for s in symbols})
    ingestions: list[list[str]] = []

    async def fake_run_ingestion(symbols, **kw):
        ingestions.append(list(symbols))
    monkeypatch.setattr(job, "run_ingestion", fake_run_ingestion)
    return {"volume": volume_calls, "ingestions": ingestions, "runtime": runtime}



def _client():
    from app.main import create_app
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t")


def _state():
    return json.loads((index_lists.RUNTIME_DIR / "state.json").read_text(encoding="utf-8"))


def _snapshot():
    """Every list-like file under the runtime dir, by name, with its bytes."""
    d = index_lists.RUNTIME_DIR
    return {p.name: p.read_bytes() for p in sorted(d.glob("*.csv"))} if d.exists() else {}


async def _wait_idle(timeout=10.0):
    end = time.monotonic() + timeout
    while svc.get_update_state()["in_progress"]:
        assert time.monotonic() < end, "pipeline thread did not finish"
        await asyncio.sleep(0.02)


async def _preview(ac):
    r = await ac.post("/api/data/index-lists/preview")
    assert r.status_code == 200, r.text
    return r.json()


# ── preview ──────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_preview_shows_adds_and_removes_and_writes_no_list(env):
    index_lists.ensure_runtime_files()
    before = _snapshot()
    async with _client() as ac:
        body = await _preview(ac)
    assert body["id"] and body["expires_at"]
    sp = body["lists"]["sp500"]
    assert sp["status"] == "preview" and sp["added"] == ["NVDA"] and sp["removed"] == ["KO"]
    assert sp["current_count"] == 3 and sp["fetched_count"] == 3
    assert body["lists"]["ndx100"]["added"] == [] and body["lists"]["dow30"]["removed"] == []
    assert _snapshot() == before                       # no list file changed, none created
    assert [r["symbol"] for r in index_lists.load_rows("sp500")] == ["AAPL", "MSFT", "KO"]
    assert env["volume"] == []                         # no volume download either


@pytest.mark.asyncio
async def test_preview_keeps_the_previewed_pages_server_side_under_its_id(env):
    async with _client() as ac:
        body = await _preview(ac)
    stored = _state()["previews"][body["id"]]
    assert {r["symbol"] for r in stored["lists"]["sp500"]["rows"]} == {"AAPL", "MSFT", "NVDA"}
    assert stored["lists"]["sp500"]["current_hash"] == ims.member_set_hash(index_lists.load_rows("sp500"))


@pytest.mark.asyncio
async def test_preview_does_not_touch_the_two_sightings_candidate(env):
    state = ims.read_state()
    state["candidates"] = {"sp500": {"symbols": ["AAPL", "MSFT", "NVDA"], "first_seen": "2026-12-01T00:00:00+00:00"}}
    ims.write_state(state)
    async with _client() as ac:
        await _preview(ac)
    assert _state()["candidates"] == state["candidates"]


@pytest.mark.asyncio
async def test_a_rejected_page_is_reported_and_is_not_stored_for_apply(env):
    LIVE["sp500"] = [{"symbol": "bad ticker", "name": "", "sector": "Technology", "industry": ""}]
    async with _client() as ac:
        body = await _preview(ac)
    assert body["lists"]["sp500"]["status"] == "rejected"
    assert "sp500" not in _state()["previews"][body["id"]]["lists"]


@pytest.mark.asyncio
async def test_preview_answers_409_while_another_writer_holds_the_lock(env):
    lock = WriterLock()
    lock.acquire("a test")
    try:
        async with _client() as ac:
            r = await ac.post("/api/data/index-lists/preview")
        assert r.status_code == 409 and "a test" in r.json()["detail"]
    finally:
        lock.release()


@pytest.mark.asyncio
async def test_old_previews_are_dropped_when_a_new_one_is_made(env):
    async with _client() as ac:
        first = await _preview(ac)
        state = ims.read_state()
        state["previews"][first["id"]]["created_at"] = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
        ims.write_state(state)
        second = await _preview(ac)
    assert first["id"] not in _state()["previews"] and second["id"] in _state()["previews"]


# ── apply ────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_apply_refuses_an_unknown_id(env):
    async with _client() as ac:
        r = await ac.post("/api/data/index-lists/apply", json={"preview_id": "nope"})
    assert r.status_code == 404
    assert svc.get_update_state()["in_progress"] is False       # nothing started, flag handed back


@pytest.mark.asyncio
async def test_apply_refuses_an_id_older_than_24_hours(env):
    async with _client() as ac:
        body = await _preview(ac)
        state = ims.read_state()
        state["previews"][body["id"]]["created_at"] = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
        ims.write_state(state)
        r = await ac.post("/api/data/index-lists/apply", json={"preview_id": body["id"]})
    assert r.status_code == 410
    assert svc.get_update_state()["in_progress"] is False
    assert [r["symbol"] for r in index_lists.load_rows("sp500")] == ["AAPL", "MSFT", "KO"]


@pytest.mark.asyncio
async def test_apply_refuses_when_a_current_member_set_no_longer_matches(env):
    async with _client() as ac:
        body = await _preview(ac)
        rows = index_lists.load_rows("dow30") + [_row("ZZZ", liquidity="")]      # the list moved on after the preview
        index_lists.write_rows("dow30", rows)
        r = await ac.post("/api/data/index-lists/apply", json={"preview_id": body["id"]})
    assert r.status_code == 409 and "dow30" in r.json()["detail"]
    assert svc.get_update_state()["in_progress"] is False
    assert [r["symbol"] for r in index_lists.load_rows("sp500")] == ["AAPL", "MSFT", "KO"]
    assert body["id"] in _state()["previews"]                    # a refused apply does not use the id up


@pytest.mark.asyncio
async def test_apply_writes_the_previewed_membership_gives_added_symbols_a_volume_and_starts_ingestion(env):
    async with _client() as ac:
        body = await _preview(ac)
        LIVE["sp500"] = []                                  # the live page changed since: apply must NOT refetch
        r = await ac.post("/api/data/index-lists/apply", json={"preview_id": body["id"]})
        assert r.status_code == 202, r.text
        await _wait_idle()
        await asyncio.sleep(0.1)                                 # let the created ingestion task run
    rows = {r["symbol"]: r for r in _read_csv(index_lists.runtime_path("sp500"))}
    assert set(rows) == {"AAPL", "MSFT", "NVDA"}
    assert rows["NVDA"]["liquidity"] == "222.0"                   # the added symbol has a volume
    assert "NVDA" in env["volume"][-1]
    assert env["ingestions"] == [["NVDA"]]                       # and its history is being loaded
    report = _state()["last_report"]
    assert report["mode"] == "apply" and report["membership"]["lists"]["sp500"]["status"] == "applied"
    assert report["follow_up"]["ingestion"] == "started"
    assert body["id"] not in _state()["previews"]                # one use only


@pytest.mark.asyncio
async def test_apply_ignores_the_change_limit_and_the_two_sightings_rule(env, monkeypatch):
    monkeypatch.setattr(ims, "CHANGE_LIMITS", {n: 1 for n in index_lists.LIST_NAMES})   # NVDA + KO = 2 > 1
    async with _client() as ac:
        body = await _preview(ac)
        assert body["lists"]["sp500"]["over_limit"] is True and body["lists"]["sp500"]["limit"] == 1
        r = await ac.post("/api/data/index-lists/apply", json={"preview_id": body["id"]})
        assert r.status_code == 202
        await _wait_idle()
    assert {r["symbol"] for r in _read_csv(index_lists.runtime_path("sp500"))} == {"AAPL", "MSFT", "NVDA"}


@pytest.mark.asyncio
async def test_a_used_id_cannot_be_applied_twice(env):
    async with _client() as ac:
        body = await _preview(ac)
        assert (await ac.post("/api/data/index-lists/apply", json={"preview_id": body["id"]})).status_code == 202
        await _wait_idle()
        r = await ac.post("/api/data/index-lists/apply", json={"preview_id": body["id"]})
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_apply_answers_409_while_another_process_holds_the_lock_and_keeps_the_id(env):
    async with _client() as ac:
        body = await _preview(ac)
        lock = WriterLock()
        lock.acquire("the command line")
        try:
            r = await ac.post("/api/data/index-lists/apply", json={"preview_id": body["id"]})
        finally:
            lock.release()
    assert r.status_code == 409 and svc.get_update_state()["in_progress"] is False
    assert body["id"] in _state()["previews"]


@pytest.mark.asyncio
async def test_apply_needs_a_preview_id(env):
    async with _client() as ac:
        assert (await ac.post("/api/data/index-lists/apply", json={})).status_code == 422


# ── run now, status, report ──────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_run_now_still_works_and_status_is_in_progress_during_the_run(env, monkeypatch):
    gate = asyncio.Event()
    started = asyncio.Event()
    loop = asyncio.get_running_loop()

    real = ims.refresh

    def slow(mode, **kw):
        loop.call_soon_threadsafe(started.set)
        asyncio.run_coroutine_threadsafe(gate.wait(), loop).result(timeout=10)
        return real(mode, **kw)
    monkeypatch.setattr(ims, "refresh", slow)
    async with _client() as ac:
        r = await ac.post("/api/data/sp500/update")
        assert r.status_code == 202
        await asyncio.wait_for(started.wait(), 5)
        assert (await ac.get("/api/data/sp500/status")).json()["in_progress"] is True      # the restart guard reads this
        assert (await ac.post("/api/data/sp500/update")).status_code == 409
        gate.set()
        await _wait_idle()
        st = (await ac.get("/api/data/sp500/status")).json()
    assert st["in_progress"] is False and st["status"] == "done"


@pytest.mark.asyncio
async def test_report_endpoint_returns_the_last_run_and_the_last_skip(env):
    async with _client() as ac:
        empty = (await ac.get("/api/data/index-lists/report")).json()
        assert empty == {"last_run": None, "last_skip": None}
        assert (await ac.post("/api/data/sp500/update")).status_code == 202
        await _wait_idle()
        pipeline._record_skip("scheduled", "skipped, lock busy: a test")
        body = (await ac.get("/api/data/index-lists/report")).json()
    assert body["last_run"]["mode"] == "manual" and "sp500" in body["last_run"]["membership"]["lists"]
    assert body["last_skip"]["reason"].startswith("skipped, lock busy")


@pytest.mark.asyncio
async def test_status_endpoint_gives_the_member_counts_and_where_each_list_comes_from(env):
    async with _client() as ac:
        before = (await ac.get("/api/data/index-lists/status")).json()
        index_lists.ensure_runtime_files()
        index_lists.write_rows("dow30", index_lists.load_rows("dow30")[:1])
        after = (await ac.get("/api/data/index-lists/status")).json()
    assert before["lists"]["sp500"] == {"count": 3, "source": "seed", "error": None}
    assert before["lists"]["ndx100"]["count"] == 2 and before["lists"]["dow30"]["count"] == 2
    assert after["lists"]["dow30"] == {"count": 1, "source": "runtime", "error": None}


@pytest.mark.asyncio
async def test_status_endpoint_reports_an_unusable_list_instead_of_failing(env):
    (index_lists.SEED_DIR / "dow30.csv").unlink()
    async with _client() as ac:
        r = await ac.get("/api/data/index-lists/status")
    assert r.status_code == 200
    body = r.json()["lists"]
    assert body["dow30"]["count"] is None and body["dow30"]["error"]
    assert body["sp500"]["count"] == 3


# ── company-name fallback (plan 3.9) ─────────────────────────────────────────

def test_member_name_comes_from_the_list_and_is_none_for_a_stranger(env):
    assert index_lists.member_name("AAPL") == "AAPL Inc"
    assert index_lists.member_name("KO") == "KO Inc"
    assert index_lists.member_name("NOPE") is None


def test_member_name_follows_the_file_when_it_changes(env):
    assert index_lists.member_name("NVDA") is None
    index_lists.ensure_runtime_files()
    rows = index_lists.load_rows("sp500") + [{**_row("NVDA"), "name": "Nvidia Corp"}]
    index_lists.write_rows("sp500", rows)
    assert index_lists.member_name("NVDA") == "Nvidia Corp"


@pytest.mark.asyncio
async def test_symbol_info_falls_back_to_the_list_name_before_yfinance(env, monkeypatch):
    from app.routers import symbols as sym_router
    monkeypatch.setattr(sym_router, "KNOWN_NAMES", {})
    monkeypatch.setattr(sym_router, "_NAME_CACHE", {})
    monkeypatch.setattr(sym_router, "_fetch_name_yf", lambda s: (_ for _ in ()).throw(AssertionError("yfinance asked")))
    async with _client() as ac:
        r = await ac.get("/api/symbol/MSFT/info")
    assert r.json() == {"symbol": "MSFT", "name": "MSFT Inc"}


@pytest.mark.asyncio
async def test_company_name_lookup_falls_back_to_the_list_name_before_tradier(env, monkeypatch):
    from app.data import company_names, market
    monkeypatch.setattr(company_names, "KNOWN_NAMES", {})
    monkeypatch.setattr(market, "_company_cache", {})

    async def no_tradier(*a, **k):
        raise AssertionError("tradier asked")
    monkeypatch.setattr(market, "_tradier_get_async", no_tradier)
    assert await market.fetch_company_name_async(None, "MSFT") == "MSFT Inc"
