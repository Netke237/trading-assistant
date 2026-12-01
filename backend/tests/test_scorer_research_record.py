"""STOCKS-HORIZON-T3 ticket 08c (part 2): scorer_research record (provenance chain, report,
freeze draft and guard, single-shot holdout runner, markdown renderers).

Synthetic signals directories only (``tests/scorer_research_fixtures.py``): no scorer run, no
database, no real data. Bootstrap resamples are small (RES) to keep the file quick.
"""
from __future__ import annotations

import builtins
import dataclasses
import datetime as dt
import gzip
import hashlib
import io
import json
import math
import os
import pathlib
import re
import shutil
import time
from pathlib import Path

import pytest

from app.services.horizon_tuning import NOT_APPLIED
from app.services.scorer_research import record, stages, stats
from app.services.scorer_research import signals as sg
from tests.scorer_research_fixtures import (CODE_SHA, EXPORT_SHA, HOLDOUT_REL, build_signals_dir,
                                            rewrite_json, rewrite_manifest, sha256_bytes)

RES = 170
KW = dict(code_hash=CODE_SHA, require_all=False)   # the CLI file does not exist yet: real-tree tests use require_all=False
OTHER = "b" * 64
REPO = Path(__file__).resolve().parents[2]


def _read(path) -> bytes:
    return Path(path).read_bytes()


def _json(path):
    return json.loads(_read(path))


# --------------------------------------------------------------------------- provenance

def _make_root(root: Path, *, pkg=("__init__.py", "stats.py", "record.py")) -> Path:
    """A temp tree that contains every covered file."""
    paths = [f"backend/app/services/scorer_research/{n}" for n in pkg] + [
        p for p in record.code_files(REPO) if "/scorer_research/" not in p]
    for p in paths:
        f = root / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(f"# {p}\nvalue = 1\n".encode())
    return root


def test_code_files_is_sorted_posix_and_names_every_dependency():
    files = record.code_files()
    assert files == sorted(files)
    assert all("\\" not in f and not f.startswith("/") for f in files)
    pkg = {p.name for p in (REPO / "backend/app/services/scorer_research").glob("*.py")}
    assert {f.rsplit("/", 1)[1] for f in files if "/scorer_research/" in f} == pkg
    for dep in ("backend/scripts/scorer_research.py", "backend/app/routers/stock_scan.py",
                "backend/app/services/config_loader.py", "backend/app/services/horizon_tuning/gates.py",
                "backend/app/scoring/stock_scorer.py", "backend/app/scoring/signal_confidence.py",
                "backend/config/scoring_rules.yaml", "backend/config/universe_exclusions.yaml",
                "backend/config/strategy_params.yaml", "backend/app/data/universe_exclusions.py",
                "backend/app/services/scorer_research/record.py"):
        assert dep in files
    assert record.code_files(REPO) == files


def test_code_manifest_real_tree_records_hashes_and_none_for_missing():
    m = record.code_manifest(require_all=False)
    assert set(m) == set(record.code_files())
    assert all(v is None or (len(v) == 64 and int(v, 16) >= 0) for v in m.values())
    assert m["backend/app/services/scorer_research/stats.py"] is not None
    assert m["backend/config/scoring_rules.yaml"] is not None


def test_code_sha256_is_the_hash_of_sorted_path_nul_filehash_lines(tmp_path):
    root = _make_root(tmp_path)
    m = record.code_manifest(root)
    expect = hashlib.sha256("".join(f"{p}\0{m[p]}\n" for p in sorted(m)).encode()).hexdigest()
    assert record.code_sha256(root) == expect
    assert m["backend/config/scoring_rules.yaml"] == hashlib.sha256(
        _read(root / "backend/config/scoring_rules.yaml")).hexdigest()


def test_code_sha256_ignores_crlf_checkout(tmp_path):
    a = _make_root(tmp_path / "lf")
    b = tmp_path / "crlf"
    shutil.copytree(a, b)
    for f in b.rglob("*"):
        if f.is_file():
            f.write_bytes(f.read_bytes().replace(b"\n", b"\r\n"))
    assert record.code_sha256(a) == record.code_sha256(b)
    assert record.code_manifest(a) == record.code_manifest(b)


def test_code_sha256_changes_with_any_covered_file(tmp_path):
    root = _make_root(tmp_path)
    base = record.code_sha256(root)
    for rel in record.code_files(root):
        f = root / rel
        old = f.read_bytes()
        f.write_bytes(old + b"# changed\n")
        assert record.code_sha256(root) != base, rel
        f.write_bytes(old)
    assert record.code_sha256(root) == base


def test_code_sha256_changes_when_a_package_file_is_added_or_removed(tmp_path):
    root = _make_root(tmp_path)
    base = record.code_sha256(root)
    new = root / "backend/app/services/scorer_research/extra.py"
    new.write_bytes(b"x = 1\n")
    added = record.code_sha256(root)
    assert added != base and "backend/app/services/scorer_research/extra.py" in record.code_files(root)
    new.unlink()
    assert record.code_sha256(root) == base
    (root / "backend/app/services/scorer_research/stats.py").unlink()
    assert record.code_sha256(root, require_all=False) != base


def test_code_sha256_ignores_files_that_are_not_covered(tmp_path):
    root = _make_root(tmp_path)
    base = record.code_sha256(root)
    (root / "backend/app/services/scorer_research/notes.txt").write_bytes(b"hi")
    (root / "backend/app/other.py").write_bytes(b"x = 1\n")
    assert record.code_sha256(root) == base


def test_missing_covered_file_raises_or_is_recorded_as_none(tmp_path):
    root = _make_root(tmp_path)
    full = record.code_sha256(root)
    (root / "backend/config/strategy_params.yaml").unlink()
    with pytest.raises(FileNotFoundError):
        record.code_manifest(root)
    with pytest.raises(FileNotFoundError):
        record.code_sha256(root)
    m = record.code_manifest(root, require_all=False)
    assert m["backend/config/strategy_params.yaml"] is None
    assert record.code_sha256(root, require_all=False) != full


