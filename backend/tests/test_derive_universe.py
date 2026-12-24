"""#736 S2: --derive-universe (fixtures only: a stub pinned tree, fixture bars; no real J1 bars)."""
from __future__ import annotations

import copy
import csv
import hashlib
import json
import os
from pathlib import Path

import pytest
import yaml

from app.services import horizon_verdicts as hv
from tests.verdict_fixtures import git, importer, make_repo, write_run

# A stub of the pinned commit's universe code: same module names and functions as d15620d8, tiny bodies.
PINNED_TREE = {
    "app/__init__.py": "",
    "app/data/__init__.py": "",
    "app/data/universe_exclusions.py": (
        "from pathlib import Path\nimport yaml\n"
        "EXCLUSIONS_PATH = Path(__file__).parent.parent.parent / 'config' / 'universe_exclusions.yaml'\n"
        "def filter_symbols(symbols, purpose):\n"
        "    doc = yaml.safe_load(EXCLUSIONS_PATH.read_text())\n"
        "    drop = set(doc['scan']) | (set(doc['evidence']) if purpose == 'evidence' else set())\n"
        "    return [s for s in symbols if s not in drop], sorted(drop)\n"),
    "app/data/sector_map.py": (
        "from pathlib import Path\n_OVERRIDES_CSV = Path(__file__).parent / 'sector_overrides.csv'\n"
        "def sector_for_symbol(s):\n"
        "    rows = dict(l.split(',') for l in _OVERRIDES_CSV.read_text().split() if l)\n"
        "    return rows.get(s)\n"),
    "app/data/sector_overrides.csv": "AAA,Tech\nBBB,Tech\nCCC,Energy\nDDD,Energy\nEEE,Tech\n",
    "app/data/universe_presets.py": "def expand_universe(names):\n    return []\n",
    "app/services/__init__.py": "",
    "app/services/strategy_param_store.py": (
        "from pathlib import Path\nimport yaml\n"
        "CFG = Path(__file__).parent.parent.parent / 'config' / 'strategy_params.yaml'\n"
        "def get_tuning_config():\n    return yaml.safe_load(CFG.read_text())['tuning']\n"),
    "app/services/horizon_tuning/__init__.py": "",
    "app/services/horizon_tuning/basket.py": (
        "from dataclasses import dataclass\nfrom app.data import universe_exclusions\n"
        "from app.data.sector_map import sector_for_symbol\n"
        "from app.data.universe_presets import expand_universe\n"
        "def trade_universe(symbols):\n    return universe_exclusions.filter_symbols(symbols, purpose='evidence')[0]\n"
        "def fire_rate_universe(symbols):\n    return universe_exclusions.filter_symbols(symbols, purpose='scan')[0]\n"
        "def dollar_volume(bars, heldout_start):\n"
        "    return sum(b['close'] * b['volume'] for b in bars if b['time'][:10] < str(heldout_start))\n"
        "@dataclass\nclass BasketSample:\n    symbols: list\n"
        "def sample_basket(symbols, liquidity, *, per_sector):\n"
        "    by = {}\n"
        "    for s in sorted(symbols, key=lambda s: -(liquidity[s] or 0)):\n"
        "        sec = sector_for_symbol(s)\n"
        "        if sec and len(by.setdefault(sec, [])) < per_sector:\n            by[sec].append(s)\n"
        "    return BasketSample(sorted(s for v in by.values() for s in v))\n"),
    "app/services/horizon_tuning/walk_forward_cell.py": (
        "from dataclasses import dataclass\n@dataclass\nclass Cal:\n    heldout_start: object\n"
        "def cell_calendar(dates_by_symbol, *, held_out_months):\n"
        "    days = sorted({d for ds in dates_by_symbol.values() for d in ds})\n"
        "    return Cal(days[-held_out_months])\n"),
    "app/services/horizon_tuning/simulate.py": (
        "from datetime import date\ndef bar_dates(bars):\n    return [date.fromisoformat(b['time'][:10]) for b in bars]\n"),
    "app/services/horizon_tuning/cache.py": (
        "import hashlib, json\ndef ohlcv_hash(series):\n"
        "    return hashlib.sha256(json.dumps(series, sort_keys=True).encode()).hexdigest()\n"),
    "config/strategy_params.yaml": "tuning:\n  held_out_months: 2\n  basket:\n    per_sector: 1\n",
    "config/universe_exclusions.yaml": "scan: [ZZZ]\nevidence: [EEE]\n",
}
SYMBOLS = ["AAA", "BBB", "CCC", "DDD", "EEE", "ZZZ", "NOB"]          # NOB has no bars, ZZZ is scan-excluded


