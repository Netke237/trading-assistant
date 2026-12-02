"""Console control of phone passkeys (MOBILE-P1A T1, design section 2).

    cd backend
    python -m app.cli.mobile_auth enrol    # print a 6-digit code valid 10 minutes
    python -m app.cli.mobile_auth list     # passkeys (never keys), sessions, codes
    python -m app.cli.mobile_auth reset    # delete every passkey, session and code

There is no network path that creates or removes a passkey without an
enrolment code or this console.

It must act on the SAME database as the running backend (plan audit r1 F1):
only main.py normally loads the root .env, and config.py defaults DATABASE_URL
to ./dev.db, so a bare CLI would silently use another file. Hence
load_dotenv() runs BEFORE anything imports app.config / app.database, the
effective dialect and host/file are printed before any action, and the CLI
refuses to run on the SQLite default while the root .env names another
database. It creates no tables: run the backend once (SQLite) or
`alembic upgrade head` (PostgreSQL) first. `reset` re-counts after its commit
and exits non-zero unless everything is gone.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from dotenv import dotenv_values, find_dotenv, load_dotenv

load_dotenv()   # same root .env the backend loads, BEFORE settings are imported

_SQLITE_DEFAULT = "sqlite+aiosqlite:///./dev.db"
_TABLES = ("mobile_passkeys", "mobile_sessions", "mobile_enrol_codes")


class CliError(Exception):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def describe_database(url: str) -> str:
    """Dialect plus host or file, never a password."""
    from sqlalchemy.engine import make_url
    parsed = make_url(url)
    dialect = parsed.get_backend_name()
    if dialect == "sqlite":
        path = parsed.database or ":memory:"
        where = path if path == ":memory:" else str(Path(path).resolve())
        return f"{dialect} file {where}"
    host = parsed.host or "localhost"
    port = f":{parsed.port}" if parsed.port else ""
    return f"{dialect} {host}{port}/{parsed.database or ''}"


def refuse_if_wrong_database(url: str) -> None:
    if url != _SQLITE_DEFAULT:
        return
    dotenv_path = find_dotenv()
    if not dotenv_path:
        return
    named = dotenv_values(dotenv_path).get("DATABASE_URL")
    if named and named != _SQLITE_DEFAULT:
        raise CliError(
            f"Refusing to run: the effective database is the SQLite default ({_SQLITE_DEFAULT}) but "
            f"{dotenv_path} (.env) names another database. A DATABASE_URL set in the shell overrides "
            "the .env; unset it so this CLI and the backend use the same database.", 2)


async def _ensure_tables(engine) -> None:
    from sqlalchemy import inspect
    async with engine.connect() as conn:
        present = set(await conn.run_sync(lambda c: inspect(c).get_table_names()))
    missing = [t for t in _TABLES if t not in present]
    if missing:
        raise CliError(
            f"Missing tables {', '.join(missing)}. Mobile access is not set up on this database: "
            "start the backend once (SQLite) or run `alembic upgrade head` (PostgreSQL), "
            "with the WEBAUTHN_* and MOBILE_EDGE_SECRET settings in .env, then retry.", 2)


async def _run(command: str, url: str) -> int:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from app.services import mobile_auth as svc

    engine = create_async_engine(url)
    try:
        await _ensure_tables(engine)
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as db:
            if command == "enrol":
                code = await svc.create_enrol_code(db)
                print("Enrolment code (valid 10 minutes, single use):")
                print(f"  {code}")
                return 0
            if command == "list":
                rows = await svc.list_passkeys(db)
                counts = await svc.count_all(db)
                print(f"Passkeys: {counts['passkeys']}")
                for row in rows:
                    print(f"  {row['id']}  {row['label']}  created {row['createdAt']}  "
                          f"last used {row['lastUsedAt'] or 'never'}")
                print(f"Sessions: {counts['sessions']}   Enrolment codes: {counts['codes']}")
                return 0
            if command == "reset":
                left = await svc.reset_all(db)
                names = {"passkeys": "mobile_passkeys", "sessions": "mobile_sessions", "codes": "mobile_enrol_codes"}
                for key, table in names.items():
                    print(f"{table}: {left[key]} left")
                if any(left.values()):
                    remaining = ", ".join(f"{names[k]}={v}" for k, v in left.items() if v)
                    print(f"RESET INCOMPLETE: rows remain after commit ({remaining}).", file=sys.stderr)
                    return 1
                print("Reset complete: every passkey, session and enrolment code is gone.")
                return 0
        return 2
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli.mobile_auth", description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("enrol", "list", "reset"))
    args = parser.parse_args(argv)

    from app.config import get_settings
    url = get_settings().DATABASE_URL
    print(f"Database: {describe_database(url)}")
    try:
        refuse_if_wrong_database(url)
        return asyncio.run(_run(args.command, url))
    except CliError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
