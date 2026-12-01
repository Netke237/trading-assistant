"""STOCKS-HORIZON-T3 scorer research script: command line over ``app.services.scorer_research``.

Subcommands: ``code-hash``, ``build-signals``, ``report``, ``freeze-draft``, ``holdout``.
Run from the repository root with the Python 3.11 virtual environment; the run order and
what every step means are in ``docs/superpowers/plans/2026-12-01-stocks-horizon-t3-runbook.md``.

This file only parses arguments, prints and maps refusals to exit code 2: every number, hash
and rule lives in the library. It writes no file itself and has no code path that approves a
freeze: the freeze draft always leaves the approval fields empty, and filling them in is
Kenneth's decision, made by hand.
"""
from __future__ import annotations

import argparse
import atexit
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# A cold confidence_cache import (it comes in through the stock scan router that the replay
# uses) creates the application's persisted cache database and purges expired rows. A research
# run must not touch that: when this file runs as a script, point the cache at a throw-away
# directory BEFORE the first app import. The setting stays for the whole process so the
# worker processes of --workers inherit it. Nothing reads this cache during the replay.
_ISOLATED_CACHE = None
if __name__ == "__main__" and "app.data.confidence_cache" not in sys.modules:
    _ISOLATED_CACHE = tempfile.TemporaryDirectory(prefix="scorer-research-cache-", ignore_cleanup_errors=True)
    os.environ["BAMENDJOU_CONFIDENCE_CACHE_DB"] = str(Path(_ISOLATED_CACHE.name) / "confidence.db")
    atexit.register(_ISOLATED_CACHE.cleanup)

from app.services.scorer_research import record, signals, stats  # noqa: E402

REFUSED_EXIT = 2
PROGRESS_SECONDS = 5.0

# Errors that mean "the script refused": a violated rule, a changed or missing input. Never worked around.
_REFUSALS = (record.RecordError, signals.ExportIntegrityError, FileExistsError, FileNotFoundError)

_HOLDOUT_WARNING = """\
================================================================================
HOLDOUT: THIS LOOK IS TAKEN ONLY ONCE.
The sealed holdout is evaluated one time, with the frozen selection, the frozen
code and the frozen data. There is no code change and no re-run afterwards: a
bug found after this look is reported, and the run is not repeated on the same
holdout. If the script refuses below, nothing was opened; read the refusal,
do not work around it.
================================================================================"""


def _eprint(*parts) -> None:
    print(*parts, file=sys.stderr, flush=True)


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not an integer") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"{value} must be 1 or more")
    return value


def _command_line(argv) -> str:
    return subprocess.list2cmdline(["scorer_research.py", *argv])


def _resamples_banner(resamples: int) -> None:
    if resamples < stats.RESAMPLES:
        _eprint("!" * 78)
        _eprint(f"WARNING: --resamples {resamples} is below the protocol's {stats.RESAMPLES}. "
                "This result is NOT protocol-conformant:")
        _eprint("its intervals and classes are for wiring tests only and must not be used or published.")
        _eprint("!" * 78)


class _Progress:
    """'n/total symbols' on stderr, at most every few seconds (and the final one)."""

    def __init__(self) -> None:
        self._last = 0.0

    def __call__(self, done: int, total: int) -> None:
        now = time.monotonic()
        if done == total or now - self._last >= PROGRESS_SECONDS:
            self._last = now
            _eprint(f"{done}/{total} symbols")


# ------------------------------------------------------------------------------ commands

def _cmd_code_hash(args, argv) -> int:
    manifest = record.code_manifest(require_all=True)
    print(f"code_sha256: {record.code_sha256(require_all=True)}")
    print("Covered files (sha256 of the LF-normalised bytes):")
    for path in sorted(manifest):
        print(f"  {manifest[path]}  {path}")
    print("Compare this value with the code_sha256 recorded in the artefacts (signals_manifest.json, "
          "result.json, selection.json, the freeze file): they must be identical on every machine and step.")
    return 0


def _cmd_build_signals(args, argv) -> int:
    prov = record.provenance(_command_line(argv), require_all=True)
    print(f"code_sha256: {prov['code_sha256']}")
    result = signals.build_signals(args.bars_dir, args.out, include_holdout=args.build_holdout,
                                   workers=args.workers, provenance=prov, progress=_Progress())
    out = Path(args.out)
    print(f"signals manifest: {out / 'signals_manifest.json'}")
    print("signal rows per segment:")
    for seg in ("TRAIN", "VALIDATION", "RECENT"):
        entry = (result.get("files") or {}).get(seg) or {}
        print(f"  {seg}: {entry.get('rows', 0)}")
    hold = result.get("holdout_file")
    if hold:
        print(f"  HOLDOUT: {hold['rows']}")
        print(f"The HOLDOUT signal file was built: {out / hold['file']}")
        print("It must not be opened, read or copied by anyone until Kenneth has approved the freeze; "
              "only the holdout command reads it.")
    else:
        print("The HOLDOUT signal file was not built (no --build-holdout). `report` does not need it, but "
              "`freeze-draft` and `holdout` do: build again into a NEW directory with --build-holdout first.")
    return 0