def test_versions_and_provenance_fields():
    v = record.versions()
    assert set(v) == {"python", "numpy", "scipy"} and v["python"].startswith("3.")
    p = record.provenance(["scorer_research.py", "report"], require_all=False, code_hash=CODE_SHA)
    assert p["code_sha256"] == CODE_SHA
    assert p["code_files"] == record.code_manifest(require_all=False)
    assert p["versions"] == v and p["seed"] == 7
    assert p["command_line"] == ["scorer_research.py", "report"]
    assert p["protocol"] == "docs/superpowers/plans/2026-12-01-stocks-horizon-t3-protocol.md"
    assert p["protocol_decision_id"] == "STOCKS-HORIZON-T3-PROTOCOL-2026-12-01"
    assert p["git_commit"] is None or (len(p["git_commit"]) == 40)
    json.dumps(p, allow_nan=False)
    real = record.provenance("x", require_all=False)
    assert real["code_sha256"] == record.code_sha256(require_all=False)


def test_git_commit_is_none_when_git_fails(monkeypatch):
    def boom(*a, **k):
        raise OSError("no git")
    monkeypatch.setattr(record.subprocess, "run", boom)
    assert record.provenance(None, require_all=False, code_hash=CODE_SHA)["git_commit"] is None


def test_sha256_file(tmp_path):
    f = tmp_path / "x.bin"
    f.write_bytes(b"abc")
    assert record.sha256_file(f) == hashlib.sha256(b"abc").hexdigest()


def test_load_signals_manifest_returns_raw_byte_hash(tmp_path):
    sig = tmp_path / "sig"
    build_signals_dir(sig, segments=("TRAIN",), with_holdout=False, horizons=("Swing",), per_month=3)
    m, sha = record.load_signals_manifest(sig)
    assert sha == hashlib.sha256(_read(sig / "signals_manifest.json")).hexdigest()
    assert m["files"]["TRAIN"]["file"] == "signals_train.jsonl.gz"
    with pytest.raises(record.RecordError):
        record.load_signals_manifest(tmp_path / "nowhere")


# --------------------------------------------------------------------------- fixtures

@pytest.fixture(scope="module")
def full(tmp_path_factory):
    """Swing rows (Position has weights but no rows), all four segments; the holdout carries the
    OPPOSITE effect, so it is distinguishable from the other segments."""
    base = tmp_path_factory.mktemp("rec_full")
    sig = base / "sig"
    manifest = build_signals_dir(sig, horizons=("Swing",), holdout_sign=-1.0)
    t0 = time.perf_counter()
    result = record.run_report(sig, base / "report", resamples=RES, command_line="scorer_research report", **KW)
    return {"base": base, "sig": sig, "out": base / "report", "manifest": manifest, "result": result,
            "seconds": time.perf_counter() - t0}


@pytest.fixture(scope="module")
def cheap(tmp_path_factory):
    """Both horizons but only 8 rows per month: every month is non-qualifying, so every cell is
    INCONCLUSIVE and the runs are quick. Exercises the 'no change' paths and the guards."""
    base = tmp_path_factory.mktemp("rec_cheap")
    sig = base / "sig"
    manifest = build_signals_dir(sig, per_month=8, holdout_sign=-1.0)
    result = record.run_report(sig, base / "report", resamples=RES, **KW)
    return {"base": base, "sig": sig, "out": base / "report", "manifest": manifest, "result": result}


@pytest.fixture(scope="module")
def held(full, tmp_path_factory):
    """One approved freeze and the single holdout run on it (module-wide)."""
    base = tmp_path_factory.mktemp("rec_held")
    c = make_chain(base, full)
    t0 = time.perf_counter()
    res = record.run_holdout(c.sig, c.freeze, c.selection, base / "ho", resamples=RES, command_line="holdout", **KW)
    return {"chain": c, "out": base / "ho", "result": res, "seconds": time.perf_counter() - t0}


@dataclasses.dataclass
class Chain:
    sig: Path
    selection: Path
    draft: Path
    freeze: Path


def approve(draft: Path, out: Path, *, by="Kenneth", on=None) -> None:
    d = _json(draft)
    d["approved_by"] = by
    d["approved_on"] = on or dt.date.today().isoformat()
    out.write_bytes((json.dumps(d, sort_keys=True, indent=1, allow_nan=False) + "\n").encode())


def make_chain(tmp_path: Path, src) -> Chain:
    """A private copy of the signals dir and selection.json, a script-written draft and a
    freeze the TEST approved by hand."""
    sig = tmp_path / "sig"
    shutil.copytree(src["sig"], sig)
    selection = tmp_path / "selection.json"
    shutil.copy(src["out"] / "selection.json", selection)
    draft = tmp_path / "freeze_draft.json"
    record.freeze_draft(sig, selection, draft, **KW)
    freeze = tmp_path / "freeze.json"
    approve(draft, freeze)
    return Chain(sig, selection, draft, freeze)


def sub_chain(tmp_path: Path, src, name: str = "s") -> Chain:
    d = tmp_path / name
    d.mkdir()
    return make_chain(d, src)


def check(c: Chain, **kw):
    return record.check_freeze(c.freeze, c.sig, c.selection, **{**KW, **kw})


# --------------------------------------------------------------------------- run_report

