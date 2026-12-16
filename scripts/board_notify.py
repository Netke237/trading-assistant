#!/usr/bin/env python3
"""Ping Kenneth on Telegram from a Board session (docs/agents/board.md, step 8).

    python3 scripts/board_notify.py "[claude] STOCK-PRES-P1: PR #150 ready for your go <link>"

Agents act through Kenneth's own GitHub token, and GitHub never notifies a user
of his own actions — so a new PR or question on the Board is silent unless
something else tells him. This is that something.

Reads the secrets the `board-watch` workflow uses, TELEGRAM_BOT_TOKEN and
TELEGRAM_CHAT_ID, and falls back to the app's own names
(BAMENDJOU_TELEGRAM_BOT_TOKEN, BAMENDJOU_TELEGRAM_CHAT_ID). Without them, or
when the send fails, it prints one loud `WARNING` line (with the message, so
nothing is lost) and still exits 0: Telegram is a courtesy, never a reason for
an agent to stop working. The token never appears in output. Standard library
only, so it runs in any container.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request

API = "https://api.telegram.org"
MAX_LEN = 4096  # Telegram's limit for one message
REPO_URL = "https://github.com/Netke237/trading-assistant"
BOARD_ISSUE = 151  # the pinned Board


def with_link(text: str) -> str:
    """Make sure the message can be tapped through to GitHub.

    A line that already carries a GitHub link is left alone. Otherwise every
    `#N` it mentions is linked (first three; GitHub redirects /issues/N to the
    pull request when N is one), and a line naming no number links the Board.
    Links are never cut off by Telegram's length limit.
    """
    if "https://github.com/" in text:
        return text[:MAX_LEN]
    numbers = list(dict.fromkeys(re.findall(r"#(\d+)", text)))[:3] or [str(BOARD_ISSUE)]
    links = "".join(f"\n{REPO_URL}/issues/{n}" for n in numbers)
    return text[:MAX_LEN - len(links)] + links


def _post(url: str, payload: dict, timeout: float) -> int:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https host)
        return resp.status


def credentials() -> tuple[str, str]:
    """(token, chat id) from the first set name of each pair; "" when missing."""
    def first(*names: str) -> str:
        return next((v for n in names if (v := os.getenv(n, "").strip())), "")
    return (first("TELEGRAM_BOT_TOKEN", "BAMENDJOU_TELEGRAM_BOT_TOKEN"),
            first("TELEGRAM_CHAT_ID", "BAMENDJOU_TELEGRAM_CHAT_ID"))


def send_telegram(text: str) -> tuple[bool, str]:
    """Send one message. Returns (ok, reason); never raises, never leaks the token."""
    token, chat = credentials()
    if not token or not chat:
        return False, "Telegram not configured: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID"
    payload = {"chat_id": chat, "text": with_link(text), "disable_web_page_preview": True}
    try:
        status = _post(f"{API}/bot{token}/sendMessage", payload, timeout=10)
    except Exception as exc:  # network, DNS, HTTP error: report the kind, never the URL
        return False, f"not sent ({type(exc).__name__})"
    if status != 200:
        return False, f"not sent (HTTP {status})"
    return True, "sent"


def main(argv: list[str]) -> int:
    text = " ".join(argv).strip()
    if not text:
        print("usage: board_notify.py <message>", file=sys.stderr)
        return 2
    ok, reason = send_telegram(text)
    if ok:
        print("[board-notify] sent")
    else:
        print(f"[board-notify] WARNING: {reason}; message: {text}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
