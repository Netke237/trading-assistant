"""POST /alerts/notifications/test must report a failed send as a JSON error,
never a bare 500 (the browser shows that as "Failed to fetch") and never "sent"
when nothing was sent."""
from __future__ import annotations

import smtplib

import pytest
from fastapi import HTTPException

import app.routers.chart_alerts as ca
import app.services.notifications.gmail as gmail_mod


def _call(**kw):
    import asyncio
    return asyncio.run(ca.test_notification(ca.NotificationTestRequest(**kw)))


@pytest.fixture(autouse=True)
def _no_saved_config(monkeypatch):
    monkeypatch.setattr(ca, '_load_notification_config', lambda: {})
    for k in ('BAMENDJOU_GMAIL_USER', 'BAMENDJOU_GMAIL_PASSWORD', 'BAMENDJOU_GMAIL_TO', 'BAMENDJOU_GMAIL_RECIPIENT'):
        monkeypatch.delenv(k, raising=False)


def test_gmail_bad_password_is_400_with_clear_detail(monkeypatch):
    async def boom(**kw):
        raise smtplib.SMTPAuthenticationError(535, b'nope')
    monkeypatch.setattr(gmail_mod, 'send_gmail', boom)
    with pytest.raises(HTTPException) as e:
        _call(channel='gmail', smtp_user='a@gmail.com', smtp_password='x')
    assert e.value.status_code == 400
    assert 'App Password' in e.value.detail


def test_gmail_not_configured_is_400_not_sent():
    with pytest.raises(HTTPException) as e:
        _call(channel='gmail')
    assert e.value.status_code == 400


def test_gmail_strips_spaces_and_uses_saved_config(monkeypatch):
    seen = {}
    async def ok(**kw):
        seen.update(kw)
        return True
    monkeypatch.setattr(gmail_mod, 'send_gmail', ok)
    monkeypatch.setattr(ca, '_load_notification_config',
                        lambda: {'gmail': {'smtp_user': 'u@gmail.com', 'smtp_password': 'abcd efgh', 'to': 't@x.com'}})
    assert _call(channel='gmail')['status'] == 'sent'
    assert seen['smtp_password'] == 'abcdefgh'
    assert seen['smtp_user'] == 'u@gmail.com' and seen['to'] == 't@x.com'


def test_gmail_login_offers_plain_only_so_535_is_not_masked(monkeypatch):
    """A rejected password must raise SMTPAuthenticationError, not the
    SMTPServerDisconnected smtplib produces when it falls back to AUTH LOGIN."""
    import asyncio

    class FakeSMTP:
        def __init__(self, *a, **k):
            self.esmtp_features = {}
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo(self):
            self.esmtp_features = {'auth': 'LOGIN PLAIN XOAUTH2'}
        def login(self, user, pw):
            assert self.esmtp_features['auth'] == 'PLAIN'
            raise smtplib.SMTPAuthenticationError(535, b'bad')

    monkeypatch.setattr(smtplib, 'SMTP_SSL', FakeSMTP)
    with pytest.raises(smtplib.SMTPAuthenticationError):
        asyncio.run(gmail_mod.send_gmail(to='a@b.c', subject='s', body='b', smtp_user='u', smtp_password='p'))
