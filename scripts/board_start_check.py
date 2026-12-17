#!/usr/bin/env python3
"""START/SKIP check for the scheduled "work the board" session.

Prints exactly one line and exits:
    START: <reason>                 exit 0
    SKIP: <reason>                  exit 0
    ERROR: cannot verify (<class>)  exit 1  (the session then stops)

Token: GITHUB_TOKEN, else GH_TOKEN, else `gh auth token`. Repo: GITHUB_REPOSITORY,
else Netke237/trading-assistant. The token is never printed. Standard library only.
"""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from board_watch import GitHub, gather, start_decision  # noqa: E402

DEFAULT_REPO = "Netke237/trading-assistant"


def find_token() -> str:
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        if os.getenv(name):
            return os.environ[name]
    out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=30, check=True)
    return out.stdout.strip()


def main(argv: list[str] | None = None) -> int:
    try:
        token = find_token()
        if not token:
            raise PermissionError("no token")
        repo = os.getenv("GITHUB_REPOSITORY") or DEFAULT_REPO
        data = gather(GitHub(repo, token), strict=True)
        verdict, reason = start_decision(data, datetime.now(timezone.utc).replace(microsecond=0))
    except Exception as exc:  # never print the URL, headers or token
        print(f"ERROR: cannot verify ({type(exc).__name__})")
        return 1
    print(f"{verdict}: {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
