"""Last alert delivery outcome per channel, for the config-health banner.

NOTIFY-DELIVERY-HEALTH (plan docs/superpowers/plans/2026-11-30-notify-delivery-health-plan-v2.md).
Gmail alerts once failed silently for ~3 months (revoked App Password) because
dispatch._safe_notify only logged the failure. Both REAL alert sends and successful Settings tests matching the saved config
fingerprint are observations (failed or unsaved-credential Settings tests do not
overwrite the saved config's record).

State is IN MEMORY: after a backend restart every enabled channel is
"unverified" until its next real send or matching successful Settings test, and
after a fix a channel stays shown until one of those succeeds. That is the
accepted limit.

Each record carries a sha256 of the credentials/target the send actually used.
report() counts a record only when it matches the CURRENT saved config, so an
observation made under old credentials (a settings save, a hand edit, an env
change, or a send in flight during a save) can never describe the new ones: it
reads as "unverified". The fingerprint and every secret stay out of the
payload and the logs; reasons are fixed strings, never str(exc).
"""
from __future__ import annotations

import hashlib
import os
import smtplib
import threading
import time

import httpx

_lock = threading.Lock()
_records: dict[str, dict] = {}

_NAMES = {'gmail': 'Gmail', 'telegram': 'Telegram'}
CHANNELS = ('gmail', 'telegram')   # report order

UNREADABLE = {'channel': '', 'state': 'unreadable',
              'reason': 'Delivery status could not be read', 'at': 0}


def _fp(*parts) -> str:
    return hashlib.sha256('\x1f'.join(str(p) for p in parts).encode('utf-8')).hexdigest()


def fp_from_send(channel: str, kw: dict) -> str:
    """Fingerprint of what a send actually used (the kwargs plus env fallbacks;
    BAMENDJOU_GMAIL_TO is applied by callers such as dispatch.py and chart_alerts.py,
    not by send_gmail)."""
    if channel == 'gmail':
        return _fp(kw.get('smtp_user') or os.getenv('BAMENDJOU_GMAIL_USER', ''),
                   str(kw.get('smtp_password') or os.getenv('BAMENDJOU_GMAIL_PASSWORD', '')).replace(' ', ''),
                   kw.get('to') or os.getenv('BAMENDJOU_GMAIL_TO', ''))
    return _fp(kw.get('bot_token') or os.getenv('BAMENDJOU_TELEGRAM_BOT_TOKEN', ''),
               kw.get('chat_id') or os.getenv('BAMENDJOU_TELEGRAM_CHAT_ID', ''))


def fp_from_cfg(channel: str, block: dict) -> str:
    """Fingerprint of the credentials a send made from this saved block would use now."""
    if channel == 'gmail':
        return _fp(block.get('smtp_user', '') or os.getenv('BAMENDJOU_GMAIL_USER', ''),
                   str(block.get('smtp_password', '') or os.getenv('BAMENDJOU_GMAIL_PASSWORD', '')).replace(' ', ''),
                   block.get('to', '') or os.getenv('BAMENDJOU_GMAIL_TO', ''))
    return _fp(block.get('bot_token', '') or os.getenv('BAMENDJOU_TELEGRAM_BOT_TOKEN', ''),
               block.get('chat_id', '') or os.getenv('BAMENDJOU_TELEGRAM_CHAT_ID', ''))


def reason_for(channel: str, exc: BaseException) -> str:
    """A FIXED, non-secret reason. Never built from str(exc) (httpx errors embed the bot token)."""
    name = _NAMES.get(channel, 'Alert')
    if channel == 'gmail':
        if isinstance(exc, smtplib.SMTPAuthenticationError):
            return 'Gmail rejected the login'
        if isinstance(exc, (smtplib.SMTPException, OSError)):
            return 'Gmail could not reach the mail server'
    elif channel == 'telegram':
        if isinstance(exc, httpx.HTTPStatusError):
            if exc.response.status_code in (401, 403, 404):
                return 'Telegram rejected the bot token or chat id'
            return 'Telegram returned an error'
        if isinstance(exc, (httpx.HTTPError, OSError)):
            return 'Telegram could not be reached'
    return f'{name} send failed'


def not_configured_reason(channel: str) -> str:
    return f"{_NAMES.get(channel, 'Alert')} is not configured"


def record(channel: str, ok: bool, reason: str, fingerprint: str) -> None:
    with _lock:
        _records[channel] = {'ok': ok, 'reason': '' if ok else reason,
                             'at': time.time(), 'fp': fingerprint}


def report(cfg: dict, readable: bool) -> list[dict]:
    """The `delivery` entries for GET /api/config/health: failing and unverified enabled channels."""
    if not readable:
        return [dict(UNREADABLE)]
    out: list[dict] = []
    for channel in CHANNELS:
        block = cfg.get(channel) if isinstance(cfg, dict) else None
        if not isinstance(block, dict) or not block.get('enabled'):
            continue
        with _lock:
            rec = _records.get(channel)
        if rec is not None and rec['fp'] == fp_from_cfg(channel, block):
            if rec['ok']:
                continue
            out.append({'channel': channel, 'state': 'failing', 'reason': rec['reason'], 'at': rec['at']})
        else:
            out.append({'channel': channel, 'state': 'unverified', 'reason': '', 'at': 0})
    return out


def _reset_for_tests() -> None:
    with _lock:
        _records.clear()
