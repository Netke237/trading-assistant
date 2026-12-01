"""Provenance chain, output record, freeze guard and markdown reports (T3, ticket 08c part 2).

Implements plan section 2a (one code identity from signals to holdout), section 2 steps 3-5
and section 4 item 11 of ``docs/superpowers/plans/2026-12-01-stocks-horizon-t3-research-script-
plan.md`` against the approved protocol (sections 4 sealing rule, 7, 8, 10).

Sealing: ``run_report`` and ``freeze_draft`` never open, read, hash or list the holdout signal
file or its directory; they only carry the sha256 STRING the signals manifest lists for it.
``check_freeze`` (run by ``run_holdout`` only, after Kenneth approved a freeze) hashes the
holdout file's bytes to compare them with the pins, and ``read_holdout`` is the one function
that parses it, after re-verifying its sha256. The script never writes an approved freeze: a
draft always has ``approved_by`` and ``approved_on`` set to null; Kenneth fills them by hand.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import scipy

from app.services.horizon_tuning import NOT_APPLIED
from app.services.scorer_research import signals, stages, stats

SCHEMA = 1
SEED = stats.SEED
PROTOCOL_PATH = "docs/superpowers/plans/2026-12-01-stocks-horizon-t3-protocol.md"
PROTOCOL_DECISION_ID = "STOCKS-HORIZON-T3-PROTOCOL-2026-12-01"
FREEZE_DECISION_ID = "STOCKS-HORIZON-T3-FREEZE"
OPEN_SEGMENTS = ("TRAIN", "VALIDATION", "RECENT")
HOLDOUT = "HOLDOUT"
UNSEAL_MARKER = "UNSEALED.json"   # <signals_dir>/holdout/UNSEALED.json: the single look has been taken

_REPO_ROOT = Path(__file__).resolve().parents[4]
_PACKAGE_DIR = "backend/app/services/scorer_research"
_EXTRA_FILES = (
    "backend/scripts/scorer_research.py",
    "backend/app/routers/stock_scan.py",
    "backend/app/services/config_loader.py",
    "backend/app/services/horizon_tuning/gates.py",
    "backend/app/scoring/stock_scorer.py",
    "backend/app/scoring/signal_confidence.py",
    "backend/config/scoring_rules.yaml",
    "backend/config/universe_exclusions.yaml",
    "backend/config/strategy_params.yaml",
    "backend/app/data/universe_exclusions.py",
)
# freeze pin name -> covered file whose LF-normalised sha256 it pins
_FILE_PINS = {
    "scoring_rules_yaml_sha256": "backend/config/scoring_rules.yaml",
    "stock_scorer_py_sha256": "backend/app/scoring/stock_scorer.py",
    "signal_confidence_py_sha256": "backend/app/scoring/signal_confidence.py",
}
PIN_KEYS = ("code_sha256", "export_manifest_sha256", "signals_manifest_sha256", "selection_sha256",
            "holdout_file_sha256") + tuple(_FILE_PINS)

# The label tuning reports carry (horizon_tuning/report.py), reused verbatim.
SURVIVORSHIP_LABEL = (
    "survivorship / bull-market label: the universe is today's constituents only (no delisted names), "
    "and the history is mostly a bull market; results overstate what a point-in-time universe would show.")
DEMOTE_ONLY_CAPS = (
    "pullback rule cap (demote-only status cap)",
    "confidence cap (demote-only status cap)",
    "regime cap (demote-only status cap)",
    "fundamentals cap (demote-only status cap)",
)
LIMITS = (
    "Raw-band only status: every figure is about the price-derived raw score band (PASS >= 55, "
    "CAUTION >= 35, REJECT below); the demote-only caps and the other non-replayable gates are not "
    "replayed, so nothing here describes the final live status.",
    "Survivorship: today's constituents only, no delisted names; the oldest data (the holdout) is the "
    "most affected. Rank-based, within-month statistics mitigate but do not remove it.",
    "The holdout is older than the training data and from a different market regime.",
    "adj_factor risk: the provider's adjustment is as of the fetch date, rows from earlier fetches can "
    "carry stale factors; the risk is unquantified.",
    "Live weights are unchanged under every outcome of this run; a live change needs ticket 09, its own "
    "audited plan and a re-tune of every adopted cell.",
    "Stage B selection is deflated only by reporting the number of candidates tried (286 per horizon) and "
    "by the single-look holdout.",
    "Net R, forward returns and absolute mean R are reported beside the primary gross-R statistics and "
    "never enter a class or a selection.",
)

_HEX64 = re.compile(r"[0-9a-f]{64}")
_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


class RecordError(ValueError):
    """A provenance, integrity or single-shot rule was violated."""


class FreezeRefused(RecordError):
    """The holdout freeze is missing, unapproved or no longer matches the current state."""


# ----------------------------------------------------------------------- hashes / code identity

def sha256_file(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _short(h) -> str:
    return str(h)[:12] if h else "none"


def _root(root) -> Path:
    return Path(root) if root is not None else _REPO_ROOT


def code_files(root=None) -> list[str]:
    """Repo-relative POSIX paths covered by ``code_sha256`` (sorted): the whole scorer_research
    package, the CLI, and the replay dependencies (plan section 2a)."""
    pkg_dir = _root(root) / _PACKAGE_DIR
    pkg = [f"{_PACKAGE_DIR}/{p.name}" for p in pkg_dir.glob("*.py") if p.is_file()] if pkg_dir.is_dir() else []
    return sorted(set(pkg) | set(_EXTRA_FILES))


def code_manifest(root=None, *, require_all: bool = True) -> dict[str, str | None]:
    """``{path: sha256 of the LF-normalised bytes}``. A missing file raises ``FileNotFoundError``
    when ``require_all`` else is recorded as None."""
    base = _root(root)
    out: dict[str, str | None] = {}
    for rel in code_files(root):
        f = base / rel
        if f.is_file():
            out[rel] = _sha256(f.read_bytes().replace(b"\r\n", b"\n"))
        elif require_all:
            raise FileNotFoundError(f"covered code file is missing: {rel}")
        else:
            out[rel] = None
    return out


def code_sha256(root=None, *, require_all: bool = True) -> str:
    """sha256 over the sorted lines ``f"{path}\\0{file_sha}\\n"`` (a missing file counts as MISSING)."""
    m = code_manifest(root, require_all=require_all)
    text = "".join(f"{p}\0{m[p] if m[p] is not None else 'MISSING'}\n" for p in sorted(m))
    return _sha256(text.encode("utf-8"))


def versions() -> dict:
    return {"python": sys.version.split()[0], "numpy": np.__version__, "scipy": scipy.__version__}


def _git_commit(root) -> str | None:
    try:
        p = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(_root(root)), capture_output=True, text=True,
                           timeout=20, check=False)
        out = (p.stdout or "").strip()
        return out if p.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", out) else None
    except Exception:  # noqa: BLE001 - recorded, never pinned: any failure means "unknown"
        return None


def provenance(command_line, *, root=None, require_all: bool = True, code_hash: str | None = None) -> dict:
    """What a run records about itself. ``code_hash`` overrides the computed hash (tests only)."""
    files = code_manifest(root, require_all=require_all)
    return {
        "code_sha256": code_hash if code_hash is not None else code_sha256(root, require_all=require_all),
        "code_files": files,
        "versions": versions(),
        "git_commit": _git_commit(root),
        "command_line": command_line,
        "protocol": PROTOCOL_PATH,
        "protocol_decision_id": PROTOCOL_DECISION_ID,
        "seed": SEED,
    }


# ---------------------------------------------------------------------------- json and files

def _dumps(obj) -> str:
    return json.dumps(stages.jsonable(obj), sort_keys=True, indent=1, allow_nan=False) + "\n"


def _write_text(path, text: str) -> None:
    Path(path).write_bytes(text.encode("utf-8"))   # bytes: no newline translation, always LF


def _read_json_file(path, what: str):
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise RecordError(f"cannot read {what} {p}: {exc}") from exc
    try:
        return json.loads(raw), _sha256(raw)
    except ValueError as exc:
        raise RecordError(f"{what} {p} is not valid JSON: {exc}") from exc


def load_signals_manifest(signals_dir) -> tuple[dict, str]:
    """``(manifest, sha256 of the raw signals_manifest.json bytes)``."""
    obj, sha = _read_json_file(Path(signals_dir) / "signals_manifest.json", "signals manifest")
    if not isinstance(obj, dict):
        raise RecordError("signals manifest is not a JSON object")
    return obj, sha


def _load_verified(path, expected_sha256: str) -> dict:
    """Verify the file's sha256, then parse exactly the verified bytes (via a private copy, so the
    bytes read are the bytes hashed)."""
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise RecordError(f"cannot read signal file {p.name}: {exc}") from exc
    if _sha256(raw) != expected_sha256:
        raise RecordError(f"sha256 mismatch for signal file {p.name}: the file differs from its manifest entry")
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / p.name
        tmp.write_bytes(raw)
        return signals.read_signal_file(tmp)


def _segment_entry(manifest: dict, seg: str) -> dict:
    entry = (manifest.get("files") or {}).get(seg)
    if not isinstance(entry, dict) or not entry.get("file") or not entry.get("sha256"):
        raise RecordError(f"signals manifest has no file entry for segment {seg}")
    name = entry["file"]
    if not isinstance(name, str) or Path(name).name != name or "holdout" in name.lower():
        raise RecordError(f"unsafe or holdout file name {name!r} for segment {seg}")
    return entry


def stage_files(signals_dir, manifest: dict) -> dict[str, dict]:
    """TRAIN, VALIDATION and RECENT columns, each file verified against the manifest first.
    Nothing else is read: the holdout is not touched."""
    out = {}
    for seg in OPEN_SEGMENTS:
        entry = _segment_entry(manifest, seg)
        out[seg] = _load_verified(Path(signals_dir) / entry["file"], entry["sha256"])
    return out


def _segment_dates(manifest: dict, seg: str) -> tuple[dt.date, dt.date]:
    try:
        lo, hi = manifest["segments"][seg]
        return dt.date.fromisoformat(lo), dt.date.fromisoformat(hi)
    except (KeyError, TypeError, ValueError) as exc:
        raise RecordError(f"signals manifest has no usable segment dates for {seg}") from exc


def _weights(manifest: dict) -> dict:
    w = manifest.get("weights")
    for h in signals.SCORING_HORIZONS:
        if not isinstance(w, dict) or not isinstance(w.get(h), dict) or any(k not in w[h] for k in signals.RULES):
            raise RecordError(f"signals manifest has no live weights for {h}")
    return w


# ------------------------------------------------------------------------------ chain checks

def _check_manifest_code(manifest: dict, current: str) -> None:
    recorded = (manifest.get("provenance") or {}).get("code_sha256")
    if recorded != current:
        raise RecordError(
            f"signals manifest code_sha256 {_short(recorded)} differs from the current tree {_short(current)}: "
            "the signals were built by other code or config; rebuild the signals (and re-run report)")


def _check_selection(selection: dict, manifest: dict, msha: str, current: str) -> None:
    if selection.get("code_sha256") != current:
        raise RecordError(f"selection.json code_sha256 {_short(selection.get('code_sha256'))} differs from the "
                          f"current tree {_short(current)}; re-run report")
    if selection.get("export_manifest_sha256") != manifest.get("export_manifest_sha256"):
        raise RecordError("selection.json export_manifest_sha256 differs from the export manifest sha256 "
                          "recorded in the signals manifest")
    if selection.get("signals_manifest_sha256") != msha:
        raise RecordError(
            f"selection.json signals_manifest_sha256 {_short(selection.get('signals_manifest_sha256'))} is not "
            f"the sha256 of the signals manifest {_short(msha)}: the signals manifest changed, or selection.json "
            "belongs to other signals")


def _load_selection(path) -> tuple[dict, str]:
    sel, sha = _read_json_file(path, "selection.json")
    if not isinstance(sel, dict) or sel.get("schema") != SCHEMA or not isinstance(sel.get("horizons"), dict):
        raise RecordError("selection.json has an unexpected shape")
    for h in signals.SCORING_HORIZONS:
        entry = sel["horizons"].get(h)
        if not isinstance(entry, dict) or "weights" not in entry:
            raise RecordError(f"selection.json has no entry for {h}")
        w = entry["weights"]
        if w is not None and (not isinstance(w, dict) or any(k not in w for k in signals.RULES)):
            raise RecordError(f"selection.json weights for {h} are malformed")
    return sel, sha


def _selected_weights(selection: dict) -> dict:
    return {h: selection["horizons"][h]["weights"] for h in signals.SCORING_HORIZONS}


def _selection_for_stages(selection: dict) -> dict:
    """selection.json in the shape ``stages.evaluate_holdout`` expects."""
    out = {}
    for h in signals.SCORING_HORIZONS:
        w = selection["horizons"][h]["weights"]
        out[h] = {"selected": {"weights": dict(w)} if w else None, "reason": selection["horizons"][h].get("reason")}
    return out


# ------------------------------------------------------------------------------ report run

def _current_code(code_hash, require_all) -> str:
    return code_hash if code_hash is not None else code_sha256(require_all=require_all)


def run_report(signals_dir, out_dir, *, resamples: int = stats.RESAMPLES, code_hash: str | None = None,
               command_line=None, require_all: bool = True) -> dict:
    """Stage A and Stage B on TRAIN, VALIDATION and RECENT only; writes ``result.json``,
    ``selection.json`` and ``report.md`` into the NEW directory ``out_dir``."""
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise RecordError(f"report output directory exists: {out_dir}")
    manifest, msha = load_signals_manifest(signals_dir)
    current = _current_code(code_hash, require_all)
    _check_manifest_code(manifest, current)
    weights = _weights(manifest)
    cols = stage_files(signals_dir, manifest)
    months = {seg: stages.segment_months(*_segment_dates(manifest, seg)) for seg in OPEN_SEGMENTS}
    stage_a = stages.stage_a(cols, months, weights, resamples=resamples)
    stage_b = stages.stage_b(cols["TRAIN"], cols["VALIDATION"], months["TRAIN"], months["VALIDATION"], weights)
    prov = provenance(command_line, require_all=require_all, code_hash=current)
    universe = manifest.get("universe") or {}
    export_sha = manifest.get("export_manifest_sha256")
    result = {
        "schema": SCHEMA,
        "protocol": PROTOCOL_PATH,
        "protocol_decision_id": PROTOCOL_DECISION_ID,
        "provenance": prov,
        "code_sha256": current,
        "signals_manifest_sha256": msha,
        "export_manifest_sha256": export_sha,
        "holdout_file_sha256": (manifest.get("holdout_file") or {}).get("sha256"),
        "segments": manifest.get("segments"),
        "effective_signal_dates": {k: v for k, v in (manifest.get("effective_signal_dates") or {}).items()
                                   if k != HOLDOUT},
        "universe": {
            "n_symbols": len(universe.get("symbols") or []),
            "n_excluded": len(universe.get("excluded") or []),
            "n_missing": len(universe.get("missing") or []),
            "n_short": len(universe.get("short_symbols") or []),
            "excluded": universe.get("excluded") or [],
            "missing": universe.get("missing") or [],
            "short_symbols": universe.get("short_symbols") or [],
        },
        "survivorship": SURVIVORSHIP_LABEL,
        "not_replayed": list(NOT_APPLIED) + list(DEMOTE_ONLY_CAPS),
        "cost_per_leg": manifest.get("cost_per_leg"),
        "barriers": manifest.get("barriers"),
        "floors": manifest.get("floors"),
        "counters": {k: v for k, v in (manifest.get("counters") or {}).items() if not k.endswith("|" + HOLDOUT)},
        "weights": weights,
        "stage_a": stage_a,
        "stage_b": stage_b,
        "candidates_tried": {h: stage_b[h]["candidates_tried"] for h in signals.SCORING_HORIZONS},
        "resamples": int(resamples),
        "seed": SEED,
        "limits": list(LIMITS),
    }
    selection = {
        "schema": SCHEMA,
        "decision_id": PROTOCOL_DECISION_ID,
        "code_sha256": current,
        "export_manifest_sha256": export_sha,
        "signals_manifest_sha256": msha,
        "horizons": {
            h: {"weights": (stage_b[h]["selected"] or {}).get("weights"),
                "J": (stage_b[h]["selected"] or {}).get("J"),
                "reason": stage_b[h]["reason"],
                "candidates_tried": stage_b[h]["candidates_tried"]}
            for h in signals.SCORING_HORIZONS},
    }
    result = stages.jsonable(result)
    out_dir.mkdir(parents=True, exist_ok=False)
    _write_text(out_dir / "result.json", _dumps(result))
    _write_text(out_dir / "selection.json", _dumps(selection))
    _write_text(out_dir / "report.md", render_report(result))
    return result


# ---------------------------------------------------------------------------------- freeze

def freeze_draft(signals_dir, selection_path, out_path, *, code_hash: str | None = None,
                 require_all: bool = True) -> dict:
    """Write a DRAFT freeze (``approved_by`` and ``approved_on`` null) for Kenneth to review.
    The holdout file is not opened: its sha256 string comes from the signals manifest."""
    out_path = Path(out_path)
    if out_path.exists():
        raise RecordError(f"freeze draft output exists: {out_path}")
    manifest, msha = load_signals_manifest(signals_dir)
    hold = manifest.get("holdout_file")
    if not isinstance(hold, dict) or not hold.get("file") or not hold.get("sha256"):
        raise RecordError("the signals manifest has no holdout_file: build the signals with --build-holdout "
                          "before drafting a freeze")
    current = _current_code(code_hash, require_all)
    _check_manifest_code(manifest, current)
    selection, ssha = _load_selection(selection_path)
    _check_selection(selection, manifest, msha, current)
    files = code_manifest(require_all=require_all)
    pins = {k: files.get(path) for k, path in _FILE_PINS.items()}
    if any(v is None for v in pins.values()):
        raise RecordError("a file the freeze pins is missing from the current tree")
    draft = {
        "schema": SCHEMA,
        "decision_id": FREEZE_DECISION_ID,
        "approved_by": None,
        "approved_on": None,
        "selected_weights": _selected_weights(selection),
        "code_sha256": current,
        "export_manifest_sha256": manifest.get("export_manifest_sha256"),
        "signals_manifest_sha256": msha,
        "selection_sha256": ssha,
        "holdout_file_sha256": hold["sha256"],
        **pins,
        "note": "DRAFT written by the script. Kenneth approves by hand: set approved_by and approved_on "
                "(YYYY-MM-DD). The script never approves a freeze.",
    }
    _write_text(out_path, _dumps(draft))
    return stages.jsonable(draft)


_TOKEN = object()


@dataclasses.dataclass(frozen=True)
class FreezeCheck:
    """The verified values behind an approved freeze. Only ``check_freeze`` makes one."""
    freeze_path: Path
    freeze_sha256: str
    approved_by: str
    approved_on: str
    selected_weights: dict
    code_sha256: str
    export_manifest_sha256: str
    signals_manifest_sha256: str
    selection_sha256: str
    holdout_file_sha256: str
    holdout_path: Path
    manifest: dict = dataclasses.field(repr=False)
    selection: dict = dataclasses.field(repr=False)
    _token: object = dataclasses.field(default=None, repr=False, compare=False)

    def __post_init__(self):
        if self._token is not _TOKEN:
            raise FreezeRefused("a FreezeCheck can only be produced by check_freeze")


def _today() -> dt.date:
    return dt.date.today()


def _approval(freeze: dict) -> tuple[str, str]:
    who = freeze.get("approved_by")
    if not isinstance(who, str) or not who.strip():
        raise FreezeRefused("the freeze is not approved: approved_by must be a non-empty string "
                            "(Kenneth approves by hand; the script never does)")
    day = freeze.get("approved_on")
    if not isinstance(day, str) or not _ISO_DAY.fullmatch(day):
        raise FreezeRefused("the freeze is not approved: approved_on must be an ISO date YYYY-MM-DD")
    try:
        when = dt.date.fromisoformat(day)
    except ValueError as exc:
        raise FreezeRefused(f"approved_on {day!r} is not a real date") from exc
    if when > _today():
        raise FreezeRefused(f"approved_on {day} is in the future")
    return who.strip(), day


def _marker_path(signals_dir) -> Path:
    return Path(signals_dir) / "holdout" / UNSEAL_MARKER


def _unsealed_message(marker: Path) -> str:
    when, fsha, prev = "an unknown time", None, "unknown"
    try:
        info = json.loads(marker.read_bytes().decode("utf-8"))
        if isinstance(info, dict):
            when = str(info.get("unsealed_at") or when)
            fsha = info.get("freeze_sha256")
            prev = str(info.get("out_dir") or prev)
    except (OSError, ValueError):
        pass   # an unreadable marker still refuses; only the detail is lost
    return (f"this holdout was already unsealed on {when} for the freeze with sha {_short(fsha)}: the holdout is "
            f"looked at once and the run is not repeated, whatever --out is used (previous output directory: "
            f"{prev}; marker: {marker}). Do not delete the marker; report to the board agent.")


def check_freeze(freeze_path, signals_dir, selection_path, *, code_hash: str | None = None,
                 require_all: bool = True) -> FreezeCheck:
    """Refuse (``FreezeRefused``) unless the freeze is approved and every pin still matches, and the
    holdout has not been unsealed before (the marker is checked first, before any read or hash)."""
    marker = _marker_path(signals_dir)
    if marker.exists():
        raise FreezeRefused(_unsealed_message(marker))
    try:
        return _check_freeze(freeze_path, signals_dir, selection_path, code_hash, require_all)
    except FreezeRefused:
        raise
    except RecordError as exc:
        raise FreezeRefused(str(exc)) from exc


def _check_freeze(freeze_path, signals_dir, selection_path, code_hash, require_all) -> FreezeCheck:
    fpath = Path(freeze_path)
    if not fpath.is_file():
        raise FreezeRefused(f"no freeze file at {fpath}: the holdout stays sealed until Kenneth approves a freeze")
    freeze, fsha = _read_json_file(fpath, "freeze file")
    if not isinstance(freeze, dict):
        raise FreezeRefused("the freeze file is not a JSON object")
    if freeze.get("schema") != SCHEMA:
        raise FreezeRefused(f"unsupported freeze schema {freeze.get('schema')!r}")
    if freeze.get("decision_id") != FREEZE_DECISION_ID:
        raise FreezeRefused(f"freeze decision_id must be {FREEZE_DECISION_ID}")
    who, day = _approval(freeze)

    sdir = Path(signals_dir)
    manifest, msha = load_signals_manifest(sdir)
    hold = manifest.get("holdout_file")
    if not isinstance(hold, dict) or not hold.get("file") or not hold.get("sha256"):
        raise FreezeRefused("the signals manifest has no holdout_file")
    base = sdir.resolve()
    hpath = (sdir / str(hold["file"])).resolve()
    if base != hpath and base not in hpath.parents:
        raise FreezeRefused(f"the holdout file path {hold['file']!r} points outside the signals directory")

    current = _current_code(code_hash, require_all)
    _check_manifest_code(manifest, current)
    selection, ssha = _load_selection(selection_path)
    _check_selection(selection, manifest, msha, current)

    if not hpath.is_file():
        raise FreezeRefused(f"the holdout file {hold['file']} does not exist")
    actual = sha256_file(hpath)
    if actual != hold["sha256"]:
        raise FreezeRefused(f"holdout file sha256 {_short(actual)} differs from the signals manifest's "
                            f"{_short(hold['sha256'])}")

    files = code_manifest(require_all=require_all)
    expected = {"code_sha256": current, "export_manifest_sha256": manifest.get("export_manifest_sha256"),
                "signals_manifest_sha256": msha, "selection_sha256": ssha, "holdout_file_sha256": actual,
                **{k: files.get(path) for k, path in _FILE_PINS.items()}}
    for key in PIN_KEYS:
        pinned = freeze.get(key)
        if not isinstance(pinned, str) or not _HEX64.fullmatch(pinned):
            raise FreezeRefused(f"freeze pin {key} is missing or not a sha256")
        if expected[key] is None or pinned != expected[key]:
            raise FreezeRefused(f"freeze pin {key} {_short(pinned)} does not match the current "
                                f"{_short(expected[key])}: something changed after the freeze was drafted")
    selected = _selected_weights(selection)
    if freeze.get("selected_weights") != selected:
        raise FreezeRefused("selected_weights in the freeze differ from selection.json")
    return FreezeCheck(
        freeze_path=fpath, freeze_sha256=fsha, approved_by=who, approved_on=day, selected_weights=selected,
        code_sha256=current, export_manifest_sha256=manifest["export_manifest_sha256"],
        signals_manifest_sha256=msha, selection_sha256=ssha, holdout_file_sha256=actual, holdout_path=hpath,
        manifest=manifest, selection=selection, _token=_TOKEN)


def read_holdout(check: FreezeCheck) -> dict:
    """The only reader of the holdout signal file: re-verifies its sha256 against the freeze first."""
    if not isinstance(check, FreezeCheck):
        raise FreezeRefused("read_holdout needs the FreezeCheck that check_freeze returns")
    return _load_verified(check.holdout_path, check.holdout_file_sha256)


def _write_unseal_marker(signals_dir, check: FreezeCheck, out_dir, command_line) -> None:
    """Create ``<signals_dir>/holdout/UNSEALED.json`` exclusively (``x``) and fsync it. Never removed."""
    marker = _marker_path(signals_dir)
    text = _dumps({
        "unsealed_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "freeze_sha256": check.freeze_sha256,
        "code_sha256": check.code_sha256,
        "out_dir": str(out_dir),
        "command_line": command_line,
    })
    try:
        f = open(marker, "x", encoding="utf-8", newline="\n")
    except FileExistsError as exc:
        raise FreezeRefused(_unsealed_message(marker)) from exc
    with f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


def run_holdout(signals_dir, freeze_path, selection_path, out_dir, *, resamples: int = stats.RESAMPLES,
                code_hash: str | None = None, command_line=None, require_all: bool = True) -> dict:
    """The single holdout look. Refuses unless ``check_freeze`` passes (which also refuses once the
    ``holdout/UNSEALED.json`` marker exists); refuses an existing ``out_dir``; then, BEFORE reading the
    holdout, creates the marker exclusively and ``out_dir``, so a failed run still consumes the look
    whatever ``--out`` a rerun uses."""
    check = check_freeze(freeze_path, signals_dir, selection_path, code_hash=code_hash, require_all=require_all)
    out_arg = out_dir
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise RecordError(
            f"holdout output directory exists: {out_dir}. The holdout is evaluated once; a failed run also "
            "leaves its directory behind, so the same holdout is never looked at twice. A bug found afterwards "
            "is reported and the run is not repeated on the same holdout.")
    _write_unseal_marker(signals_dir, check, out_arg, command_line)
    out_dir.mkdir(parents=True, exist_ok=False)
    cols = read_holdout(check)
    manifest = check.manifest
    months = stages.segment_months(*_segment_dates(manifest, HOLDOUT))
    weights = _weights(manifest)
    held = stages.evaluate_holdout(cols, months, weights, _selection_for_stages(check.selection),
                                   resamples=resamples)
    result = stages.jsonable({
        "schema": SCHEMA,
        "protocol": PROTOCOL_PATH,
        "protocol_decision_id": PROTOCOL_DECISION_ID,
        "freeze_decision_id": FREEZE_DECISION_ID,
        "freeze_sha256": check.freeze_sha256,
        "approved_by": check.approved_by,
        "approved_on": check.approved_on,
        "provenance": provenance(command_line, require_all=require_all, code_hash=check.code_sha256),
        "code_sha256": check.code_sha256,
        "signals_manifest_sha256": check.signals_manifest_sha256,
        "export_manifest_sha256": check.export_manifest_sha256,
        "selection_sha256": check.selection_sha256,
        "holdout_file_sha256": check.holdout_file_sha256,
        "segment": manifest["segments"][HOLDOUT],
        "n_signals": int(len(cols["month"])),
        "weights": weights,
        "selection": {h: {k: check.selection["horizons"][h].get(k) for k in ("weights", "J", "reason",
                                                                               "candidates_tried")}
                      for h in signals.SCORING_HORIZONS},
        "holdout": held,
        "resamples": int(resamples),
        "seed": SEED,
        "survivorship": SURVIVORSHIP_LABEL,
        "limits": list(LIMITS),
    })
    _write_text(out_dir / "holdout_result.json", _dumps(result))
    _write_text(out_dir / "holdout_report.md", render_holdout_report(result))
    return result


# ------------------------------------------------------------------------------- rendering

def _num(x, nd: int = 3, signed: bool = False) -> str:
    if x is None or isinstance(x, (bool, str)):
        return "n/a"
    try:
        f = float(x)
    except (TypeError, ValueError):
        return "n/a"
    if not np.isfinite(f):
        return "n/a"
    return f"{f:+.{nd}f}" if signed else f"{f:.{nd}f}"


def _int(x) -> str:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return "n/a"
    return str(int(f)) if np.isfinite(f) else "n/a"


def _ci(c, nd: int = 3) -> str:
    if not isinstance(c, (list, tuple)) or len(c) != 2:
        return "n/a"
    lo, hi = _num(c[0], nd, True), _num(c[1], nd, True)
    return "n/a" if "n/a" in (lo, hi) else f"[{lo}, {hi}]"


def _txt(x) -> str:
    return "n/a" if x is None else str(x).replace("|", "/")


def _d(x) -> dict:
    return x if isinstance(x, dict) else {}


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return out + [""]


def _wtxt(w) -> str:
    w = _d(w)
    return "/".join(_num(w.get(k), 3) for k in signals.RULES) if w else "n/a"


_WLEGEND = "weights are written trend/pullback/trigger/vol"


def _class_cell(uv: dict) -> str:
    c = uv.get("class")
    return f"**{c}**" if c else "n/a"


def _flags(uv: dict) -> str:
    out = []
    if uv.get("inconclusive"):
        out.append("INCONCLUSIVE (minimum sample not met)")
    if uv.get("ic_ci_n_dropped"):
        out.append(f"{_int(uv.get('ic_ci_n_dropped'))} resamples dropped")
    return "; ".join(out) or "-"


def _cell_tables(cells: dict, *, with_class: bool = True) -> list[str]:
    """IC, quintile and band tables for ``{horizon: {direction: cell_report}}``."""
    ic_rows, q_rows, b_rows, s_rows = [], [], [], []
    for h in signals.SCORING_HORIZONS:
        for d in signals.DIRECTIONS:
            rep = _d(_d(cells.get(h)).get(d))
            uv, av, sec = _d(rep.get("user_view")), _d(rep.get("all_view")), _d(rep.get("secondary"))
            q, bs, bands = _d(uv.get("quintiles")), _d(av.get("band_spread")), _d(av.get("bands"))
            ic_rows.append([h, d, _int(rep.get("n_all")), _int(rep.get("n_visible")),
                            _int(uv.get("qualifying_months")), _int(uv.get("decisive")), _num(uv.get("ic"), 3, True),
                            _ci(uv.get("ic_ci")), _ci(uv.get("ic_ci_symbol")), _num(uv.get("p_adj_pos"), 3),
                            _class_cell(uv) if with_class else "-", _flags(uv)])
            means = q.get("means") if isinstance(q.get("means"), list) else []
            means = (list(means) + [None] * 5)[:5]
            q_rows.append([h, d] + [_num(m, 3, True) for m in means]
                          + [_num(q.get("spread"), 3, True), _ci(q.get("spread_ci")), _int(q.get("nondecreasing_steps"))])

            def band(name):
                b = _d(bands.get(name))
                return f"{_int(b.get('n'))} / {_num(b.get('mean_r_gross'), 3, True)}"
            b_rows.append([h, d, band("PASS"), band("CAUTION"), band("REJECT"), _num(bs.get("mean"), 3, True),
                           _ci(bs.get("ci")), _int(bs.get("qualifying_months"))])
            s_rows.append([h, d, _num(av.get("ic"), 3, True), _num(uv.get("pooled_ic"), 3, True),
                           _num(sec.get("ic_r_net"), 3, True), _num(sec.get("ic_fwd_atr_gross"), 3, True),
                           _num(sec.get("ic_fwd_atr_net"), 3, True), _num(sec.get("mean_r_gross"), 3, True),
                           _num(sec.get("mean_r_net"), 3, True)])
    out = ["IC (USER-VISIBLE view, within-month Spearman, score vs gross barrier R; CI = 95% percentile "
           "bootstrap):", ""]
    out += _table(["Horizon", "Direction", "n (all)", "n (visible)", "Qual. months", "Decisive", "IC",
                   "95% CI (month clusters)", "95% CI (symbol clusters)", "p adj (one-sided)", "Class", "Flags"],
                  ic_rows)
    out += ["Quintiles of the raw score (USER-VISIBLE view, mean gross R, month-averaged):", ""]
    out += _table(["Horizon", "Direction", "Q1", "Q2", "Q3", "Q4", "Q5", "Q5-Q1", "Q5-Q1 95% CI",
                   "Non-decreasing steps (of 4)"], q_rows)
    out += ["Bands (ALL view; n / mean gross R) and PASS minus REJECT band spread:", ""]
    out += _table(["Horizon", "Direction", "PASS", "CAUTION", "REJECT", "Band spread", "95% CI",
                   "Qual. months"], b_rows)
    out += ["Secondary figures (never decision-bearing): ALL-view IC, pooled IC, IC on net R and on forward "
            "return in ATR, absolute mean R:", ""]
    out += _table(["Horizon", "Direction", "IC (all view)", "Pooled IC", "IC net R", "IC fwd ATR gross",
                   "IC fwd ATR net", "Mean R gross", "Mean R net"], s_rows)
    return out


def _provenance_block(result: dict) -> list[str]:
    p = _d(result.get("provenance"))
    v = _d(p.get("versions"))
    out = ["## Provenance", ""]
    out += [f"- code_sha256: `{_txt(result.get('code_sha256'))}`",
            f"- signals manifest sha256: `{_txt(result.get('signals_manifest_sha256'))}`",
            f"- export manifest sha256: `{_txt(result.get('export_manifest_sha256'))}`",
            f"- holdout file sha256 (string from the manifest): `{_txt(result.get('holdout_file_sha256'))}`"]
    if result.get("selection_sha256"):
        out.append(f"- selection.json sha256: `{_txt(result.get('selection_sha256'))}`")
    if result.get("freeze_sha256"):
        out.append(f"- freeze file sha256: `{_txt(result.get('freeze_sha256'))}`")
    out += [f"- git commit (recorded, not pinned): `{_txt(p.get('git_commit'))}`",
            f"- python {_txt(v.get('python'))}, numpy {_txt(v.get('numpy'))}, scipy {_txt(v.get('scipy'))}",
            f"- seed {_int(result.get('seed'))}, bootstrap resamples {_int(result.get('resamples'))}",
            f"- command line: `{_txt(p.get('command_line'))}`",
            f"- protocol: `{_txt(p.get('protocol'))}` ({_txt(p.get('protocol_decision_id'))})", ""]
    files = _d(p.get("code_files"))
    if files:
        out += ["Covered code files (sha256 of the LF-normalised bytes):", ""]
        out += [f"- `{k}`: `{_short(v_) if v_ else 'MISSING'}`" for k, v_ in sorted(files.items())]
        out.append("")
    return out


def _limits_block(result: dict) -> list[str]:
    out = ["## Limits", ""]
    out += [f"- {x}" for x in (result.get("limits") or [])] or ["- n/a"]
    return out + [""]


def render_report(result: dict) -> str:
    """Human-readable report of a ``run_report`` result. Missing or non-finite figures print as n/a."""
    r = _d(result)
    lines = ["# STOCKS-HORIZON-T3 scorer research report (TRAIN, VALIDATION, RECENT; holdout sealed)", "",
             "Research output only: **live weights stay unchanged under every outcome.** Negative, "
             "inconclusive and no-change results are as important as positive ones.", ""]
    sb = _d(r.get("stage_b"))
    lines += ["## Stage B selection summary", ""]
    rows = []
    for h in signals.SCORING_HORIZONS:
        b = _d(sb.get(h))
        sel = b.get("selected")
        if isinstance(sel, dict):
            verdict = f"selected {_wtxt(sel.get('weights'))} (J {_num(sel.get('J'), 3, True)})"
        else:
            verdict = f"no change: {_txt(b.get('reason'))}"
        rows.append([h, verdict, _int(b.get("candidates_tried")), _wtxt(_d(b.get("live")).get("weights")),
                     _num(_d(b.get("live")).get("J"), 3, True)])
    lines += _table(["Horizon", "Result", "Candidates tried", "Live weights", "Live J"], rows)
    lines += [f"({_WLEGEND}.)", ""]
    lines += _limits_block(r)

    u = _d(r.get("universe"))
    lines += ["## Universe", "",
              f"- symbols used: {_int(u.get('n_symbols'))}; excluded: {_int(u.get('n_excluded'))}; "
              f"missing from the export: {_int(u.get('n_missing'))}; too short to score: {_int(u.get('n_short'))}",
              f"- {_txt(r.get('survivorship'))}", ""]
    excl = u.get("excluded") or []
    if excl:
        lines += ["Excluded universe (`universe_exclusions.filter_symbols(purpose=\"evidence\")`, both scopes):", ""]
        lines += _table(["Symbol", "Scope", "Reason"], [[_txt(_d(e).get("symbol")), _txt(_d(e).get("scope")),
                                                         _txt(_d(e).get("reason"))] for e in excl])
    if u.get("missing"):
        lines += ["Missing from the export: " + ", ".join(_txt(s) for s in u["missing"]), ""]
    if u.get("short_symbols"):
        lines += ["Too short to score: " + ", ".join(_txt(s) for s in u["short_symbols"]), ""]

    segs = _d(r.get("segments"))
    eff = _d(r.get("effective_signal_dates"))
    rows = []
    for name in ("HOLDOUT", "TRAIN", "VALIDATION", "RECENT"):
        d_ = segs.get(name)
        e = _d(eff.get(name))
        rows.append([name, " .. ".join(_txt(x) for x in d_) if isinstance(d_, list) else "n/a",
                     "; ".join(f"{h}: {_txt(_d(e.get(h)).get('first'))} .. {_txt(_d(e.get(h)).get('last'))}"
                               for h in signals.SCORING_HORIZONS) if e else ("sealed" if name == "HOLDOUT" else "n/a")])
    lines += ["## Segments", ""] + _table(["Segment", "Signal dates", "Effective first .. last signal"], rows)
    lines += ["## Not replayed", "",
              "The price-derived raw score band is measured. These are not replayed and are outside every claim:",
              ""]
    lines += [f"- {x}" for x in (r.get("not_replayed") or [])] + [""]
    lines += ["Cost per leg: " + _num(r.get("cost_per_leg"), 4) + " (net R subtracts a round trip; "
              "the decision metrics use gross barrier R).", ""]

    lines += ["## Stage A: the live weights, measured (descriptive; nothing fitted)", ""]
    sa = _d(r.get("stage_a"))
    for seg in OPEN_SEGMENTS:
        lines += [f"### {seg}", ""]
        lines += _cell_tables(_d(sa.get(seg)))

    lines += ["## Stage B: candidate re-weighting (point estimates, no bootstrap)", "",
              f"Candidates tried per horizon: {_int(_d(r.get('candidates_tried')).get('Swing'))} (Swing), "
              f"{_int(_d(r.get('candidates_tried')).get('Position'))} (Position). "
              "Objective J = mean of the Bullish and Bearish VALIDATION user-view IC; a candidate is eligible "
              "only if its TRAIN IC is positive in both directions and no cell is INCONCLUSIVE.", ""]
    for h in signals.SCORING_HORIZONS:
        b = _d(sb.get(h))
        live = _d(b.get("live"))
        sel = b.get("selected")
        lines += [f"### {h}", ""]
        if isinstance(sel, dict):
            lines += [f"**Selected** {_wtxt(sel.get('weights'))} with J {_num(sel.get('J'), 3, True)} "
                      f"(live J {_num(live.get('J'), 3, True)}).", ""]
        else:
            lines += [f"**No change**: {_txt(b.get('reason'))}. Live weights {_wtxt(live.get('weights'))} stay "
                      f"the only variant evaluated for {h}.", ""]
        cands = [c for c in (b.get("candidates") or []) if _d(c).get("eligible")]
        lines += [f"Candidates tried: {_int(b.get('candidates_tried'))}; eligible: {len(cands)}.", ""]
        lic = _d(live.get("ic"))
        lines += _table(["Segment", "Live IC Bullish", "Live IC Bearish", "Qual. months (Bull/Bear)",
                         "Decisive (Bull/Bear)", "Inconclusive (Bull/Bear)"],
                        [[seg, _num(_d(lic.get(seg)).get("Bullish"), 3, True), _num(_d(lic.get(seg)).get("Bearish"), 3, True),
                          f"{_int(_d(_d(live.get('qualifying_months')).get(seg)).get('Bullish'))} / "
                          f"{_int(_d(_d(live.get('qualifying_months')).get(seg)).get('Bearish'))}",
                          f"{_int(_d(_d(live.get('decisive')).get(seg)).get('Bullish'))} / "
                          f"{_int(_d(_d(live.get('decisive')).get(seg)).get('Bearish'))}",
                          f"{_txt(_d(_d(live.get('inconclusive')).get(seg)).get('Bullish'))} / "
                          f"{_txt(_d(_d(live.get('inconclusive')).get(seg)).get('Bearish'))}"]
                         for seg in ("TRAIN", "VALIDATION")])
        top = sorted(cands, key=lambda c: -(c["J"] if isinstance(c.get("J"), (int, float)) else float("-inf")))[:5]
        if top:
            lines += ["Best eligible candidates by J:", ""]
            lines += _table(["Weights", "IC TRAIN Bull", "IC TRAIN Bear", "IC VAL Bull", "IC VAL Bear", "J"],
                            [[_wtxt(c.get("weights")), _num(c.get("ic_train_bull"), 3, True),
                              _num(c.get("ic_train_bear"), 3, True), _num(c.get("ic_val_bull"), 3, True),
                              _num(c.get("ic_val_bear"), 3, True), _num(c.get("J"), 3, True)] for c in top])
        lines += [f"({_WLEGEND}.)", ""]
    lines += _provenance_block(r)
    return "\n".join(lines).rstrip("\n") + "\n"


def render_holdout_report(result: dict) -> str:
    """Human-readable report of a ``run_holdout`` result (same prominence for every outcome)."""
    r = _d(result)
    h = _d(r.get("holdout"))
    cells = _d(h.get("cells"))
    roles = _d(h.get("roles"))
    lines = ["# STOCKS-HORIZON-T3 scorer research: HOLDOUT report (single look)", "",
             "This is the single look at the sealed holdout. No code or parameter change is allowed afterwards, "
             "a bug found later is reported and the run is not repeated on the same holdout. **Live weights "
             "stay unchanged under every outcome.** Negative, inconclusive and no-change results carry the "
             "same weight as positive ones.", "",
             f"- approved by {_txt(r.get('approved_by'))} on {_txt(r.get('approved_on'))}; "
             f"holdout signals: {_int(r.get('n_signals'))} over {' .. '.join(_txt(x) for x in (r.get('segment') or []))}",
             ""]
    lines += ["## Classes per cell", "",
              "Family 1 = the four cells of the live weights (Holm within the family). The selected candidate "
              "and each baseline are classified within their own family and never feed the decision inputs "
              "unless a candidate is worth taking to ticket 09.", ""]
    order = [n for n in ("live", "selected", "equal", "trend_only") if n in cells] or list(cells)
    label = {"live": "live weights (Family 1, decision)", "selected": "selected candidate (own family)",
             "equal": "equal weights (baseline)", "trend_only": "trend rule alone (baseline)"}
    for name in order:
        lines += [f"### {label.get(name, name)} (`{name}`)" + (f" [{_txt(roles.get(name))}]" if roles.get(name) else ""), ""]
        if name == "selected":
            lines += ["Weights per horizon: " + "; ".join(
                f"{hz} {_wtxt(dict(zip(signals.RULES, _d(h.get('variants')).get(hz, {}).get('selected') or [])))}"
                for hz in signals.SCORING_HORIZONS), ""]
        lines += _cell_tables(_d(cells.get(name)))

    lines += ["## Paired comparison: selected vs live (J on the holdout)", ""]
    paired = _d(h.get("paired"))
    sel = _d(r.get("selection"))
    rows, dir_rows = [], []
    for hz in signals.SCORING_HORIZONS:
        p = paired.get(hz)
        if not isinstance(p, dict):
            lines += [f"- {hz}: **no change**: no candidate was selected ({_txt(_d(sel.get(hz)).get('reason'))}); "
                      "live weights are the only variant evaluated for it."]
            continue
        rows.append([hz, _num(p.get("J_live"), 3, True), _num(p.get("J_selected"), 3, True),
                     _num(p.get("diff"), 3, True), _ci(p.get("diff_ci")), _num(p.get("p_pos"), 3),
                     _int(p.get("diff_n_dropped"))])
        for d in signals.DIRECTIONS:
            bd = _d(_d(p.get("by_direction")).get(d))
            dir_rows.append([hz, d, _num(bd.get("ic_live"), 3, True), _num(bd.get("ic_selected"), 3, True),
                             _num(bd.get("diff"), 3, True), _ci(bd.get("diff_ci"))])
    lines.append("")
    if rows:
        lines += _table(["Horizon", "J live", "J selected", "Difference", "95% CI (paired month clusters)",
                         "p (one-sided)", "Dropped resamples"], rows)
        lines += ["Per direction (no significant harm needs the CI upper bound of the IC difference not below 0):",
                  ""]
        lines += _table(["Horizon", "Direction", "IC live", "IC selected", "Difference", "95% CI"], dir_rows)
    f2 = _d(h.get("family2"))
    lines += [f"Family 2 (the paired J comparisons, Holm over m = {_int(f2.get('m'))} horizons):", ""]
    lines += _table(["Horizon", "p (one-sided)", "p adjusted"],
                    [[hz, _num(_d(f2.get("p_pos")).get(hz), 3), _num(_d(f2.get("p_adj")).get(hz), 3)]
                     for hz in signals.SCORING_HORIZONS])

    lines += ["## Worth taking to ticket 09?", ""]
    worth = _d(h.get("worth_taking_to_ticket_09"))
    for hz in signals.SCORING_HORIZONS:
        if worth.get(hz):
            lines.append(f"- {hz}: **WORTH TAKING TO TICKET 09** (re-weighting beats live on the holdout, "
                         "no significant harm).")
        else:
            lines.append(f"- {hz}: **no change** (re-weighting not worth taking to ticket 09).")
    lines += ["", "## Inputs for ticket 09", "",
              "Ranking is supported for a cell only if it DISCRIMINATES (user-visible view) and at least 3 of 4 "
              "quintile steps are non-decreasing; a filter is supported only if the PASS minus REJECT band "
              "spread CI lower bound is above 0. The choice itself is Kenneth's.", ""]
    rows = []
    t9 = _d(h.get("ticket09_inputs"))
    for hz in signals.SCORING_HORIZONS:
        for d in signals.DIRECTIONS:
            for variant, fig in _d(_d(t9.get(hz)).get(d)).items():
                fig = _d(fig)
                rows.append([hz, d, _txt(variant), _txt(fig.get("class")), _txt(fig.get("ranking_supported")),
                             _txt(fig.get("filter_supported")), _num(fig.get("ic"), 3, True), _ci(fig.get("ic_ci")),
                             _num(fig.get("quintile_spread"), 3, True), _int(fig.get("quintile_steps")),
                             _num(fig.get("band_spread"), 3, True), _ci(fig.get("band_spread_ci"))])
    lines += _table(["Horizon", "Direction", "Variant", "Class", "Ranking supported", "Filter supported", "IC",
                     "IC 95% CI", "Q5-Q1", "Steps", "Band spread", "Band spread 95% CI"], rows)
    lines += _limits_block(r)
    lines += _provenance_block(r)
    return "\n".join(lines).rstrip("\n") + "\n"