def _bars(scale: float) -> list[dict]:
    return [{"time": f"2026-01-0{d}", "close": 10.0 * scale, "volume": 100 + d} for d in range(1, 6)]


def ohlcv(series) -> str:
    return hashlib.sha256(json.dumps(series, sort_keys=True).encode()).hexdigest()


@pytest.fixture()
def pinned(tmp_path):
    """A pinned worktree (stub code), its frozen bars + hash list + manifest, symbols.txt, the header."""
    wt = tmp_path / "pinned"
    for rel, text in PINNED_TREE.items():
        p = wt / "backend" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    git(tmp_path, "init", "-q", "-b", "main", str(wt))
    git(wt, "add", "-A")
    git(wt, "commit", "-q", "-m", "pinned")
    commit = git(wt, "rev-parse", "HEAD")
    bars_dir = tmp_path / "bars"
    bars_dir.mkdir()
    files = {}
    for i, s in enumerate(["AAA", "BBB", "CCC", "DDD", "EEE", "ZZZ"]):
        series = _bars(1 + i)
        raw = json.dumps(series).encode()
        (bars_dir / f"{s}_candles.json").write_bytes(raw)
        files[s] = {"file": f"{s}_candles.json", "sha256": hashlib.sha256(raw).hexdigest(), "ohlcv_hash": ohlcv(series)}
    trade = [s for s in SYMBOLS if s not in ("ZZZ", "EEE")]
    fire = [s for s in SYMBOLS if s != "ZZZ"]
    manifest = {"schema": 1, "provenance": {"git_commit": commit}, "files": files,
                "available": sorted(files), "universes": {"selected": SYMBOLS, "trade": trade, "fire": fire}}
    mbytes = json.dumps(manifest).encode()
    (bars_dir / "manifest.json").write_bytes(mbytes)
    hashes = tmp_path / "export-bars.sha256.csv"
    with open(hashes, "w", newline="") as f:
        w = csv.writer(f, quoting=csv.QUOTE_ALL)
        w.writerow(["File", "Hash"])
        for p in sorted(bars_dir.iterdir()):
            w.writerow([p.name, hashlib.sha256(p.read_bytes()).hexdigest().upper()])
    symbols = tmp_path / "symbols.txt"
    symbols.write_text("\n".join(SYMBOLS) + "\n")
    header = {"git_commit": commit, "sample_size": 2, "trade_universe_size": 4, "fire_rate_universe_size": 5}
    return {"repo": wt, "worktree": wt, "pinned_commit": commit, "bars_dir": bars_dir, "hashes_csv": hashes,
            "symbols_file": symbols, "manifest_bytes": mbytes, "manifest": manifest, "header": header}


def du():
    return importer()._derive_module()


def derive(p, **over):
    return du().derive(**{**p, **over})


def refused(p, **over):
    mod = du()
    with pytest.raises(mod.DerivationRefused) as exc:
        mod.derive(**{**p, **over})
    return str(exc.value)


def test_derives_the_lists_with_the_pinned_code_and_records_provenance(pinned):
    block, report = derive(pinned)
    assert report["lists"] == {"sample": ["BBB", "DDD"], "trade": ["AAA", "BBB", "CCC", "DDD"],
                               "fire": ["AAA", "BBB", "CCC", "DDD", "EEE"]}
    assert report["counts"] == {"selected": 7, "trade_unfiltered": 5, "fire_unfiltered": 6, "trade": 4, "fire": 5,
                                "sample": 2}
    assert report["bar_files_verified"] == 6
    assert block["derived_from"] == pinned["pinned_commit"] and block["bars_verified"] is True
    assert block["symbols_txt_sha256"] == hashlib.sha256(pinned["symbols_file"].read_bytes()).hexdigest()
    assert set(block["lists_sha256"]) == {"sample", "trade", "fire"}
    assert block["blobs"]["backend/config/universe_exclusions.yaml"] == git(
        pinned["repo"], "rev-parse", f"{pinned['pinned_commit']}:backend/config/universe_exclusions.yaml")
    assert block["blobs"]["backend/app/data/sp500.csv"] is None          # not in the stub tree: recorded as None


