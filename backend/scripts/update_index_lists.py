"""Update the Nasdaq-100, Dow 30 and S&P 500 lists from their Wikipedia pages, then refresh the
S&P 500 volume (liquidity) column.

The same service, safety rules and writer lock as "Run now" in Settings: a change over the limit
(S&P 500 20, Nasdaq-100 12, Dow 30 4) is held, a rejected page leaves its list as it is. There is
no second-sighting wait here, because a person asked.

Run from repo root:
    python backend/scripts/update_index_lists.py [--dry-run] [--force]

    --dry-run   Fetch and show what would be added and removed. Writes nothing and downloads no volume.
    --force     Skip the change limit (you have looked at the changes). The page checks stay.

Membership and volume run; the follow-up (price history and fundamentals for added symbols) does
not, because it needs the running app. The next nightly ingestion loads the new symbols.
Exit code 1: another process holds the writer lock (it is named), a page was rejected, or a step failed.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow running from repo root: python backend/scripts/update_index_lists.py
sys.path.insert(0, str(Path(__file__).parent.parent))
from app.data.index_lists_lock import LockBusy, WriterLock  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true",
                        help="Fetch and show the changes; write nothing and download no volume.")
    parser.add_argument("--force", action="store_true", help="Skip the change limit.")
    return parser.parse_args(argv)


def _show(name: str, status: str, added: list[str], removed: list[str], reason: str = "") -> None:
    print(f"{name}: {status}" + (f" ({reason})" if reason else ""))
    if added:
        print(f"  add:    {', '.join(added)}")
    if removed:
        print(f"  remove: {', '.join(removed)}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.dry_run:
        return _dry_run()
    from app.services import index_lists_pipeline as pipeline
    try:
        report = pipeline.run_pipeline("manual", skip_limit=args.force, follow_up=False)
    except LockBusy as exc:
        print(f"ERROR: {exc}. Nothing was changed; try again when it has finished.", file=sys.stderr)
        return 1

    rejected = False
    if report["membership"]["error"]:
        print(f"ERROR: membership step failed: {report['membership']['error']}", file=sys.stderr)
    for name, out in report["membership"]["lists"].items():
        _show(name, out["status"], out["added"], out["removed"], out["reason"])
        if out["status"] == "held":
            print("  Held for approval. Re-run with --force to apply it, or use Preview and Apply in Settings.")
        rejected = rejected or out["status"] == "rejected"
    vol = report["volume"]
    if vol["status"] == "done":
        print(f"Volume: {vol['updated']} S&P 500 symbols have a liquidity above zero.")
    else:
        print(f"ERROR: volume step {vol['status']}: {vol['error']}", file=sys.stderr)
    applied_adds = [s for out in report["membership"]["lists"].values()
                    if out["status"] == "applied" for s in out["added"]]
    if applied_adds:
        print(f"{len(set(applied_adds))} symbols were added. Their price history is not loaded by this script: "
              f"the next nightly ingestion loads them.")
    if report["error"]:
        print(f"ERROR: {report['error']}", file=sys.stderr)
    return 0 if report["ok"] and not rejected else 1


def _dry_run() -> int:
    from app.services import index_membership_service as ims
    lock = WriterLock()
    try:
        lock.acquire("update_index_lists.py --dry-run")
    except LockBusy as exc:
        print(f"ERROR: {exc}. Nothing was changed; try again when it has finished.", file=sys.stderr)
        return 1
    try:
        result = ims.refresh("preview")
    finally:
        lock.release()
    rejected = False
    for name, out in result.lists.items():
        _show(name, out.status, out.added, out.removed, out.reason)
        rejected = rejected or out.status == "rejected"
    print("\nDry run: no list was written and no volume was downloaded.")
    return 1 if rejected else 0


if __name__ == "__main__":
    sys.exit(main())