def test_run_report_happy_path_writes_the_three_files(full):
    out, r = full["out"], full["result"]
    assert sorted(p.name for p in out.iterdir()) == ["report.md", "result.json", "selection.json"]
    assert full["seconds"] < 60
    for name in ("result.json", "selection.json"):
        raw = _read(out / name)
        assert raw.endswith(b"\n") and b"\r" not in raw
        json.loads(raw, parse_constant=lambda c: pytest.fail(f"non-finite constant {c}"))
        assert json.dumps(json.loads(raw), sort_keys=True, indent=1, allow_nan=False).encode() + b"\n" == raw
    md = _read(out / "report.md")
    assert b"\r" not in md and md.endswith(b"\n")
    on_disk = _json(out / "result.json")
    assert on_disk == json.loads(json.dumps(r))

    m = full["manifest"]
    _, msha = record.load_signals_manifest(full["sig"])
    assert on_disk["schema"] == 1
    assert on_disk["protocol_decision_id"] == "STOCKS-HORIZON-T3-PROTOCOL-2026-12-01"
    assert on_disk["code_sha256"] == CODE_SHA and on_disk["provenance"]["code_sha256"] == CODE_SHA
    assert on_disk["signals_manifest_sha256"] == msha and on_disk["export_manifest_sha256"] == EXPORT_SHA
    assert on_disk["provenance"]["command_line"] == "scorer_research report"
    assert on_disk["segments"] == m["segments"]
    assert on_disk["weights"] == m["weights"]
    assert on_disk["cost_per_leg"] == 0.002
    assert on_disk["resamples"] == RES and on_disk["seed"] == 7
    u = on_disk["universe"]
    assert [e["symbol"] for e in u["excluded"]] == ["BCB", "ANSS"] and u["n_excluded"] == 2
    assert u["missing"] == ["ZZZ"] and u["short_symbols"] == ["NEW"] and u["n_symbols"] == 3
    assert "survivorship" in on_disk["survivorship"].lower()
    for item in NOT_APPLIED:
        assert item in on_disk["not_replayed"]
    assert any("pullback" in x for x in on_disk["not_replayed"])
    assert any("confidence" in x for x in on_disk["not_replayed"])
    assert any("regime" in x for x in on_disk["not_replayed"])
    assert any("fundamentals" in x for x in on_disk["not_replayed"])
    limits = " ".join(on_disk["limits"]).lower()
    for word in ("raw-band", "survivorship", "holdout", "adj_factor", "unchanged"):
        assert word in limits
    assert set(on_disk["stage_a"]) == {"TRAIN", "VALIDATION", "RECENT"}
    for seg in on_disk["stage_a"].values():
        assert set(seg) == {"Swing", "Position"} and set(seg["Swing"]) == {"Bullish", "Bearish"}
    assert on_disk["stage_a"]["TRAIN"]["Swing"]["Bullish"]["user_view"]["class"] == "DISCRIMINATES"
    for h in ("Swing", "Position"):
        assert on_disk["stage_b"][h]["candidates_tried"] == 286 == on_disk["candidates_tried"][h]
        assert len(on_disk["stage_b"][h]["candidates"]) == 286
    assert on_disk["stage_b"]["Swing"]["reason"] == "selected"


def test_run_report_result_does_not_expose_holdout_figures(full):
    on_disk = _json(full["out"] / "result.json")
    assert not any(k.endswith("|HOLDOUT") for k in on_disk["counters"])
    assert "HOLDOUT" not in on_disk["effective_signal_dates"]
    assert "HOLDOUT" not in on_disk["stage_a"]
    assert on_disk["holdout_file_sha256"] == full["manifest"]["holdout_file"]["sha256"]
    text = json.dumps(on_disk)
    assert HOLDOUT_REL not in text


def test_selection_json_shape(full):
    sel = _json(full["out"] / "selection.json")
    _, msha = record.load_signals_manifest(full["sig"])
    assert sel["schema"] == 1 and sel["decision_id"] == "STOCKS-HORIZON-T3-PROTOCOL-2026-12-01"
    assert sel["code_sha256"] == CODE_SHA and sel["export_manifest_sha256"] == EXPORT_SHA
    assert sel["signals_manifest_sha256"] == msha
    assert set(sel["horizons"]) == {"Swing", "Position"}
    s = sel["horizons"]["Swing"]
    assert set(s) == {"weights", "J", "reason", "candidates_tried"}
    assert s["reason"] == "selected" and s["candidates_tried"] == 286
    assert s["weights"]["trend"] >= 0.5 and abs(sum(s["weights"].values()) - 1.0) < 1e-9
    live_j = full["result"]["stage_b"]["Swing"]["live"]["J"]
    assert s["J"] > live_j
    result_sel = full["result"]["stage_b"]["Swing"]["selected"]
    assert s["weights"] == result_sel["weights"]


def test_report_md_has_tables_and_the_required_sections(full):
    md = _read(full["out"] / "report.md").decode()
    for needle in ("DISCRIMINATES", "Stage B", "286", "BCB", "ANSS", "survivorship", "Limits", "Provenance",
                   CODE_SHA, "Swing", "Position", "Bullish", "Bearish", "Q1", "Q5", "PASS", "REJECT",
                   "regime gate", "live weights"):
        assert needle.lower() in md.lower(), needle
    assert not re.search(r"nan", md.lower())
    assert md.count("|") > 200