def test_reads_a_one_line_comma_separated_symbols_file(pinned):
    """The published J1 symbols.txt is one comma-separated line, not one symbol per line."""
    lines = derive(pinned)[1]
    pinned["symbols_file"].write_text(",".join(SYMBOLS) + "\n")
    block, report = derive(pinned)
    assert report["counts"]["selected"] == 7
    assert report["lists"] == lines["lists"]
    assert block["symbols_txt_sha256"] == hashlib.sha256(pinned["symbols_file"].read_bytes()).hexdigest()


@pytest.mark.parametrize("damage,needle", [
    (lambda p: (p["bars_dir"] / "AAA_candles.json").write_text("[]"), "does not match its sha256"),
    (lambda p: (p["bars_dir"] / "BBB_candles.json").unlink(), "missing ['BBB_candles.json']"),
    (lambda p: (p["bars_dir"] / "XTRA_candles.json").write_text("[]"), "extra ['XTRA_candles.json']"),
])
def test_refuses_unverified_bars(pinned, damage, needle):
    damage(pinned)
    assert needle in refused(pinned)


def test_refuses_a_manifest_that_is_not_the_exported_one(pinned):
    other = dict(pinned["manifest"], schema=2)
    assert "manifest" in refused(pinned, manifest=other, manifest_bytes=json.dumps(other).encode())


def test_refuses_a_bar_file_count_that_differs_from_the_manifest(pinned):
    m = copy.deepcopy(pinned["manifest"])
    m["files"].pop("ZZZ")
    assert "6 bar files verified, the manifest lists 5" in refused(pinned, manifest=m)


def test_refuses_a_dirty_or_wrong_worktree(pinned):
    assert "differs from PINNED_COMMIT" in refused(pinned, pinned_commit="0" * 40)
    (pinned["worktree"] / "backend/app/data/universe_presets.py").write_text("# edited\n")
    assert "not clean" in refused(pinned)


@pytest.mark.parametrize("mutate,needle", [
    (lambda h, m: m["universes"].update(trade=["AAA"]), "unfiltered trade list"),
    (lambda h, m: m["universes"].update(fire=["AAA"]), "unfiltered fire list"),
    (lambda h, m: h.update(trade_universe_size=5), "trade size 4"),
    (lambda h, m: h.update(fire_rate_universe_size=4), "fire size 5"),
    (lambda h, m: h.update(sample_size=3), "sample size 2"),
    (lambda h, m: m["universes"].update(selected=SYMBOLS[:-1]), "symbols.txt"),
    (lambda h, m: m.update(available=sorted(m["files"])[:-1]), "available list"),
    (lambda h, m: m["files"]["AAA"].update(ohlcv_hash="0" * 64), "ohlcv_hash of AAA"),
])
def test_refuses_each_list_or_count_mismatch(pinned, mutate, needle):
    header, manifest = copy.deepcopy(pinned["header"]), copy.deepcopy(pinned["manifest"])
    mutate(header, manifest)
    assert needle in refused(pinned, header=header, manifest=manifest)


def test_refuses_a_filtered_list_that_is_not_the_manifest_list_cut_to_available(pinned):
    """Same sizes, different names: the bars-filtered list must equal manifest trade ∩ available."""
    m = copy.deepcopy(pinned["manifest"])
    m["universes"]["trade"] = ["AAA", "BBB", "CCC", "NOB", "DDD"]       # order differs from the derived list
    assert "trade list" in refused(pinned, manifest=m)


def evil_tree(tmp_path) -> Path:
    """A 'live' tree with a different basket, exclusion list and tuning config than the pinned one."""
    root = tmp_path / "live" / "backend"
    for rel, text in PINNED_TREE.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    (root / "app/services/horizon_tuning/basket.py").write_text(
        PINNED_TREE["app/services/horizon_tuning/basket.py"].replace("-(liquidity[s] or 0)", "s"))
    (root / "config/universe_exclusions.yaml").write_text("scan: []\nevidence: []\n")
    (root / "config/strategy_params.yaml").write_text("tuning:\n  held_out_months: 1\n  basket:\n    per_sector: 3\n")
    return root


