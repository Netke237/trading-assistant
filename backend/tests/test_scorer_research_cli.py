"""CLI and end-to-end wiring of the T3 scorer research script (ticket 08, part 4).

Two kinds of test:

* argument handling and exit codes of ``backend/scripts/scorer_research.py`` (no data);
* ONE end-to-end run on a tiny SYNTHETIC export written in the real ``export_tuning_bars``
  layout (the export's own ``_write_json``, a manifest with every key ``export_bars`` writes):
  ``code-hash``, ``build-signals`` (1 worker and 2 workers, byte-identical), ``report``,
  ``freeze-draft``, ``holdout`` (refused with a draft, refused after tampering, accepted once
  with a hand-approved copy, never twice).

The statistics on the synthetic random walks are meaningless (mostly INCONCLUSIVE); these
tests check wiring, refusals and determinism, not numbers. Synthetic bars only: no real data,
no database.

Size note (what is cut): two symbols (SYNA, SYNB) plus a SPY benchmark proxy over
2015-01-02..2021-06-30 (business days, about 1,670 bars), so HOLDOUT (2016), TRAIN
(2017-03..2020-12) and VALIDATION (2021-03..2021-06) are populated and RECENT is empty (the
protocol's RECENT starts in 2025-03). ``--resamples 170`` instead of 2000.
"""
from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import hashlib
import importlib.util
import io
import json
import re
import shutil
from pathlib import Path

import numpy as np
import pytest

from app.services.horizon_tuning.cache import ohlcv_hash
from app.services.scorer_research import record, signals

BACKEND = Path(__file__).resolve().parents[1]
CLI_PATH = BACKEND / "scripts" / "scorer_research.py"
EXPORTER_PATH = BACKEND / "scripts" / "export_tuning_bars.py"
SMALL = "170"   # bootstrap resamples for the tests (the protocol value is 2000)
HEX64 = re.compile(r"[0-9a-f]{64}")


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(*argv) -> tuple[int, str, str]:
    """``main(argv)`` of the CLI: (exit code, stdout, stderr). argparse's SystemExit is mapped to its code."""
    cli = _load(CLI_PATH, "scorer_research_cli_under_test")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main([str(a) for a in argv])
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def assert_refused(result, needle: str | None = None):
    code, out, err = result
    assert code == 2, (code, out, err)
    assert err.count("refused:") == 1, err
    assert "Traceback" not in err and "Traceback" not in out
    if needle is not None:
        assert needle in err, err


# --------------------------------------------------------------- synthetic export builder

def _business_days(start: dt.date, end: dt.date) -> list[dt.date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def _random_walk(seed: int, days: list[dt.date], start_price: float = 100.0) -> list[dict]:
    rng = np.random.default_rng(seed)
    n = len(days)
    close = start_price * np.exp(np.cumsum(rng.normal(0.0004, 0.015, n)))
    prev = np.concatenate([[start_price], close[:-1]])
    open_ = prev * (1 + rng.normal(0, 0.003, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.004, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.004, n)))
    volume = rng.integers(500_000, 2_000_000, n)
    return [{"time": d.isoformat(), "open": round(float(o), 6), "high": round(float(h), 6),
             "low": round(float(lo), 6), "close": round(float(c), 6), "volume": int(v)}
            for d, o, h, lo, c, v in zip(days, open_, high, low, close, volume)]


