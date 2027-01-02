"""Copy existing scan evidence into scan_evidence_history (#943).

Dry run by default (everything is rolled back); --apply commits. Running it again
inserts nothing new. Prints counts only, never payloads or the database URL.

    cd backend && python scripts/import_scan_evidence_history.py [--apply]
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# Ensure backend directory is in sys.path
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))


async def run(apply: bool) -> dict:
    import app.database as database
    from app.services.scan_evidence_history import import_existing

    # DEBUG=true turns on SQL echo, which would print the payloads.
    database.engine.echo = False
    try:
        async with database.AsyncSessionLocal() as db:
            return await import_existing(db, dry_run=not apply)
    finally:
        await database.engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import existing scan evidence into history.")
    parser.add_argument("--apply", action="store_true", help="commit (default: dry run)")
    args = parser.parse_args(argv)
    try:
        counts = asyncio.run(run(args.apply))
    except Exception as error:
        # The type only: database errors carry the URL or the payload.
        print(f"Import failed ({type(error).__name__}); nothing was written.", file=sys.stderr)
        return 1
    print("Applied." if args.apply else "Dry run: nothing was written. Use --apply to commit.")
    for source, values in counts.items():
        print(f"{source}: " + " ".join(f"{name}={value}" for name, value in values.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