def test_run_report_refuses_existing_out_dir(cheap, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(record.RecordError, match="exists"):
        record.run_report(cheap["sig"], out, resamples=RES, **KW)


def test_run_report_refuses_code_hash_mismatch_naming_both_hashes(cheap, tmp_path):
    with pytest.raises(record.RecordError) as e:
        record.run_report(cheap["sig"], tmp_path / "out", resamples=RES, code_hash=OTHER, require_all=False)
    msg = str(e.value)
    assert CODE_SHA[:12] in msg and OTHER[:12] in msg and "rebuild" in msg.lower()
    assert not (tmp_path / "out").exists()


def test_run_report_refuses_a_manifest_without_a_code_hash(tmp_path):
    sig = tmp_path / "sig"
    build_signals_dir(sig, horizons=("Swing",), per_month=3, code_sha256=None, with_holdout=False)
    with pytest.raises(record.RecordError, match="rebuild"):
        record.run_report(sig, tmp_path / "out", resamples=RES, **KW)


@pytest.mark.parametrize("seg", ["TRAIN", "VALIDATION", "RECENT"])
def test_run_report_refuses_a_tampered_segment_file(cheap, tmp_path, seg):
    sig = tmp_path / "sig"
    shutil.copytree(cheap["sig"], sig)
    f = sig / cheap["manifest"]["files"][seg]["file"]
    f.write_bytes(_read(f) + b"x")
    with pytest.raises(record.RecordError, match="sha256"):
        record.run_report(sig, tmp_path / "out", resamples=RES, **KW)
    assert not (tmp_path / "out").exists()


def test_run_report_refuses_a_missing_segment_and_unsafe_file_names(cheap, tmp_path):
    sig = tmp_path / "sig"
    shutil.copytree(cheap["sig"], sig)
    rewrite_manifest(sig, lambda m: m["files"].pop("RECENT"))
    with pytest.raises(record.RecordError, match="RECENT"):
        record.run_report(sig, tmp_path / "o1", resamples=RES, **KW)
    # a manifest that points a normal segment at the holdout file is refused, not followed
    rewrite_manifest(sig, lambda m: m["files"].__setitem__("RECENT", dict(m["holdout_file"])))
    with pytest.raises(record.RecordError, match="file name"):
        record.run_report(sig, tmp_path / "o2", resamples=RES, **KW)
    rewrite_manifest(sig, lambda m: m["files"]["RECENT"].update(file="../x.gz"))
    with pytest.raises(record.RecordError, match="file name"):
        record.run_report(sig, tmp_path / "o3", resamples=RES, **KW)


# --------------------------------------------------------------------------- sealing

def _install_seal(monkeypatch):
    """Make every way of touching a path that contains 'holdout' raise."""
    def bad(p) -> bool:
        try:
            s = os.fspath(p)
        except TypeError:
            return False
        if isinstance(s, bytes):
            s = s.decode(errors="replace")
        return "holdout" in s.lower()

    def deny(name, p):
        raise AssertionError(f"sealed path touched via {name}: {p}")

    def wrap_func(owner, name):
        orig = getattr(owner, name)

        def f(path=".", *a, **k):
            if bad(path):
                deny(name, path)
            return orig(path, *a, **k)
        monkeypatch.setattr(owner, name, f)
        return f

    def wrap_method(name):
        orig = getattr(pathlib.Path, name)

        def m(self, *a, **k):
            if bad(self):
                deny(f"Path.{name}", self)
            return orig(self, *a, **k)
        monkeypatch.setattr(pathlib.Path, name, m)

    opener = wrap_func(builtins, "open")
    monkeypatch.setattr(io, "open", opener)
    wrap_func(gzip, "open")
    for n in ("listdir", "scandir", "stat", "lstat"):
        wrap_func(os, n)
    for n in ("exists", "isfile", "isdir", "getsize"):
        wrap_func(os.path, n)
    for n in ("read_bytes", "read_text", "open", "exists", "stat", "lstat", "is_file", "is_dir", "iterdir",
              "glob", "rglob"):
        wrap_method(n)


def test_sealed_file_is_never_opened_by_report_or_freeze_draft(cheap, tmp_path, monkeypatch):
    hold = cheap["sig"] / HOLDOUT_REL
    assert hold.is_file() and "holdout" not in str(tmp_path).lower() and "holdout" not in str(cheap["sig"]).lower()
    sig, out, draft = cheap["sig"], tmp_path / "out", tmp_path / "draft.json"
    _install_seal(monkeypatch)

    # positive control: the guard really fires, whichever way the path is touched
    with pytest.raises(AssertionError):
        hold.exists()
    with pytest.raises(AssertionError):
        hold.read_bytes()
    with pytest.raises(AssertionError):
        open(hold, "rb")
    with pytest.raises(AssertionError):
        gzip.open(hold)
    with pytest.raises(AssertionError):
        os.listdir(hold.parent)
    with pytest.raises(AssertionError):
        list(os.scandir(hold.parent))
    with pytest.raises(AssertionError):
        hold.stat()

    read = []
    orig = pathlib.Path.read_bytes

    def spy(self):
        read.append(self.name)
        return orig(self)
    monkeypatch.setattr(pathlib.Path, "read_bytes", spy)

    record.run_report(sig, out, resamples=RES, **KW)
    # exactly the manifest and the three open segment files were read (a verified copy is parsed)
    assert {n for n in read if n.endswith(".gz") or n.endswith(".json")} - {"strategy_watches.json"} == {
        "signals_manifest.json", "signals_recent.jsonl.gz", "signals_train.jsonl.gz", "signals_validation.jsonl.gz"}
    assert (out / "selection.json").is_file()
    assert "no change" in (out / "report.md").read_text(encoding="utf-8").lower()
    sel = out / "selection.json"
    result = record.freeze_draft(sig, sel, draft, **KW)
    assert draft.is_file() and result["holdout_file_sha256"] == cheap["manifest"]["holdout_file"]["sha256"]
    assert not any("holdout" in n.lower() for n in read)


# --------------------------------------------------------------------------- freeze_draft

def test_freeze_draft_writes_an_unapproved_draft_with_all_pins(full, tmp_path):
    c = make_chain(tmp_path, full)
    d = _json(c.draft)
    _, msha = record.load_signals_manifest(c.sig)
    assert d["schema"] == 1 and d["decision_id"] == "STOCKS-HORIZON-T3-FREEZE"
    assert d["approved_by"] is None and d["approved_on"] is None
    sel = _json(c.selection)
    assert d["selected_weights"] == {h: sel["horizons"][h]["weights"] for h in ("Swing", "Position")}
    assert d["code_sha256"] == CODE_SHA and d["export_manifest_sha256"] == EXPORT_SHA
    assert d["signals_manifest_sha256"] == msha
    assert d["selection_sha256"] == sha256_bytes(_read(c.selection))
    assert d["holdout_file_sha256"] == full["manifest"]["holdout_file"]["sha256"]
    files = record.code_manifest(require_all=False)
    assert d["scoring_rules_yaml_sha256"] == files["backend/config/scoring_rules.yaml"]
    assert d["stock_scorer_py_sha256"] == files["backend/app/scoring/stock_scorer.py"]
    assert d["signal_confidence_py_sha256"] == files["backend/app/scoring/signal_confidence.py"]
    raw = _read(c.draft)
    assert raw.endswith(b"\n") and b"\r" not in raw


def test_script_never_writes_an_approved_file(full):
    for p in (full["out"] / "result.json", full["out"] / "selection.json"):
        obj = _json(p)
        assert not obj.get("approved_by") and not obj.get("approved_on")
    # also: the draft written for the matrix is unapproved (see test above); the source writes only None
    src = (REPO / "backend/app/services/scorer_research/record.py").read_text(encoding="utf-8")
    assert '"approved_by": None' in src and '"approved_on": None' in src


def test_freeze_draft_refuses_existing_output(full, tmp_path):
    c = make_chain(tmp_path, full)
    with pytest.raises(record.RecordError, match="exists"):
        record.freeze_draft(c.sig, c.selection, c.draft, **KW)


def test_freeze_draft_refuses_when_signals_have_no_holdout_file(full, tmp_path):
    c = make_chain(tmp_path, full)
    new = rewrite_manifest(c.sig, lambda m: m.pop("holdout_file"))
    rewrite_json(c.selection, lambda o: o.__setitem__("signals_manifest_sha256", new))
    with pytest.raises(record.RecordError, match="holdout"):
        record.freeze_draft(c.sig, c.selection, tmp_path / "d2.json", **KW)
    assert not (tmp_path / "d2.json").exists()


def test_freeze_draft_refuses_mismatched_code_hashes(full, tmp_path):
    c = make_chain(tmp_path, full)
    # current tree differs from both artefacts
    with pytest.raises(record.RecordError, match="code"):
        record.freeze_draft(c.sig, c.selection, tmp_path / "d1.json", code_hash=OTHER, require_all=False)
    # selection.json carries another code hash
    rewrite_json(c.selection, lambda o: o.__setitem__("code_sha256", OTHER))
    with pytest.raises(record.RecordError, match="selection.json"):
        record.freeze_draft(c.sig, c.selection, tmp_path / "d2.json", **KW)
    # signals manifest carries another code hash (selection re-pointed at the new manifest)
    c2 = sub_chain(tmp_path, full, "second")
    new = rewrite_manifest(c2.sig, lambda m: m["provenance"].__setitem__("code_sha256", OTHER))
    rewrite_json(c2.selection, lambda o: o.__setitem__("signals_manifest_sha256", new))
    with pytest.raises(record.RecordError, match="signals manifest"):
        record.freeze_draft(c2.sig, c2.selection, tmp_path / "d3.json", **KW)
    assert not any((tmp_path / n).exists() for n in ("d1.json", "d2.json", "d3.json"))


def test_freeze_draft_refuses_mismatched_export_or_signals_manifest_hash(full, tmp_path):
    c = make_chain(tmp_path, full)
    rewrite_json(c.selection, lambda o: o.__setitem__("export_manifest_sha256", OTHER))
    with pytest.raises(record.RecordError, match="export"):
        record.freeze_draft(c.sig, c.selection, tmp_path / "d1.json", **KW)
    c2 = sub_chain(tmp_path, full, "second")
    rewrite_json(c2.selection, lambda o: o.__setitem__("signals_manifest_sha256", OTHER))
    with pytest.raises(record.RecordError, match="signals manifest"):
        record.freeze_draft(c2.sig, c2.selection, tmp_path / "d2.json", **KW)


# --------------------------------------------------------------------------- check_freeze

def test_check_freeze_accepts_a_fully_matching_approved_freeze(full, tmp_path):
    c = make_chain(tmp_path, full)
    fc = check(c)
    assert isinstance(fc, record.FreezeCheck)
    assert fc.approved_by == "Kenneth" and fc.approved_on == dt.date.today().isoformat()
    assert fc.holdout_path == (c.sig / HOLDOUT_REL).resolve()
    assert fc.code_sha256 == CODE_SHA and fc.holdout_file_sha256 == full["manifest"]["holdout_file"]["sha256"]
    assert fc.selected_weights == _json(c.freeze)["selected_weights"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        fc.approved_by = "x"


def test_freezecheck_cannot_be_constructed_by_hand():
    fields = {f.name: None for f in dataclasses.fields(record.FreezeCheck) if f.init}
    with pytest.raises(record.FreezeRefused):
        record.FreezeCheck(**fields)


def test_check_freeze_refuses_without_a_freeze_file(full, tmp_path):
    c = make_chain(tmp_path, full)
    c.freeze.unlink()
    with pytest.raises(record.FreezeRefused, match="no freeze file"):
        check(c)


def test_check_freeze_refuses_the_unapproved_draft(full, tmp_path):
    c = make_chain(tmp_path, full)
    with pytest.raises(record.FreezeRefused, match="approved_by"):
        record.check_freeze(c.draft, c.sig, c.selection, **KW)


def _mutated_freeze(c: Chain, mutate):
    rewrite_json(c.freeze, mutate)


@pytest.mark.parametrize("approver", [None, "", "   ", 5, ["Kenneth"]])
def test_check_freeze_refuses_a_missing_or_empty_approver(full, tmp_path, approver):
    c = make_chain(tmp_path, full)
    _mutated_freeze(c, lambda o: o.__setitem__("approved_by", approver))
    with pytest.raises(record.FreezeRefused, match="approved_by"):
        check(c)


@pytest.mark.parametrize("day", [None, "", "2026-13-45", "01/12/2026", "20261201", "2026-W49-1", "yesterday", 20261201])
def test_check_freeze_refuses_a_bad_approval_date(full, tmp_path, day):
    c = make_chain(tmp_path, full)
    _mutated_freeze(c, lambda o: o.__setitem__("approved_on", day))
    with pytest.raises(record.FreezeRefused, match="approved_on"):
        check(c)


def test_check_freeze_refuses_a_future_approval_date(full, tmp_path):
    c = make_chain(tmp_path, full)
    _mutated_freeze(c, lambda o: o.__setitem__("approved_on", (dt.date.today() + dt.timedelta(days=1)).isoformat()))
    with pytest.raises(record.FreezeRefused, match="future"):
        check(c)


def test_check_freeze_refuses_wrong_decision_id_or_schema(full, tmp_path):
    c = make_chain(tmp_path, full)
    _mutated_freeze(c, lambda o: o.__setitem__("decision_id", "STOCKS-HORIZON-T3-PROTOCOL-2026-12-01"))
    with pytest.raises(record.FreezeRefused, match="decision_id"):
        check(c)
    c2 = sub_chain(tmp_path, full, "s")
    _mutated_freeze(c2, lambda o: o.__setitem__("schema", 2))
    with pytest.raises(record.FreezeRefused, match="schema"):
        check(c2)


def test_check_freeze_refuses_garbage_freeze_files(full, tmp_path):
    c = make_chain(tmp_path, full)
    c.freeze.write_bytes(b"not json")
    with pytest.raises(record.FreezeRefused):
        check(c)
    c.freeze.write_bytes(b"[1, 2]")
    with pytest.raises(record.FreezeRefused):
        check(c)


PIN_KEYS = ("code_sha256", "export_manifest_sha256", "signals_manifest_sha256", "selection_sha256",
            "holdout_file_sha256", "scoring_rules_yaml_sha256", "stock_scorer_py_sha256",
            "signal_confidence_py_sha256")


def test_pin_keys_are_what_the_draft_carries(full, tmp_path):
    c = make_chain(tmp_path, full)
    assert set(PIN_KEYS) <= set(_json(c.draft))
    assert tuple(record.PIN_KEYS) == PIN_KEYS


@pytest.mark.parametrize("pin", PIN_KEYS)
@pytest.mark.parametrize("bad", ["0" * 64, None, ""])
def test_check_freeze_refuses_each_wrong_pin(full, tmp_path, pin, bad):
    c = make_chain(tmp_path, full)
    _mutated_freeze(c, lambda o: o.__setitem__(pin, bad))
    with pytest.raises(record.FreezeRefused, match=pin):
        check(c)


@pytest.mark.parametrize("pin", PIN_KEYS)
def test_check_freeze_refuses_a_missing_pin(full, tmp_path, pin):
    c = make_chain(tmp_path, full)
    _mutated_freeze(c, lambda o: o.pop(pin))
    with pytest.raises(record.FreezeRefused, match=pin):
        check(c)


def test_check_freeze_refuses_when_the_current_code_differs(full, tmp_path):
    c = make_chain(tmp_path, full)
    with pytest.raises(record.FreezeRefused, match="code"):
        check(c, code_hash=OTHER)


def test_check_freeze_refuses_when_selected_weights_differ_even_with_all_pins_ok(full, tmp_path):
    c = make_chain(tmp_path, full)
    _mutated_freeze(c, lambda o: o["selected_weights"]["Swing"].__setitem__("trend", 0.1))
    with pytest.raises(record.FreezeRefused, match="selected_weights"):
        check(c)
    c2 = sub_chain(tmp_path, full, "s")
    _mutated_freeze(c2, lambda o: o["selected_weights"].__setitem__("Position", dict(o["selected_weights"]["Swing"])))
    with pytest.raises(record.FreezeRefused, match="selected_weights"):
        check(c2)


def test_check_freeze_refuses_a_tampered_selection_json(full, tmp_path):
    c = make_chain(tmp_path, full)
    rewrite_json(c.selection, lambda o: o["horizons"]["Swing"].__setitem__("reason", "edited"))
    with pytest.raises(record.FreezeRefused, match="selection_sha256"):
        check(c)
    # re-pinning the new selection hash is not enough: its weights no longer equal the approved ones
    c2 = sub_chain(tmp_path, full, "s")
    new = rewrite_json(c2.selection, lambda o: o["horizons"]["Swing"]["weights"].__setitem__("trend", 0.2))
    _mutated_freeze(c2, lambda o: o.__setitem__("selection_sha256", new))
    with pytest.raises(record.FreezeRefused, match="selected_weights"):
        check(c2)


def test_check_freeze_refuses_a_selection_for_other_signals_or_code(full, tmp_path):
    c = make_chain(tmp_path, full)
    new = rewrite_json(c.selection, lambda o: o.__setitem__("code_sha256", OTHER))
    _mutated_freeze(c, lambda o: o.__setitem__("selection_sha256", new))
    with pytest.raises(record.FreezeRefused, match="selection.json"):
        check(c)
    c2 = sub_chain(tmp_path, full, "s")
    new = rewrite_json(c2.selection, lambda o: o.__setitem__("signals_manifest_sha256", OTHER))
    _mutated_freeze(c2, lambda o: o.__setitem__("selection_sha256", new))
    with pytest.raises(record.FreezeRefused, match="signals manifest"):
        check(c2)


def test_check_freeze_refuses_a_tampered_signals_manifest(full, tmp_path):
    c = make_chain(tmp_path, full)
    rewrite_manifest(c.sig, lambda m: m.__setitem__("data_end", "2030-01-01"))
    with pytest.raises(record.FreezeRefused, match="signals_manifest_sha256"):
        check(c)


def test_check_freeze_refuses_tampered_holdout_file_bytes(full, tmp_path):
    c = make_chain(tmp_path, full)
    f = c.sig / HOLDOUT_REL
    f.write_bytes(_read(f) + b"x")
    with pytest.raises(record.FreezeRefused, match="holdout"):
        check(c)


def test_check_freeze_refuses_a_missing_holdout_file(full, tmp_path):
    c = make_chain(tmp_path, full)
    (c.sig / HOLDOUT_REL).unlink()
    with pytest.raises(record.FreezeRefused, match="holdout"):
        check(c)


@pytest.mark.parametrize("rel", [
    "../outside.jsonl.gz", "holdout/../../outside.jsonl.gz", "/etc/outside.gz",
    # a drive path is only absolute on Windows; on POSIX it is an ordinary relative file name
    pytest.param("C:\\outside\\x.gz", marks=pytest.mark.skipif(os.name != "nt", reason="Windows path"))])
def test_check_freeze_refuses_a_holdout_path_that_escapes_the_signals_dir(full, tmp_path, rel):
    c = make_chain(tmp_path, full)
    rewrite_manifest(c.sig, lambda m: m["holdout_file"].__setitem__("file", rel))
    with pytest.raises(record.FreezeRefused, match="outside"):
        check(c)


def test_check_freeze_refuses_a_manifest_without_holdout_file(full, tmp_path):
    c = make_chain(tmp_path, full)
    rewrite_manifest(c.sig, lambda m: m.pop("holdout_file"))
    with pytest.raises(record.FreezeRefused, match="holdout"):
        check(c)


# --------------------------------------------------------------------------- run_holdout

def test_run_holdout_happy_path_is_evaluated_from_the_holdout_file_only(full, held):
    c, out, res = held["chain"], held["out"], held["result"]
    assert sorted(p.name for p in out.iterdir()) == ["holdout_report.md", "holdout_result.json"]
    on_disk = _json(out / "holdout_result.json")
    assert on_disk == json.loads(json.dumps(res))
    raw = _read(out / "holdout_result.json")
    assert raw.endswith(b"\n") and b"\r" not in raw
    json.loads(raw, parse_constant=lambda k: pytest.fail(k))
    assert on_disk["freeze_sha256"] == sha256_bytes(_read(c.freeze))
    assert on_disk["approved_by"] == "Kenneth" and on_disk["code_sha256"] == CODE_SHA
    assert on_disk["holdout_file_sha256"] == full["manifest"]["holdout_file"]["sha256"]
    assert on_disk["provenance"]["code_sha256"] == CODE_SHA and on_disk["provenance"]["command_line"] == "holdout"
    assert on_disk["n_signals"] == full["manifest"]["holdout_file"]["rows"]
    h = on_disk["holdout"]
    assert set(h["cells"]) == {"live", "selected", "equal", "trend_only"}
    # the holdout file carries the opposite effect: live Swing/Bullish is INVERTED there, while
    # the same cell DISCRIMINATES on TRAIN. That is only possible if the holdout file was evaluated.
    assert h["cells"]["live"]["Swing"]["Bullish"]["user_view"]["class"] == "INVERTED"
    assert full["result"]["stage_a"]["TRAIN"]["Swing"]["Bullish"]["user_view"]["class"] == "DISCRIMINATES"
    assert h["bootstrap"] == {"resamples": RES, "seed": 7}
    assert h["family2"]["m"] == 2
    sel = _json(c.selection)["horizons"]["Swing"]["weights"]
    assert on_disk["selection"]["Swing"]["weights"] == sel
    # the selected vector was evaluated as selected (stage_b shape conversion); Position had none
    assert h["variants"]["Swing"]["selected"] == [sel[k] for k in sg.RULES]
    assert "selected" not in h["variants"]["Position"] and h["paired"]["Position"] is None
    assert h["paired"]["Swing"] is not None
    md = _read(out / "holdout_report.md").decode()
    for needle in ("INVERTED", "Family 1", "Family 2", "equal", "trend_only", "ticket 09", "selected", "Swing",
                   "single look", "baseline", "no change"):
        assert needle.lower() in md.lower(), needle
    assert held["seconds"] < 45


def test_run_holdout_is_single_shot(held):
    c = held["chain"]
    with pytest.raises(record.RecordError, match="already unsealed"):
        record.run_holdout(c.sig, c.freeze, c.selection, held["out"], resamples=RES, **KW)
    assert sorted(p.name for p in held["out"].iterdir()) == ["holdout_report.md", "holdout_result.json"]


def test_run_holdout_failure_still_consumes_the_output_directory(cheap, tmp_path, monkeypatch):
    c = make_chain(tmp_path, cheap)
    out = tmp_path / "ho"

    def boom(*a, **k):
        raise RuntimeError("bug found after the unseal")
    monkeypatch.setattr(record.stages, "evaluate_holdout", boom)
    with pytest.raises(RuntimeError, match="bug found"):
        record.run_holdout(c.sig, c.freeze, c.selection, out, resamples=RES, **KW)
    assert out.is_dir()
    monkeypatch.undo()
    with pytest.raises(record.RecordError, match="already unsealed"):
        record.run_holdout(c.sig, c.freeze, c.selection, out, resamples=RES, **KW)


def test_run_holdout_creates_the_output_directory_before_reading_the_holdout(cheap, tmp_path, monkeypatch):
    c = make_chain(tmp_path, cheap)
    out = tmp_path / "ho"
    seen = {}

    def spy(check_):
        seen["dir_exists"] = out.is_dir()
        raise RuntimeError("stop here")
    monkeypatch.setattr(record, "read_holdout", spy)
    with pytest.raises(RuntimeError, match="stop here"):
        record.run_holdout(c.sig, c.freeze, c.selection, out, resamples=RES, **KW)
    assert seen == {"dir_exists": True}


def test_run_holdout_refuses_before_any_holdout_read_when_the_freeze_is_bad(cheap, tmp_path, monkeypatch):
    c = make_chain(tmp_path, cheap)
    _mutated_freeze(c, lambda o: o.__setitem__("approved_by", None))
    calls = []
    monkeypatch.setattr(record, "read_holdout", lambda *_: calls.append(1))
    out = tmp_path / "ho"
    with pytest.raises(record.FreezeRefused):
        record.run_holdout(c.sig, c.freeze, c.selection, out, resamples=RES, **KW)
    assert calls == [] and not out.exists()


def test_run_holdout_without_a_selection_evaluates_live_and_baselines(cheap, tmp_path):
    c = make_chain(tmp_path, cheap)
    assert set(_json(c.freeze)["selected_weights"].values()) == {None}
    res = record.run_holdout(c.sig, c.freeze, c.selection, tmp_path / "ho", resamples=RES, **KW)
    assert set(res["holdout"]["cells"]) == {"live", "equal", "trend_only"}
    assert res["holdout"]["worth_taking_to_ticket_09"] == {"Swing": False, "Position": False}
    assert all(cell["user_view"]["class"] == "INCONCLUSIVE"
               for hz in res["holdout"]["cells"]["live"].values() for cell in hz.values())
    md = _read(tmp_path / "ho" / "holdout_report.md").decode()
    assert "no change" in md.lower() and "INCONCLUSIVE" in md


# ---------------------------------------------------------------- one-time unseal marker (#751)

def _short12(h: str) -> str:
    return h[:12]


def _marker(c: Chain) -> Path:
    return c.sig / "holdout" / record.UNSEAL_MARKER


def _no_holdout_access(monkeypatch, calls: list) -> None:
    def spy(name):
        def f(*a, **k):
            calls.append(name)
            raise AssertionError(f"{name} must not be reached")
        return f
    monkeypatch.setattr(record, "read_holdout", spy("read_holdout"))
    monkeypatch.setattr(sg, "read_signal_file", spy("read_signal_file"))


def test_run_holdout_writes_the_unseal_marker_before_the_holdout_is_read(cheap, tmp_path, monkeypatch):
    c = make_chain(tmp_path, cheap)
    out = tmp_path / "ho"
    seen = {}

    def spy(check_):
        seen["marker"] = _marker(c).is_file()
        raise RuntimeError("stop here")
    monkeypatch.setattr(record, "read_holdout", spy)
    with pytest.raises(RuntimeError, match="stop here"):
        record.run_holdout(c.sig, c.freeze, c.selection, out, resamples=RES, command_line="holdout --x", **KW)
    assert seen == {"marker": True}


def test_unseal_marker_content(held):
    c = held["chain"]
    m = _json(_marker(c))
    assert set(m) == {"unsealed_at", "freeze_sha256", "code_sha256", "out_dir", "command_line"}
    assert m["freeze_sha256"] == sha256_bytes(_read(c.freeze))
    assert m["code_sha256"] == CODE_SHA
    assert m["out_dir"] == str(held["out"])
    assert m["command_line"] == "holdout"
    stamp = dt.datetime.fromisoformat(m["unsealed_at"])
    assert stamp.tzinfo is not None and stamp.utcoffset() == dt.timedelta(0)
    assert abs((dt.datetime.now(dt.timezone.utc) - stamp).total_seconds()) < 3600


def test_second_holdout_run_into_a_different_out_dir_is_refused_without_reading(held, tmp_path, monkeypatch):
    c = held["chain"]
    calls: list = []
    _no_holdout_access(monkeypatch, calls)
    other = tmp_path / "ho_again"
    with pytest.raises(record.FreezeRefused) as exc:
        record.run_holdout(c.sig, c.freeze, c.selection, other, resamples=RES, **KW)
    msg = str(exc.value)
    assert "already unsealed" in msg and _json(_marker(c))["unsealed_at"] in msg
    assert _short12(sha256_bytes(_read(c.freeze))) in msg and "not repeated" in msg and str(held["out"]) in msg
    assert calls == [] and not other.exists()


def test_check_freeze_refuses_when_the_marker_exists_before_any_hash_work(held, monkeypatch):
    c = held["chain"]

    def boom(*a, **k):
        raise AssertionError("no read or hash work may happen")
    for name in ("sha256_file", "load_signals_manifest", "_read_json_file", "_current_code"):
        monkeypatch.setattr(record, name, boom)
    with pytest.raises(record.FreezeRefused, match="already unsealed"):
        record.check_freeze(c.freeze, c.sig, c.selection, **KW)


def test_a_failed_first_holdout_run_still_leaves_the_marker_so_a_rerun_is_refused(cheap, tmp_path, monkeypatch):
    c = make_chain(tmp_path, cheap)

    def boom(*a, **k):
        raise RuntimeError("bug found after the unseal")
    monkeypatch.setattr(record.stages, "evaluate_holdout", boom)
    with pytest.raises(RuntimeError, match="bug found"):
        record.run_holdout(c.sig, c.freeze, c.selection, tmp_path / "ho1", resamples=RES, **KW)
    monkeypatch.undo()
    assert _marker(c).is_file()
    calls: list = []
    _no_holdout_access(monkeypatch, calls)
    with pytest.raises(record.FreezeRefused, match="already unsealed"):
        record.run_holdout(c.sig, c.freeze, c.selection, tmp_path / "ho2", resamples=RES, **KW)
    assert calls == [] and not (tmp_path / "ho2").exists()


def test_an_existing_out_dir_is_refused_before_the_marker_is_written(cheap, tmp_path):
    c = make_chain(tmp_path, cheap)
    out = tmp_path / "ho"
    out.mkdir()
    with pytest.raises(record.RecordError, match="exists"):
        record.run_holdout(c.sig, c.freeze, c.selection, out, resamples=RES, **KW)
    assert not _marker(c).exists()


def test_a_refused_freeze_does_not_write_the_marker(cheap, tmp_path):
    c = make_chain(tmp_path, cheap)
    _mutated_freeze(c, lambda o: o.__setitem__("approved_by", None))
    with pytest.raises(record.FreezeRefused):
        record.run_holdout(c.sig, c.freeze, c.selection, tmp_path / "ho", resamples=RES, **KW)
    assert not _marker(c).exists()


def test_check_freeze_alone_never_writes_the_marker(full, tmp_path):
    c = make_chain(tmp_path, full)
    check(c)
    assert not _marker(c).exists()


def test_read_holdout_reverifies_the_file_hash(full, tmp_path):
    c = make_chain(tmp_path, full)
    fc = check(c)
    cols = record.read_holdout(fc)
    assert len(cols["month"]) == full["manifest"]["holdout_file"]["rows"]
    assert set(cols["segment"]) == {"HOLDOUT"}
    f = c.sig / HOLDOUT_REL
    f.write_bytes(_read(f) + b"x")
    with pytest.raises(record.RecordError, match="sha256"):
        record.read_holdout(fc)
    with pytest.raises(record.FreezeRefused):
        record.read_holdout("not a check")


def test_only_read_holdout_resolves_the_holdout_path_and_one_function_parses_signal_files():
    import inspect
    src = (REPO / "backend/app/services/scorer_research/record.py").read_text(encoding="utf-8")
    assert src.count("read_signal_file(") == 1 and src.count("def _load_verified(") == 1
    for fn in (record.run_report, record.freeze_draft, record.load_signals_manifest, record.stage_files):
        body = inspect.getsource(fn)
        assert "read_holdout" not in body and "holdout_path" not in body, fn.__name__


# --------------------------------------------------------------------------- renderers

def _scrub(obj, replacement):
    if isinstance(obj, dict):
        return {k: _scrub(v, replacement) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scrub(v, replacement) for v in obj]
    if isinstance(obj, float):
        return replacement
    return obj


@pytest.mark.parametrize("repl", [None, float("nan")])
def test_render_report_does_not_raise_on_missing_figures(full, repl):
    text = record.render_report(_scrub(full["result"], repl))
    assert isinstance(text, str) and "Stage B" in text


def test_render_report_survives_an_empty_result():
    assert isinstance(record.render_report({}), str)
    assert isinstance(record.render_holdout_report({}), str)


@pytest.mark.parametrize("repl", [None, float("nan")])
def test_render_holdout_report_does_not_raise_on_missing_figures(held, repl):
    text = record.render_holdout_report(_scrub(held["result"], repl))
    assert isinstance(text, str) and "Family 1" in text


def test_negative_results_get_the_same_prominence(held):
    md = record.render_holdout_report(held["result"])
    lines = [ln for ln in md.splitlines() if ln.startswith("|") and "Swing" in ln and "Bullish" in ln]
    assert any("INVERTED" in ln for ln in lines)
    assert md.index("INVERTED") < md.index("Provenance")


def test_whole_module_stays_quick(full):
    assert full["seconds"] < 60