def write_export(dest: Path) -> dict:
    """The real export layout (see ``export_tuning_bars.export_bars``) for SYNA, SYNB and a SPY proxy."""
    exporter = _load(EXPORTER_PATH, "export_tuning_bars_for_cli_test")
    days = _business_days(dt.date(2015, 1, 2), dt.date(2021, 6, 30))
    series = {"SPY": _random_walk(1, days, 200.0), "SYNA": _random_walk(2, days), "SYNB": _random_walk(3, days, 50.0)}
    dest.mkdir(parents=True, exist_ok=False)
    cells = exporter.select_cells(None, None)
    manifest = {
        "schema": 1,
        "bounds": {"start": "2015-01-02", "end": "2021-06-30", "end_inclusive": True},
        "cells": [dataclasses.asdict(c) for c in cells],
        "universes": {"selected": ["SYNA", "SYNB"], "trade": ["SYNA", "SYNB"], "fire": ["SYNA", "SYNB"]},
        "probes": list(exporter.PROBES),
        "benchmarks": {"Swing": {"name": "SPX", "proxy": "SPY"}, "Position": {"name": "SPX", "proxy": "SPY"}},
        "requested": sorted(set(series) | set(exporter.PROBES)),
        "available": sorted(series),
        "missing": sorted(set(exporter.PROBES)),
        "files": {},
        "provenance": {},
    }
    for symbol, bars in sorted(series.items()):
        name = f"{symbol}_candles.json"
        payload = exporter._write_json(dest / name, bars)
        manifest["files"][symbol] = {
            "file": name, "sha256": hashlib.sha256(payload).hexdigest(), "ohlcv_hash": ohlcv_hash(bars),
            "count": len(bars), "first": bars[0]["time"], "last": bars[-1]["time"],
            "providers": ["synthetic"], "null_adjustment_factors": 0, "unknown_fetched_at": 0,
            "fetched_at_min": None, "fetched_at_max": None}
    exporter._write_json(dest / "manifest.json", manifest)
    return manifest


# ------------------------------------------------------------------- shared pipeline state

@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("cli_e2e")
    write_export(root / "bars")
    return {"root": root, "bars": root / "bars"}


@pytest.fixture(scope="module")
def built(world):
    """build-signals: 1 worker with the holdout, 2 workers with the holdout, 1 worker without."""
    root, bars = world["root"], world["bars"]
    res = {}
    for key, extra in (("w1", ["--build-holdout", "--workers", "1"]), ("w2", ["--build-holdout", "--workers", "2"]),
                       ("noho", ["--workers", "1"])):
        res[key] = run("build-signals", "--bars-dir", bars, "--out", root / key, *extra)
        assert res[key][0] == 0, res[key]
    res["dirs"] = {k: root / k for k in ("w1", "w2", "noho")}
    return res


@pytest.fixture(scope="module")
def reported(world, built):
    root = world["root"]
    r1 = run("report", "--signals-dir", built["dirs"]["w1"], "--out", root / "report_w1",
             "--resamples", SMALL)
    r2 = run("report", "--signals-dir", built["dirs"]["w2"], "--out", root / "report_w2",
             "--resamples", SMALL)
    assert r1[0] == 0 and r2[0] == 0, (r1, r2)
    return {"w1": root / "report_w1", "w2": root / "report_w2", "stdout": r1[1], "stderr": r1[2]}


@pytest.fixture(scope="module")
def drafted(world, built, reported):
    root = world["root"]
    res = run("freeze-draft", "--signals-dir", built["dirs"]["w1"],
              "--selection", reported["w1"] / "selection.json", "--out", root / "freeze_draft.json")
    assert res[0] == 0, res
    return {"path": root / "freeze_draft.json", "stdout": res[1]}