def _cmd_report(args, argv) -> int:
    _resamples_banner(args.resamples)
    record.run_report(args.signals_dir, args.out, resamples=args.resamples,
                      command_line=_command_line(argv), require_all=True)
    out = Path(args.out)
    print(f"report:    {out / 'report.md'}")
    print(f"selection: {out / 'selection.json'}")
    print(f"result:    {out / 'result.json'}")
    selection = json.loads((out / "selection.json").read_bytes())
    print("Stage B selection per horizon (weights are trend/pullback/trigger/vol):")
    for horizon in signals.SCORING_HORIZONS:
        entry = selection["horizons"][horizon]
        weights = entry.get("weights")
        if weights:
            text = " ".join(f"{k}={weights[k]:g}" for k in signals.RULES)
            print(f"  {horizon}: weights {text} (J {entry.get('J')}, {entry.get('candidates_tried')} candidates tried)")
        else:
            print(f"  {horizon}: no change ({entry.get('reason')})")
    print("Live weights are unchanged under every outcome. Read report.md before drafting a freeze.")
    return 0


def _cmd_freeze_draft(args, argv) -> int:
    record.freeze_draft(args.signals_dir, args.selection, args.out, require_all=True)
    print(f"freeze draft: {args.out}")
    print("approved_by and approved_on are null: this is a DRAFT. The script never approves a freeze.")
    print("Approving it is Kenneth's decision: after reviewing report.md and selection.json he fills in both "
          "fields by hand in the draft, and commits the freeze file together with selection.json.")
    return 0


def _cmd_holdout(args, argv) -> int:
    _eprint(_HOLDOUT_WARNING)
    _resamples_banner(args.resamples)
    record.run_holdout(args.signals_dir, args.freeze, args.selection, args.out, resamples=args.resamples,
                       command_line=_command_line(argv), require_all=True)
    out = Path(args.out)
    print(f"holdout result: {out / 'holdout_result.json'}")
    print(f"holdout report: {out / 'holdout_report.md'}")
    print("The holdout has now been looked at. Do not run it again and do not change code or configuration; "
          "a bug found from here on is reported, not re-run.")
    return 0


# ---------------------------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="scorer_research.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = sub.add_parser("code-hash", help="print the code identity hash and the hash of every covered file")
    p.set_defaults(func=_cmd_code_hash)

    p = sub.add_parser("build-signals", help="replay the frozen export and write the signal files")
    p.add_argument("--bars-dir", type=Path, required=True, help="the frozen export directory (has manifest.json)")
    p.add_argument("--out", type=Path, required=True, help="NEW directory for the signal files")
    p.add_argument("--build-holdout", action="store_true",
                   help="also build the sealed holdout signal file (needed before freeze-draft); never opened here")
    p.add_argument("--workers", type=_positive_int, default=1, help="worker processes (default 1)")
    p.set_defaults(func=_cmd_build_signals)

    p = sub.add_parser("report", help="Stage A and Stage B on TRAIN, VALIDATION and RECENT (never the holdout)")
    p.add_argument("--signals-dir", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True, help="NEW directory for report.md, result.json, selection.json")
    p.add_argument("--resamples", type=_positive_int, default=stats.RESAMPLES,
                   help=f"bootstrap resamples (default {stats.RESAMPLES}, the protocol value)")
    p.set_defaults(func=_cmd_report)

    p = sub.add_parser("freeze-draft", help="write an UNAPPROVED freeze draft for Kenneth to review")
    p.add_argument("--signals-dir", type=Path, required=True)
    p.add_argument("--selection", type=Path, required=True, help="selection.json written by report")
    p.add_argument("--out", type=Path, required=True, help="the draft freeze file to create")
    p.set_defaults(func=_cmd_freeze_draft)

    p = sub.add_parser("holdout", help="the single look at the sealed holdout (needs an approved freeze)")
    p.add_argument("--signals-dir", type=Path, required=True)
    p.add_argument("--freeze", type=Path, required=True, help="the freeze file Kenneth approved by hand")
    p.add_argument("--selection", type=Path, required=True, help="selection.json that the freeze pins")
    p.add_argument("--out", type=Path, required=True, help="NEW directory for the holdout result and report")
    p.add_argument("--resamples", type=_positive_int, default=stats.RESAMPLES,
                   help=f"bootstrap resamples (default {stats.RESAMPLES}, the protocol value)")
    p.set_defaults(func=_cmd_holdout)
    return ap


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    try:
        return args.func(args, argv)
    except _REFUSALS as exc:
        _eprint(f"refused: {exc}")
        return REFUSED_EXIT


if __name__ == "__main__":
    sys.exit(main())
