"""T2-D: the explicit Adopt endpoint and the shared atomic strategy_param_store write (plan 2.2).

Fixture-driven: a temp copy of a fixture backend tree (config included) is the only thing written;
no real J1 result and no live config is touched.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app.main import app
from app.services import cell_adopt
from app.services import horizon_verdicts as hv
from app.services import strategy_param_store as store
from tests.test_horizon_verdicts import CELL, edit, template, world  # noqa: F401 (fixtures)
from tests.verdict_fixtures import FINAL_PARAMS

BASE = "/api/stocks/horizon-cells"
URL = f"{BASE}/{CELL[0]}/{CELL[1]}/{CELL[2]}"
APP_DIR = Path(__file__).resolve().parents[1] / "app"


@pytest.fixture()
def env(world, monkeypatch):  # noqa: F811
    cfg = world / hv.PARAMS_RELPATH
    monkeypatch.setattr(store, "CFG", cfg)
    monkeypatch.setattr(cell_adopt, "ROOT", world)
    store._CACHE = None
    return world, cfg


@pytest.fixture()
def client():
    return TestClient(app)


def body_for(client, url=URL, **over):
    got = client.get(url).json()
    body = {"evidence_sha256": got["cell_verdict"]["evidence_ref"]["evidence_sha256"],
            "expected_state_version": got["state_version"]}
    body.update(over)
    return body


def post(client, body, url=URL):
    return client.post(f"{url}/adopt", json=body)


def doc_of(cfg):
    return yaml.safe_load(cfg.read_text(encoding="utf-8"))


def test_get_returns_the_verdict_and_state_version(env, client):
    world, cfg = env
    got = client.get(URL).json()
    assert got["cell_verdict"]["state"] == hv.UNVALIDATED and got["cell_verdict"]["reason"] == hv.PASSES_NOT_ADOPTED
    d = doc_of(cfg)["strategies"][CELL[0]]
    expected = hashlib.sha256(json.dumps({"active": d["active"]["bullish"]["Swing"], "adopted": None},
                                         sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert got["state_version"] == expected


# ── the happy path and idempotency ───────────────────────────────────────────

def test_adopt_writes_params_and_provenance_together_and_is_visible_at_once(env, client):
    world, cfg = env
    store.get_profile(CELL[0], "Bullish", "Swing")                  # warm the 60 s cache
    r = post(client, body_for(client))
    assert r.status_code == 200 and r.json()["already_adopted"] is False
    assert r.json()["cell_verdict"]["state"] == hv.ADOPTED
    d = doc_of(cfg)["strategies"][CELL[0]]
    cell = hv.load_cells(world / hv.VERDICTS_RELPATH)[CELL]
    assert d["active"]["bullish"]["Swing"] == FINAL_PARAMS            # no provenance inside the params
    adopted = d["adopted"]["bullish"]["Swing"]
    assert set(adopted) == {"adopted_at", "evidence_sha256", "params_hash", "report_path"}
    assert adopted["evidence_sha256"] == hv.evidence_sha256(cell)
    assert adopted["params_hash"] == hv.final_params_hash(d["active"]["bullish"]["Swing"]) == cell["final_params_hash"]
    assert adopted["report_path"] == cell["evidence"]["report_path"]
    assert hv.cell_verdict(*CELL, root=world).state == hv.ADOPTED
    assert store.get_profile(CELL[0], "Bullish", "Swing")[0]["x"] == 1  # cache was invalidated


def test_adopt_replaces_the_cell_params_with_the_validated_ones(env, client):
    world, cfg = env
    doc = doc_of(cfg)
    doc["strategies"][CELL[0]]["active"]["bullish"]["Swing"] = {"x": 99, "extra": 1}
    cfg.write_text(yaml.safe_dump(doc), encoding="utf-8")
    assert client.get(URL).json()["cell_verdict"]["reason"] == hv.PASSES_NOT_ADOPTED
    assert post(client, body_for(client)).status_code == 200
    assert doc_of(cfg)["strategies"][CELL[0]]["active"]["bullish"]["Swing"] == FINAL_PARAMS


def test_adopt_keeps_baseline_and_other_horizons_and_migrates_legacy_flat_active(env, client):
    world, cfg = env
    doc = doc_of(cfg)
    doc["strategies"][CELL[0]]["active"] = {"ema_period": 50, "Position": {"x": 7}}   # legacy flat
    cfg.write_text(yaml.safe_dump(doc), encoding="utf-8")
    assert post(client, body_for(client)).status_code == 200
    active = doc_of(cfg)["strategies"][CELL[0]]["active"]
    assert active["bullish"] == {"ema_period": 50, "Position": {"x": 7}, "Swing": FINAL_PARAMS}
    assert "ema_period" not in active                                  # never writes the flat form


def test_second_adopt_of_the_same_evidence_is_idempotent_and_rewrites_nothing(env, client):
    world, cfg = env
    body = body_for(client)
    assert post(client, body).status_code == 200
    before = cfg.read_bytes()
    entries = sorted(os.listdir(cfg.parent))
    again = post(client, body)                                        # same (now stale) version: still 200
    assert again.status_code == 200 and again.json()["already_adopted"] is True
    assert again.json()["state_version"] == client.get(URL).json()["state_version"]
    assert cfg.read_bytes() == before and sorted(os.listdir(cfg.parent)) == entries   # no write, no backup


# ── preconditions: each a distinct 4xx, none writes ──────────────────────────

def code(resp):
    return resp.json()["detail"]["code"]


def test_preconditions_are_distinct_4xx_and_never_write(env, client):
    world, cfg = env
    before = cfg.read_bytes()
    good = body_for(client)

    assert post(client, {**good, "evidence_sha256": "0" * 64}).status_code == 409           # stale click
    assert code(post(client, {**good, "evidence_sha256": "0" * 64})) == "stale_evidence_click"
    assert code(post(client, {**good, "expected_state_version": "0" * 64})) == "state_version_mismatch"

    no_cell = f"{BASE}/pullback_ema/Bullish/Annual"
    r = post(client, {"evidence_sha256": "a" * 64, "expected_state_version": "b" * 64}, no_cell)
    assert (r.status_code, code(r)) == (404, "no_evidence")
    r = post(client, good, f"{BASE}/pullback_ema/Bullish/Nonsense")
    assert r.status_code == 404

    fails = f"{BASE}/pullback_ema/Bullish/Position"
    r = post(client, body_for(client, fails), fails)
    assert (r.status_code, code(r)) == (409, "fails_bar")

    bear = f"{BASE}/pullback_ema/Bearish/Swing"                       # the fixture has a Bearish row
    r = post(client, {"evidence_sha256": "a" * 64, "expected_state_version": "b" * 64}, bear)
    assert (r.status_code, code(r)) == (403, "bearish_blocked")
    r = post(client, {"evidence_sha256": "a" * 64, "expected_state_version": "b" * 64}, f"{BASE}/pullback_ema/bearish/Swing")
    assert r.status_code == 403

    for strat in ("breakout_setup", "fibonacci_pullback"):
        r = post(client, good, f"{BASE}/{strat}/Bullish/Swing")
        assert (r.status_code, code(r)) == (409, "research_only")

    assert post(client, {}).status_code == 422                                              # body required
    assert cfg.read_bytes() == before


def test_stale_evidence_blocks_adopt_at_click_time(env, client):
    world, cfg = env
    good = body_for(client)
    edit(world, "app/helpers/util.py", "return 1", "return 2")
    before = cfg.read_bytes()
    r = post(client, good)
    assert (r.status_code, code(r)) == (409, "stale_evidence")
    assert cfg.read_bytes() == before


def test_a_cell_whose_params_a_scan_would_ignore_cannot_be_adopted(env, client):
    # mean_reversion_multi is tuned with dotted keys ("mean_reversion_rsi.rsi_oversold"). Scans read
    # variant_params only, so the baseline would run under the ADOPTED label.
    world, cfg = env
    p = world / hv.VERDICTS_RELPATH
    doc = yaml.safe_load(p.read_text(encoding="utf-8"))
    cell = next(c for c in doc["cells"] if (c["strategy"], c["direction"], c["horizon"]) == CELL)
    cell["final_params"] = {"min_confirmations": 2, "mean_reversion_rsi.rsi_oversold": 40}
    cell["final_params_hash"] = hv.final_params_hash(cell["final_params"])
    p.write_text(yaml.safe_dump(doc), encoding="utf-8")
    assert client.get(URL).json()["cell_verdict"]["reason"] == hv.PASSES_NOT_ADOPTED
    before = cfg.read_bytes()
    r = post(client, body_for(client))
    assert (r.status_code, code(r)) == (409, "params_not_applied")
    assert "mean_reversion_rsi.rsi_oversold" in r.json()["detail"]["message"]
    assert cfg.read_bytes() == before
    assert client.get(URL).json()["cell_verdict"]["state"] == hv.UNVALIDATED


def test_a_cell_without_its_validated_params_cannot_be_adopted(env, client):
    world, cfg = env
    p = world / hv.VERDICTS_RELPATH
    doc = yaml.safe_load(p.read_text(encoding="utf-8"))
    for c in doc["cells"]:
        c.pop("final_params", None)
    p.write_text(yaml.safe_dump(doc), encoding="utf-8")
    r = post(client, body_for(client))
    assert (r.status_code, code(r)) == (409, "no_params")


def test_a_repeated_click_after_the_state_moved_on_is_409(env, client):
    world, cfg = env
    body = body_for(client)
    assert post(client, body).status_code == 200
    doc = doc_of(cfg)
    doc["strategies"][CELL[0]]["active"]["bullish"]["Swing"] = {"x": 5}   # someone re-tuned by hand
    cfg.write_text(yaml.safe_dump(doc), encoding="utf-8")
    store._CACHE = None
    r = post(client, body)
    assert (r.status_code, code(r)) == (409, "state_version_mismatch")


# ── atomicity ────────────────────────────────────────────────────────────────

def test_failed_replace_leaves_the_file_byte_identical_and_no_temp_file(env, client, monkeypatch):
    world, cfg = env
    body = body_for(client)
    before, listing = cfg.read_bytes(), sorted(p.name for p in cfg.parent.glob("*.tmp*"))

    def boom(*a, **k):
        raise OSError("injected os.replace failure")

    monkeypatch.setattr(store.os, "replace", boom)
    with pytest.raises(OSError):
        cell_adopt.adopt(*CELL, evidence_sha256=body["evidence_sha256"],
                         expected_state_version=body["expected_state_version"])
    assert cfg.read_bytes() == before
    assert sorted(p.name for p in cfg.parent.glob("*.tmp*")) == listing == []
    assert hv.cell_verdict(*CELL, root=world).reason == hv.PASSES_NOT_ADOPTED   # nothing half-adopted


def test_failed_replace_in_the_legacy_adopt_is_byte_identical_too(env, monkeypatch):
    world, cfg = env
    before = cfg.read_bytes()
    monkeypatch.setattr(store.os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("injected")))
    with pytest.raises(OSError):
        store.adopt(CELL[0], {"y": 1}, direction="Bullish")
    assert cfg.read_bytes() == before and not list(cfg.parent.glob("*.tmp*"))


def test_the_write_helper_fsyncs_the_file_and_its_directory(env, client, monkeypatch):
    world, cfg = env
    synced = []
    real = os.fsync
    monkeypatch.setattr(store.os, "fsync", lambda fd: (synced.append(fd), real(fd))[1])
    assert post(client, body_for(client)).status_code == 200
    assert len(synced) >= 1                                           # file (dir fsync is best effort on Windows)


# ── concurrency ──────────────────────────────────────────────────────────────

def test_concurrent_clicks_have_exactly_one_winner_and_provenance_matches_params(env, client):
    world, cfg = env
    body = body_for(client)
    n = 8
    barrier = threading.Barrier(n)
    results: list = []

    def click():
        c = TestClient(app)
        barrier.wait()
        r = post(c, body)
        results.append((r.status_code, r.json().get("already_adopted")))

    threads = [threading.Thread(target=click) for _ in range(n)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results, key=str) == sorted([(200, False)] + [(200, True)] * (n - 1), key=str)
    d = doc_of(cfg)["strategies"][CELL[0]]
    cell = hv.load_cells(world / hv.VERDICTS_RELPATH)[CELL]
    assert hv.final_params_hash(d["active"]["bullish"]["Swing"]) == d["adopted"]["bullish"]["Swing"]["params_hash"] \
        == cell["final_params_hash"]
    assert hv.cell_verdict(*CELL, root=world).state == hv.ADOPTED
    assert len(list(cfg.parent.glob("*.bak.*"))) == 1                 # one write, one archive


def test_a_concurrent_legacy_adopt_cannot_tear_provenance_from_params(env, client):
    world, cfg = env
    body = body_for(client)
    barrier = threading.Barrier(5)

    def legacy(i):
        barrier.wait()
        store.adopt(CELL[0], {"base": i}, direction="Bullish")

    def click():
        barrier.wait()
        assert post(TestClient(app), body).status_code == 200

    threads = [threading.Thread(target=legacy, args=(i,)) for i in range(4)] + [threading.Thread(target=click)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert hv.cell_verdict(*CELL, root=world).state == hv.ADOPTED     # legacy writes kept the cell block


# ── Bearish / research-only at the store, legacy route cannot write a cell ───

def test_the_store_refuses_bearish_and_untuned_horizons(env):
    world, cfg = env
    before = cfg.read_bytes()
    with pytest.raises(ValueError):
        store.adopt_cell(CELL[0], "Bearish", "Swing", {"x": 1}, {"evidence_sha256": "e"})
    with pytest.raises(ValueError):
        store.adopt_cell(CELL[0], "Bullish", "Weekly", {"x": 1}, {"evidence_sha256": "e"})
    assert cfg.read_bytes() == before


def test_the_legacy_route_cannot_write_a_horizon_cell_block(env, client):
    world, cfg = env
    before = cfg.read_bytes()
    r = client.post("/api/strategy-tuning/adopt",
                    json={"strategy": CELL[0], "direction": "Bullish", "params": {"Annual": {"x": 1}, "y": 2}})
    assert r.status_code == 422
    assert cfg.read_bytes() == before
    with pytest.raises(ValueError):
        store.adopt(CELL[0], {"Annual": {"x": 1}}, direction="Bullish")
    assert cfg.read_bytes() == before


def test_the_legacy_route_replaces_the_baseline_only_and_keeps_cell_blocks(env, client):
    world, cfg = env
    assert post(client, body_for(client)).status_code == 200
    r = client.post("/api/strategy-tuning/adopt",
                    json={"strategy": CELL[0], "direction": "Bullish", "params": {"base": 1}})
    assert r.status_code == 200
    d = doc_of(cfg)["strategies"][CELL[0]]
    assert d["active"]["bullish"] == {"base": 1, "Swing": FINAL_PARAMS}
    assert d["adopted"]["bullish"]["Swing"]["params_hash"] == hv.final_params_hash(FINAL_PARAMS)
    assert hv.cell_verdict(*CELL, root=world).state == hv.ADOPTED


# ── nothing calls adopt except Kenneth's click ───────────────────────────────

SOURCES = {p.relative_to(APP_DIR).as_posix(): p.read_text(encoding="utf-8") for p in APP_DIR.rglob("*.py")}


def test_only_the_adopt_route_calls_the_cell_adopt_service():
    callers = sorted(p for p, t in SOURCES.items() if re.search(r"\bcell_adopt\b", t))
    assert callers == ["routers/horizon_cells.py"]
    writers = sorted(p for p, t in SOURCES.items() if re.search(r"\bstore\.adopt_cell\s*\(", t)
                     and p != "services/strategy_param_store.py")
    assert writers == ["services/cell_adopt.py"]


def test_no_scheduler_scan_watch_or_agent_path_reaches_adopt():
    pattern = re.compile(r"horizon-cells|horizon_cells|cell_adopt|adopt_cell|strategy_param_store\.adopt|store\.adopt\(")
    for path, text in SOURCES.items():
        if (path.endswith("_scheduler.py") or path.startswith("services/strategy_watch")
                or path in ("routers/stock_scan.py", "services/auto_trader.py", "routers/auto_trade.py",
                            "services/strategy_param_optimizer.py", "routers/broker.py")):
            assert not pattern.search(text), path


def test_the_legacy_store_adopt_has_one_caller_and_it_is_the_legacy_route():
    callers = sorted(p for p, t in SOURCES.items() if re.search(r"\bstore\.adopt\([^)\s]", t))
    assert callers == ["routers/strategy_tuning.py"]


def test_the_adopt_route_is_post_only_with_no_other_verbs():
    paths = {path: sorted(ops) for path, ops in app.openapi()["paths"].items() if path.startswith(BASE)}
    assert paths == {f"{BASE}/{{strategy}}/{{direction}}/{{horizon}}": ["get"],
                     f"{BASE}/{{strategy}}/{{direction}}/{{horizon}}/adopt": ["post"]}