def test_live_tree_changes_do_not_reach_the_derivation(pinned, tmp_path, monkeypatch):
    first = derive(pinned)
    monkeypatch.setenv("PYTHONPATH", str(evil_tree(tmp_path)))
    monkeypatch.chdir(tmp_path / "live" / "backend")
    assert derive(pinned) == first


def test_isolation_guard_fires_when_the_code_comes_from_another_tree(pinned, tmp_path):
    assert "outside the pinned worktree" in refused(pinned, code_root=evil_tree(tmp_path))


# ── through the importer ─────────────────────────────────────────────────────

def test_importer_records_universe_as_provenance_only(tmp_path, pinned):
    repo, commit = make_repo(tmp_path / "r")
    paths = write_run(tmp_path / "r", commit)
    mod = importer()
    derivation = {k: pinned[k] for k in ("worktree", "bars_dir", "hashes_csv", "symbols_file")}
    sink = []
    plain = mod.build_cells(paths["summary"], paths["manifest"], pinned_commit_file=paths["pinned"], repo=repo,
                            report_path="r", root=repo / "backend", main_ref="main",
                            evaluated_at="2026-12-24T00:00:00+00:00")
    # The importer's own manifest/header are the fixture run's; the derivation's inputs are passed straight
    # through, so drive derive() with the pinned fixture's manifest by patching what build_cells hands it.
    real = mod._derive_module

    def patched():
        m = real()
        orig = m.derive
        def handoff(**kw):
            handed.append(kw)
            return orig(**{**kw, "pinned_commit": pinned["pinned_commit"], "repo": pinned["repo"],
                           "manifest": pinned["manifest"], "manifest_bytes": pinned["manifest_bytes"],
                           "header": pinned["header"]})
        m.derive = handoff
        return m
    handed = []
    mod._derive_module = patched
    with_u = mod.build_cells(paths["summary"], paths["manifest"], pinned_commit_file=paths["pinned"], repo=repo,
                             report_path="r", root=repo / "backend", main_ref="main",
                             evaluated_at="2026-12-24T00:00:00+00:00", derivation=derivation, report_sink=sink)
    assert all(c["universe"]["bars_verified"] for c in with_u) and len(sink) == 1
    # What the importer really hands over: its own commit, repo, manifest bytes, manifest and header.
    [kw] = handed
    summary = json.loads(paths["summary"].read_text())
    assert (kw["pinned_commit"], kw["repo"]) == (commit, repo)
    assert kw["manifest_bytes"] == paths["manifest"].read_bytes()
    assert kw["manifest"] == json.loads(paths["manifest"].read_text()) and kw["header"] == summary["header"]
    assert {k: kw[k] for k in derivation} == derivation
    assert [{k: v for k, v in c.items() if k != "universe"} for c in with_u] == plain
    root = repo / "backend"
    out_plain, out_u = tmp_path / "plain.yaml", tmp_path / "u.yaml"
    mod.write_cells(out_plain, plain)
    mod.write_cells(out_u, with_u)
    for c in plain:
        key = (c["strategy"], c["direction"], c["horizon"])
        assert (hv.cell_verdict(*key, root=root, verdicts_path=out_plain).reason
                == hv.cell_verdict(*key, root=root, verdicts_path=out_u).reason)


def test_importer_refuses_a_failed_derivation_and_writes_nothing(tmp_path, pinned):
    repo, commit = make_repo(tmp_path / "r")
    paths = write_run(tmp_path / "r", commit)
    (pinned["bars_dir"] / "AAA_candles.json").write_text("[]")
    mod = importer()
    out = repo / "backend/config/horizon_verdicts.yaml"
    argv = ["--summary", str(paths["summary"]), "--manifest", str(paths["manifest"]), "--pinned-commit",
            str(paths["pinned"]), "--repo", str(repo), "--main-ref", "main", "--report-path", "r",
            "--root", str(repo / "backend"), "--derive-universe", "--pinned-worktree", str(pinned["worktree"]),
            "--bars-dir", str(pinned["bars_dir"]), "--bars-hashes", str(pinned["hashes_csv"]),
            "--symbols-file", str(pinned["symbols_file"])]
    assert mod.main(argv) == 2 and not out.exists()
    assert not (paths["summary"].parent / "universe_derivation.json").exists()
    assert mod.main(argv[:-8] + ["--derive-universe"]) == 2 and not out.exists()   # missing derivation inputs