def approved_copy(draft: Path, dest: Path, **overrides) -> Path:
    """What Kenneth does by hand: set approved_by and approved_on in a copy of the draft."""
    obj = json.loads(draft.read_text(encoding="utf-8"))
    obj["approved_by"] = "Test Approver"
    obj["approved_on"] = "2026-12-01"
    obj.update(overrides)
    dest.write_text(json.dumps(obj, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    return dest


# =========================================================== (a) argument handling, no data

def test_script_exposes_main_and_writes_nothing_itself():
    src = CLI_PATH.read_text(encoding="utf-8")
    assert re.search(r"^def main\(argv=None\) -> int:", src, re.M)
    # The script has no code that writes any file, so it has none that writes an approved freeze.
    for token in ("write_text", "write_bytes", "json.dump", "open(", ".mkdir(", "shutil"):
        assert token not in src, token


def test_no_subcommand_and_unknown_subcommand_are_argparse_errors():
    code, _, err = run()
    assert code == 2 and "usage" in err.lower()
    code, _, err = run("approve-everything")
    assert code == 2 and "invalid choice" in err


@pytest.mark.parametrize("argv", [
    ("build-signals", "--out", "x"),
    ("build-signals", "--bars-dir", "x"),
    ("report", "--signals-dir", "x"),
    ("freeze-draft", "--signals-dir", "x", "--out", "y"),
    ("holdout", "--signals-dir", "x", "--freeze", "f", "--selection", "s"),
])
def test_missing_required_arguments_are_argparse_errors(argv):
    code, _, err = run(*argv)
    assert code == 2 and "required" in err and "refused:" not in err


def test_resamples_must_be_a_positive_integer(tmp_path):
    for bad in ("0", "-5", "many"):
        code, _, err = run("report", "--signals-dir", tmp_path, "--out", tmp_path / "o", "--resamples", bad)
        assert code == 2 and "--resamples" in err and "refused:" not in err


def test_code_hash_prints_the_value_and_every_file_hash():
    code, out, err = run("code-hash")
    assert code == 0 and err == ""
    value = record.code_sha256(require_all=True)
    assert value in out
    manifest = record.code_manifest(require_all=True)
    assert "backend/scripts/scorer_research.py" in manifest
    for path, sha in manifest.items():
        assert path in out and sha in out
    assert len(set(HEX64.findall(out))) == len(manifest) + 1


def test_refusals_exit_2_with_a_refused_line_and_no_traceback(tmp_path):
    missing = tmp_path / "does-not-exist"
    assert_refused(run("build-signals", "--bars-dir", missing, "--out", tmp_path / "o1"), "manifest")
    assert not (tmp_path / "o1").exists()
    existing = tmp_path / "exists"
    existing.mkdir()
    assert_refused(run("build-signals", "--bars-dir", missing, "--out", existing), "must not exist")
    assert_refused(run("report", "--signals-dir", missing, "--out", tmp_path / "o2", "--resamples", SMALL),
                   "signals manifest")
    assert_refused(run("freeze-draft", "--signals-dir", missing, "--selection", tmp_path / "s.json",
                       "--out", tmp_path / "f.json"), "signals manifest")
    assert not (tmp_path / "f.json").exists()
    res = run("holdout", "--signals-dir", missing, "--freeze", tmp_path / "nofreeze.json",
              "--selection", tmp_path / "s.json", "--out", tmp_path / "ho", "--resamples", SMALL)
    assert_refused(res, "no freeze file")
    assert not (tmp_path / "ho").exists()


def test_small_resamples_print_the_loud_banner_but_2000_does_not(tmp_path):
    res = run("report", "--signals-dir", tmp_path / "nope", "--out", tmp_path / "o", "--resamples", "50")
    assert "NOT protocol-conformant" in res[2] and "50" in res[2]
    res = run("report", "--signals-dir", tmp_path / "nope", "--out", tmp_path / "o", "--resamples", "2000")
    assert "NOT protocol-conformant" not in res[2]


def test_holdout_prints_its_one_time_warning_before_anything_is_read(tmp_path):
    code, out, err = run("holdout", "--signals-dir", tmp_path / "nope", "--freeze", tmp_path / "f.json",
                         "--selection", tmp_path / "s.json", "--out", tmp_path / "ho")
    assert code == 2
    assert err.index("ONLY ONCE") < err.index("refused:")
    assert "no code change" in err.lower()


# ===================================================================== (b) end to end

def test_synthetic_export_is_in_the_real_layout(world):
    bars = world["bars"]
    manifest = json.loads((bars / "manifest.json").read_bytes())
    exporter = _load(EXPORTER_PATH, "export_tuning_bars_layout_check")
    assert set(manifest) == {"schema", "bounds", "cells", "universes", "probes", "benchmarks", "requested",
                             "available", "missing", "files", "provenance"}
    for sym, meta in manifest["files"].items():
        raw = (bars / meta["file"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == meta["sha256"]
        series = json.loads(raw)
        assert raw == (json.dumps(series, ensure_ascii=False, allow_nan=False, sort_keys=True,
                                  separators=(",", ":")) + "\n").encode("utf-8")
        assert meta["count"] == len(series) and meta["first"] == series[0]["time"]
    assert exporter.PROBES == tuple(manifest["probes"])
    # the reader accepts it
    loaded, _ = signals.load_manifest(bars)
    assert signals.research_universe(loaded)[0] == ["SYNA", "SYNB"]


def test_build_signals_output_and_sealing(built, world):
    out = built["w1"][1]
    assert str(built["dirs"]["w1"] / "signals_manifest.json") in out
    for seg in ("TRAIN", "VALIDATION", "RECENT"):
        assert re.search(rf"{seg}\D+\d+", out), out
    assert "HOLDOUT" in out and "must not be opened" in out
    assert "2/2 symbols" in built["w1"][2]   # progress goes to stderr
    manifest = json.loads((built["dirs"]["w1"] / "signals_manifest.json").read_bytes())
    assert manifest["provenance"]["code_sha256"] == record.code_sha256(require_all=True)
    assert "scorer_research.py build-signals" in manifest["provenance"]["command_line"]
    assert manifest["files"]["TRAIN"]["rows"] > 0
    assert manifest["holdout_file"]["rows"] > 0
    assert manifest["segments"]["TRAIN"] == ["2017-03-01", "2020-12-31"]
    # the build without --build-holdout never scored, wrote or named a holdout
    noho = built["dirs"]["noho"]
    assert not (noho / "holdout").exists()
    assert "holdout_file" not in json.loads((noho / "signals_manifest.json").read_bytes())
    assert "was not built" in built["noho"][1] or "not built" in built["noho"][1].lower()
    assert "must not be opened" not in built["noho"][1]
    # a segment's file does not depend on whether the holdout was built
    for seg in ("train", "validation", "recent"):
        name = f"signals_{seg}.jsonl.gz"
        assert (noho / name).read_bytes() == (built["dirs"]["w1"] / name).read_bytes()


def test_two_workers_are_byte_identical_to_one_worker(built):
    d1, d2 = built["dirs"]["w1"], built["dirs"]["w2"]
    files1 = sorted(p.relative_to(d1).as_posix() for p in d1.rglob("*") if p.is_file())
    files2 = sorted(p.relative_to(d2).as_posix() for p in d2.rglob("*") if p.is_file())
    assert files1 == files2 and "holdout/signals_holdout.jsonl.gz" in files1
    for rel in files1:
        if rel == "signals_manifest.json":
            continue
        assert (d1 / rel).read_bytes() == (d2 / rel).read_bytes(), rel
    m1, m2 = (json.loads((d / "signals_manifest.json").read_bytes()) for d in (d1, d2))
    assert "--workers 1" in m1["provenance"].pop("command_line")
    assert "--workers 2" in m2["provenance"].pop("command_line")
    assert m1 == m2


def test_build_signals_refuses_a_changed_bars_file(world, tmp_path):
    bars = tmp_path / "bars_tampered"
    shutil.copytree(world["bars"], bars)
    target = bars / "SYNA_candles.json"
    raw = bytearray(target.read_bytes())
    pos = raw.index(b'"close":') + 9
    raw[pos] = ord("1") if raw[pos] != ord("1") else ord("2")
    target.write_bytes(bytes(raw))
    assert_refused(run("build-signals", "--bars-dir", bars, "--out", tmp_path / "sig"), "sha256 mismatch")
    assert not (tmp_path / "sig").exists()


def test_report_writes_the_three_files_and_never_needs_the_holdout(reported, built, world):
    rep = reported["w1"]
    for name in ("report.md", "result.json", "selection.json"):
        assert (rep / name).is_file(), name
    result = json.loads((rep / "result.json").read_bytes())
    selection = json.loads((rep / "selection.json").read_bytes())
    assert result["resamples"] == 170
    assert result["code_sha256"] == record.code_sha256(require_all=True) == selection["code_sha256"]
    assert set(selection["horizons"]) == {"Swing", "Position"}
    assert "HOLDOUT" not in json.dumps(result["stage_a"])
    out, err = reported["stdout"], reported["stderr"]
    assert str(rep / "report.md") in out and str(rep / "selection.json") in out and str(rep / "result.json") in out
    for h in ("Swing", "Position"):
        assert re.search(rf"{h}: (no change|weights)", out), out
    assert "NOT protocol-conformant" in err
    # the report is the same whether the signals came from 1 or 2 workers
    r2 = json.loads((reported["w2"] / "result.json").read_bytes())
    assert r2["stage_a"] == result["stage_a"] and r2["stage_b"] == result["stage_b"]
    # it did not need the holdout file: the same report is produced when it is not there
    assert (built["dirs"]["noho"] / "signals_manifest.json").is_file()


def test_report_summary_prints_selected_weights_per_horizon(tmp_path, monkeypatch):
    """The synthetic run selects nothing (INCONCLUSIVE), so the weights branch is checked with a stand-in report."""
    def fake_run_report(signals_dir, out_dir, **kwargs):
        Path(out_dir).mkdir()
        sel = {"horizons": {"Swing": {"weights": {"trend": 0.5, "pullback": 0.2, "trigger": 0.2, "vol": 0.1},
                                      "J": 0.04, "reason": None, "candidates_tried": 286},
                            "Position": {"weights": None, "J": None, "reason": "no eligible candidate",
                                         "candidates_tried": 286}}}
        (Path(out_dir) / "selection.json").write_text(json.dumps(sel), encoding="utf-8")
        assert kwargs["resamples"] == 2000 and "scorer_research.py report" in kwargs["command_line"]
        return {}
    monkeypatch.setattr(record, "run_report", fake_run_report)
    code, out, err = run("report", "--signals-dir", tmp_path, "--out", tmp_path / "r")
    assert code == 0 and err == ""
    assert "Swing: weights trend=0.5 pullback=0.2 trigger=0.2 vol=0.1" in out
    assert "Position: no change (no eligible candidate)" in out


def test_report_refuses_an_existing_output_directory(reported, built):
    assert_refused(run("report", "--signals-dir", built["dirs"]["w1"], "--out", reported["w1"],
                       "--resamples", SMALL), "exists")


def test_freeze_draft_is_unapproved_and_says_so(drafted, built, reported):
    draft = json.loads(drafted["path"].read_bytes())
    assert draft["approved_by"] is None and draft["approved_on"] is None
    assert draft["code_sha256"] == record.code_sha256(require_all=True)
    assert draft["selected_weights"] == {h: reported_weights(reported, h) for h in ("Swing", "Position")}
    out = drafted["stdout"]
    assert str(drafted["path"]) in out
    assert "approved_by" in out and "approved_on" in out and "null" in out
    assert "Kenneth" in out and "decision" in out


def reported_weights(reported, h):
    return json.loads((reported["w1"] / "selection.json").read_bytes())["horizons"][h]["weights"]


def test_freeze_draft_refuses_signals_built_without_the_holdout(built, reported, tmp_path):
    res = run("freeze-draft", "--signals-dir", built["dirs"]["noho"],
              "--selection", reported["w1"] / "selection.json", "--out", tmp_path / "freeze.json")
    assert_refused(res, "--build-holdout")
    assert not (tmp_path / "freeze.json").exists()


def test_freeze_draft_refuses_an_existing_file(drafted, built, reported):
    assert_refused(run("freeze-draft", "--signals-dir", built["dirs"]["w1"],
                       "--selection", reported["w1"] / "selection.json", "--out", drafted["path"]), "exists")


def test_holdout_refuses_the_unapproved_draft_and_stays_sealed(drafted, built, reported, tmp_path):
    out_dir = tmp_path / "ho"
    res = run("holdout", "--signals-dir", built["dirs"]["w1"], "--freeze", drafted["path"],
              "--selection", reported["w1"] / "selection.json", "--out", out_dir, "--resamples", SMALL)
    assert_refused(res, "not approved")
    assert not out_dir.exists()


def test_holdout_refuses_when_the_code_hash_no_longer_matches(drafted, built, reported, tmp_path,
                                                             monkeypatch):
    freeze = approved_copy(drafted["path"], tmp_path / "approved.json")
    monkeypatch.setattr(record, "code_sha256", lambda *a, **k: "f" * 64)
    assert_refused(run("report", "--signals-dir", built["dirs"]["w1"], "--out", tmp_path / "r2",
                       "--resamples", SMALL), "differs from the current tree")
    assert not (tmp_path / "r2").exists()
    res = run("holdout", "--signals-dir", built["dirs"]["w1"], "--freeze", freeze,
              "--selection", reported["w1"] / "selection.json", "--out", tmp_path / "ho", "--resamples", SMALL)
    assert_refused(res, "differs from the current tree")
    assert not (tmp_path / "ho").exists()
    assert_refused(run("freeze-draft", "--signals-dir", built["dirs"]["w1"],
                       "--selection", reported["w1"] / "selection.json", "--out", tmp_path / "d2.json"))
    # the tamper is only the patch: the real tree still matches
    monkeypatch.undo()
    assert record.code_sha256(require_all=True) == json.loads(drafted["path"].read_bytes())["code_sha256"]


def test_holdout_refuses_a_selection_changed_after_the_draft(drafted, built, reported, tmp_path):
    sel = tmp_path / "selection.json"
    obj = json.loads((reported["w1"] / "selection.json").read_bytes())
    obj["horizons"]["Swing"]["reason"] = "edited after the freeze draft"
    sel.write_text(json.dumps(obj, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    freeze = approved_copy(drafted["path"], tmp_path / "approved.json")
    res = run("holdout", "--signals-dir", built["dirs"]["w1"], "--freeze", freeze, "--selection", sel,
              "--out", tmp_path / "ho", "--resamples", SMALL)
    assert_refused(res, "selection_sha256")
    assert not (tmp_path / "ho").exists()


def test_holdout_runs_once_with_a_hand_approved_freeze(drafted, built, reported, world):
    root = world["root"]
    freeze = approved_copy(drafted["path"], root / "freeze_approved.json")
    out_dir = root / "holdout_out"
    args = ("holdout", "--signals-dir", built["dirs"]["w1"], "--freeze", freeze,
            "--selection", reported["w1"] / "selection.json", "--out", out_dir, "--resamples", SMALL)
    code, out, err = run(*args)
    assert code == 0, (out, err)
    assert err.index("ONLY ONCE") >= 0 and "NOT protocol-conformant" in err
    for name in ("holdout_result.json", "holdout_report.md"):
        assert (out_dir / name).is_file(), name
        assert str(out_dir / name) in out
    result = json.loads((out_dir / "holdout_result.json").read_bytes())
    assert result["approved_by"] == "Test Approver" and result["approved_on"] == "2026-12-01"
    assert result["code_sha256"] == record.code_sha256(require_all=True)
    assert result["n_signals"] > 0
    # exactly once: the directory is consumed, a second look is refused and changes nothing
    before = {p.name: p.read_bytes() for p in out_dir.iterdir()}
    assert_refused(run(*args), "already unsealed")
    assert {p.name: p.read_bytes() for p in out_dir.iterdir()} == before
    # a different --out does not buy a second look: the marker in the signals directory refuses it
    other = root / "holdout_out_again"
    again = [str(other) if str(a) == str(out_dir) else a for a in args]
    assert_refused(run(*again), "already unsealed")
    assert not other.exists()
