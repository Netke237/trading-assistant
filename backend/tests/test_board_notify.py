"""scripts/board_notify.py — the Board's Telegram ping (docs/agents/board.md step 8).

Loaded via importlib like test_claim_script.py. No test touches the network:
the HTTP call is replaced by a recorder.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_SCRIPT_PATH = Path(__file__).parent.parent.parent / "scripts" / "board_notify.py"
_spec = importlib.util.spec_from_file_location("board_notify", _SCRIPT_PATH)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)  # type: ignore[union-attr]


@pytest.fixture
def sent(monkeypatch):
    calls: list[tuple[str, dict]] = []

    def fake_post(url: str, payload: dict, timeout: float) -> int:
        calls.append((url, payload))
        return 200

    monkeypatch.setattr(_mod, "_post", fake_post)
    return calls


def test_without_credentials_it_prints_and_succeeds(monkeypatch, sent, capsys):
    monkeypatch.delenv("BAMENDJOU_TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("BAMENDJOU_TELEGRAM_CHAT_ID", raising=False)
    assert _mod.main(["[claude] P1 PR ready"]) == 0
    assert sent == []
    assert "not configured" in capsys.readouterr().out


def test_with_credentials_it_sends_the_line_to_the_chat(monkeypatch, sent):
    monkeypatch.setenv("BAMENDJOU_TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("BAMENDJOU_TELEGRAM_CHAT_ID", "42")
    assert _mod.main(["[claude]", "P1", "PR", "ready"]) == 0
    url, payload = sent[0]
    assert url == "https://api.telegram.org/bot123:abc/sendMessage"
    assert payload == {"chat_id": "42", "text": f"[claude] P1 PR ready\n{BOARD}",
                       "disable_web_page_preview": True}


def test_a_failed_send_never_fails_the_caller_and_never_prints_the_token(monkeypatch, capsys):
    monkeypatch.setenv("BAMENDJOU_TELEGRAM_BOT_TOKEN", "123:secret-token")
    monkeypatch.setenv("BAMENDJOU_TELEGRAM_CHAT_ID", "42")

    def boom(url, payload, timeout):
        raise OSError(f"connection refused to {url}")

    monkeypatch.setattr(_mod, "_post", boom)
    assert _mod.main(["hello"]) == 0
    out = capsys.readouterr()
    assert "secret-token" not in out.out + out.err
    assert "not sent" in out.out


def test_an_empty_message_is_a_usage_error(monkeypatch, sent):
    monkeypatch.setenv("BAMENDJOU_TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("BAMENDJOU_TELEGRAM_CHAT_ID", "42")
    assert _mod.main(["   "]) == 2
    assert sent == []


def test_long_messages_are_cut_to_telegram_limit(monkeypatch, sent):
    monkeypatch.setenv("BAMENDJOU_TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("BAMENDJOU_TELEGRAM_CHAT_ID", "42")
    assert _mod.main(["x" * 5000]) == 0
    assert len(sent[0][1]["text"]) == _mod.MAX_LEN
    assert sent[0][1]["text"].endswith(BOARD)  # the link survives the cut


REPO = "https://github.com/Netke237/trading-assistant"
BOARD = f"{REPO}/issues/151"


@pytest.mark.parametrize("message, links", [
    # every referenced number is linked once, in order
    ("[merged] #162 EXACT-STRIKE: PR #512 merged; check on #505, see #162",
     [f"{REPO}/issues/162", f"{REPO}/issues/512", f"{REPO}/issues/505"]),
    # at most three, so a chatty line stays readable
    ("#1 #2 #3 #4", [f"{REPO}/issues/1", f"{REPO}/issues/2", f"{REPO}/issues/3"]),
    # no number at all: the Board
    ("[claude] nothing ready", [BOARD]),
])
def test_a_message_without_a_link_gets_one(message, links):
    assert _mod.with_link(message) == "\n".join([message, *links])


def test_a_message_that_already_has_a_link_is_left_alone():
    message = f"[needs-kenneth] #173 ready — {REPO}/issues/173"
    assert _mod.with_link(message) == message


def test_missing_secrets_print_a_loud_warning_naming_the_secrets(monkeypatch, sent, capsys):
    for n in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "BAMENDJOU_TELEGRAM_BOT_TOKEN", "BAMENDJOU_TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(n, raising=False)
    assert _mod.main(["hi"]) == 0
    out = capsys.readouterr().out
    assert "WARNING" in out and "TELEGRAM_BOT_TOKEN" in out and "TELEGRAM_CHAT_ID" in out and "hi" in out


def test_workflow_secret_names_win_over_the_app_names(monkeypatch, sent):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:new")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "7")
    monkeypatch.setenv("BAMENDJOU_TELEGRAM_BOT_TOKEN", "2:old")
    monkeypatch.setenv("BAMENDJOU_TELEGRAM_CHAT_ID", "9")
    assert _mod.main(["hi"]) == 0
    assert sent[0][0].endswith("bot1:new/sendMessage") and sent[0][1]["chat_id"] == "7"


def test_failed_send_prints_a_warning(monkeypatch, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:tok")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "7")
    monkeypatch.setattr(_mod, "_post", lambda *a, **k: 400)
    assert _mod.main(["hi"]) == 0
    assert "WARNING: not sent (HTTP 400)" in capsys.readouterr().out
