"""Derive a published tuning run's universe lists from its frozen bars and its pinned code (#736 S2).

Plan ``docs/superpowers/plans/2026-11-28-stocks-horizon-t2-plan.md`` sections 11 and 11.1. Used by
``import_tuning_report.py --derive-universe`` on the mini PC, where the frozen bars live. The lists
(sample, trade, fire) are PROVENANCE ONLY: they are recorded per cell and never feed staleness.

Every input is pinned or verified, and any difference refuses (``DerivationRefused``); there is no
fallback to counts alone, live data or the live database:

* the pinned worktree is clean and its HEAD equals ``PINNED_COMMIT.txt``;
* the frozen bars match the export hash list and the manifest file by file (no missing or extra file,
  the manifest itself included), and the bar-file count equals the manifest's;
* the derivation runs the PINNED commit's own universe code in a separate Python 3.11 subprocess started
  with ``-I -B`` (no PYTHONPATH, no user site, no current directory on the path, no bytecode written into the worktree) whose only code root is the
  worktree's ``backend``; its first act asserts that every ``app`` module and every config it reads lies
  under the worktree (G2);
* the result is checked against the manifest, the summary header and ``symbols.txt`` (G1).
"""
from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path


class DerivationRefused(Exception):
    """An input is not verified or a derived list disagrees with the published run; nothing is written."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canon_sha(value) -> str:
    return _sha(json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8"))


# Files whose blobs at the pinned commit are recorded (section 11 step 1): the exclusion list, the sector
# map and its data, and the presets. Recorded, never compared: the derivation already ran on exactly these.
BLOB_PATHS = ("backend/config/universe_exclusions.yaml", "backend/app/data/sector_map.py",
              "backend/app/data/sector_overrides.csv", "backend/app/data/sp500.csv",
              "backend/app/data/universe_presets.py")

# The modules the derivation must take from the worktree (G2), and the path attributes of the configs they
# read. A module or attribute missing at the pinned commit is simply not present; one that resolves outside
# the worktree refuses.
GUARDED_MODULES = ("app", "app.services.horizon_tuning.basket", "app.services.strategy_param_store",
                   "app.data.universe_exclusions", "app.data.universe_presets", "app.data.sector_map",
                   "app.services.horizon_tuning.walk_forward_cell", "app.services.horizon_tuning.simulate",
                   "app.services.horizon_tuning.cache")
GUARDED_PATHS = (("app.data.universe_exclusions", "EXCLUSIONS_PATH"), ("app.data.sector_map", "_OVERRIDES_CSV"),
                 ("app.data.sector_map", "_SP500_CSV"), ("app.data.universe_presets", "_SP500_CSV"),
                 ("app.services.strategy_param_store", "CFG"))

# The child: run with ``python -I -c CHILD <code_root> <worktree_backend>`` and the inputs on stdin.
# ``code_root`` is the only directory put on sys.path; the real call passes the worktree for both, and a
# test passes another tree as ``code_root`` to prove the guard fires.
CHILD = r'''
import importlib, json, sys
from pathlib import Path
code_root, worktree = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(code_root))
def fail(msg):
    print(json.dumps({"refused": msg})); sys.exit(3)
if sys.version_info[:2] != (3, 11):
    fail(f"the derivation needs Python 3.11, not {sys.version.split()[0]}")
inp = json.loads(sys.stdin.read())
mods = {}
for name in inp["guarded_modules"]:
    try:
        mods[name] = importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name == name:
            continue
        raise
def under(p):
    try:
        Path(p).resolve().relative_to(worktree); return True
    except ValueError:
        return False
for name, mod in sys.modules.items():
    if (name == "app" or name.startswith("app.")) and getattr(mod, "__file__", None) and not under(mod.__file__):
        fail(f"module {name} was imported from {mod.__file__}, outside the pinned worktree")
for name, attr in inp["guarded_paths"]:
    value = getattr(mods.get(name), attr, None)
    if value is not None and not under(value):
        fail(f"{name}.{attr} = {value} lies outside the pinned worktree")
basket = mods["app.services.horizon_tuning.basket"]
sps = mods["app.services.strategy_param_store"]
wfc = mods["app.services.horizon_tuning.walk_forward_cell"]
bar_dates = mods["app.services.horizon_tuning.simulate"].bar_dates
ohlcv_hash = mods["app.services.horizon_tuning.cache"].ohlcv_hash
cfg = sps.get_tuning_config()
union = inp["symbols"]
trade_names = basket.trade_universe(union)
fire_names = basket.fire_rate_universe(union)
bars = {}
for s in sorted(set(trade_names) | set(fire_names)):
    path = Path(inp["bars_dir"]) / f"{s}_candles.json"
    if path.exists():
        bars[s] = json.loads(path.read_text(encoding="utf-8"))
hashes = {}
for s in inp["available"]:
    path = Path(inp["bars_dir"]) / f"{s}_candles.json"
    hashes[s] = ohlcv_hash(json.loads(path.read_text(encoding="utf-8")))
trade = [s for s in trade_names if s in bars]
fire = [s for s in fire_names if s in bars]
pre = wfc.cell_calendar({s: bar_dates(bars[s]) for s in trade}, held_out_months=cfg["held_out_months"])
liq = {s: basket.dollar_volume(bars[s], pre.heldout_start) for s in trade}
sample = basket.sample_basket(trade, liq, per_sector=cfg["basket"]["per_sector"])
print(json.dumps({"trade_names": trade_names, "fire_names": fire_names, "trade": trade, "fire": fire,
                  "sample": list(sample.symbols), "heldout_start": str(pre.heldout_start),
                  "ohlcv_hashes": hashes,
                  "modules": {n: m.__file__ for n, m in mods.items() if getattr(m, "__file__", None)}}))
'''


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=60)


def check_worktree(worktree: Path, pinned_commit: str) -> None:
    head = _git(worktree, "rev-parse", "HEAD")
    if head.returncode != 0:
        raise DerivationRefused(f"{worktree} is not a git worktree")
    if head.stdout.strip() != pinned_commit:
        raise DerivationRefused(f"pinned worktree HEAD {head.stdout.strip()} differs from PINNED_COMMIT.txt {pinned_commit}")
    status = _git(worktree, "status", "--porcelain")
    if status.returncode != 0 or status.stdout.strip():
        raise DerivationRefused("the pinned worktree is not clean")


def verify_bars(bars_dir: Path, hashes_csv: Path, manifest_bytes: bytes, manifest: dict) -> list[str]:
    """Every file in ``bars_dir`` against the export hash list and the manifest; returns the symbols."""
    with open(hashes_csv, newline="", encoding="utf-8-sig") as f:
        listed = {row["File"]: row["Hash"].lower() for row in csv.DictReader(f)}
    present = {p.name for p in Path(bars_dir).iterdir() if p.is_file()}
    if present != set(listed):
        missing, extra = sorted(set(listed) - present), sorted(present - set(listed))
        raise DerivationRefused(f"bars directory differs from the hash list: missing {missing[:5]}, extra {extra[:5]}")
    for name in sorted(listed):
        if _sha((Path(bars_dir) / name).read_bytes()) != listed[name]:
            raise DerivationRefused(f"bar file {name} does not match its sha256 in the hash list")
    if _sha(manifest_bytes) != listed.get("manifest.json"):
        raise DerivationRefused("the export manifest does not match manifest.json in the hash list")
    files = manifest.get("files") or {}
    if len(listed) - 1 != len(files):
        raise DerivationRefused(f"{len(listed) - 1} bar files verified, the manifest lists {len(files)}")
    for symbol, meta in files.items():
        if listed.get(meta.get("file")) != meta.get("sha256"):
            raise DerivationRefused(f"manifest sha256 for {symbol} differs from the hash list")
    return sorted(files)


def run_child(code_root: Path, worktree_backend: Path, inputs: dict) -> dict:
    """The derivation in an isolated Python 3.11 subprocess (G2)."""
    done = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD, str(code_root), str(worktree_backend)],
                          input=json.dumps(inputs), capture_output=True, text=True, cwd=worktree_backend,
                          timeout=3600)
    try:
        out = json.loads(done.stdout.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        raise DerivationRefused(f"the derivation subprocess failed: {done.stderr.strip()[-500:]}") from None
    if "refused" in out:
        raise DerivationRefused(out["refused"])
    if done.returncode != 0:
        raise DerivationRefused(f"the derivation subprocess exited {done.returncode}")
    return out


def check_lists(out: dict, *, manifest: dict, header: dict, symbols: list[str], available: list[str]) -> None:
    """G1: unfiltered lists against the manifest, bars-filtered lists against the header and manifest ∩
    available, sample size, ohlcv hashes and the union. Never mixed."""
    uni = manifest.get("universes") or {}
    if symbols != list(uni.get("selected") or []):
        raise DerivationRefused("symbols.txt differs from the manifest's selected universe")
    for key, name in (("trade_names", "trade"), ("fire_names", "fire")):
        if out[key] != list(uni.get(name) or []):
            raise DerivationRefused(f"unfiltered {name} list ({len(out[key])}) differs from the manifest's "
                                    f"({len(uni.get(name) or [])})")
    avail = set(available)
    if sorted(manifest.get("available") or []) != sorted(available):
        raise DerivationRefused("verified bar files differ from the manifest's available list")
    for key, size_key, name in (("trade", "trade_universe_size", "trade"),
                                ("fire", "fire_rate_universe_size", "fire")):
        expected = [s for s in uni.get(name) or [] if s in avail]
        if out[key] != expected:
            raise DerivationRefused(f"bars-filtered {name} list differs from the manifest's {name} ∩ available")
        if len(out[key]) != header.get(size_key):
            raise DerivationRefused(f"bars-filtered {name} size {len(out[key])} differs from the header's "
                                    f"{size_key} {header.get(size_key)}")
    if len(out["sample"]) != header.get("sample_size"):
        raise DerivationRefused(f"derived sample size {len(out['sample'])} differs from the header's "
                                f"{header.get('sample_size')}")
    for symbol, meta in (manifest.get("files") or {}).items():
        if out["ohlcv_hashes"].get(symbol) != meta.get("ohlcv_hash"):
            raise DerivationRefused(f"ohlcv_hash of {symbol} differs from the manifest")


def derive(*, repo: Path, worktree: Path, pinned_commit: str, bars_dir: Path, hashes_csv: Path,
           symbols_file: Path, manifest_bytes: bytes, manifest: dict, header: dict,
           code_root: Path | None = None) -> tuple[dict, dict]:
    """Verify, derive and check; return (the per-cell ``universe`` block, the derivation report)."""
    check_worktree(Path(worktree), pinned_commit)
    available = verify_bars(Path(bars_dir), Path(hashes_csv), manifest_bytes, manifest)
    symbols_bytes = Path(symbols_file).read_bytes()
    # The published J1 symbols.txt is one comma-separated line; one symbol per line is read the same way.
    symbols = [s.strip().upper() for s in symbols_bytes.decode("utf-8-sig").replace(",", "\n").splitlines()
               if s.strip()]
    backend = Path(worktree).resolve() / "backend"
    out = run_child(Path(code_root) if code_root else backend, backend,
                    {"symbols": symbols, "bars_dir": str(Path(bars_dir).resolve()), "available": available,
                     "guarded_modules": list(GUARDED_MODULES), "guarded_paths": [list(p) for p in GUARDED_PATHS]})
    check_lists(out, manifest=manifest, header=header, symbols=symbols, available=available)
    blobs = {}
    for path in BLOB_PATHS:
        done = _git(Path(repo), "rev-parse", f"{pinned_commit}:{path}")
        blobs[path] = done.stdout.strip() if done.returncode == 0 else None
    lists = {"sample": out["sample"], "trade": out["trade"], "fire": out["fire"]}
    block = {"derived_from": pinned_commit, "symbols_txt_sha256": _sha(symbols_bytes), "bars_verified": True,
             "lists_sha256": {k: _canon_sha(v) for k, v in lists.items()}, "blobs": blobs}
    report = {"derived_from": pinned_commit, "symbols_txt_sha256": block["symbols_txt_sha256"],
              "manifest_sha256": _sha(manifest_bytes), "bar_files_verified": len(available),
              "counts": {"selected": len(symbols), "trade_unfiltered": len(out["trade_names"]),
                         "fire_unfiltered": len(out["fire_names"]), "trade": len(out["trade"]),
                         "fire": len(out["fire"]), "sample": len(out["sample"])},
              "heldout_start": out["heldout_start"], "lists": lists, "lists_sha256": block["lists_sha256"],
              "blobs": blobs}
    return block, report
