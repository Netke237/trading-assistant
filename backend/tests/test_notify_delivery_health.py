"""NOTIFY-DELIVERY-HEALTH: a failing/unverified alert channel must show in GET /api/config/health.
Plan: docs/superpowers/plans/2026-11-30-notify-delivery-health-plan-v2.md."""
from __future__ import annotations

import asyncio
import logging
import smtplib

import httpx
import pytest

from app.services.notifications import channel_health as ch
from app.services.notifications import dispatch as dp

G = {'enabled': True, 'to': 'me@x.com', 'smtp_user': 'u@gmail.com', 'smtp_password': 'pw-SECRET'}
T = {'enabled': True, 'bot_token': '123:TOKEN-SECRET', 'chat_id': '999'}
CFG = {'gmail': G, 'telegram': T}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    ch._reset_for_tests()
    for k in ('BAMENDJOU_GMAIL_USER', 'BAMENDJOU_GMAIL_PASSWORD', 'BAMENDJOU_GMAIL_TO',
              'BAMENDJOU_TELEGRAM_BOT_TOKEN', 'BAMENDJOU_TELEGRAM_CHAT_ID'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(dp, 'log_sent', lambda *a, **k: None)
    yield
    ch._reset_for_tests()


def _by(report):
    return {e['channel']: e for e in report}


def _gmail_kwargs(cfg=CFG):
    g = cfg['gmail']
    return dict(to=g['to'], subject='s', body='b', smtp_user=g['smtp_user'], smtp_password=g['smtp_password'])


def _tg_kwargs(cfg=CFG):
    t = cfg['telegram']
    return dict(bot_token=t['bot_token'], chat_id=t['chat_id'], text='x')


def _send(channel, monkeypatch, outcome, cfg=CFG):
    async def fake(**kw):
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome
    monkeypatch.setattr(dp, 'send_gmail' if channel == 'gmail' else 'send_telegram', fake)
    kw = _gmail_kwargs(cfg) if channel == 'gmail' else _tg_kwargs(cfg)
    return asyncio.run(dp._safe_notify(channel, _subject='s', **kw))


def test_enabled_channel_without_observation_is_unverified():
    r = _by(ch.report(CFG, True))
    assert r['gmail']['state'] == 'unverified' and r['telegram']['state'] == 'unverified'
    assert r['gmail']['at'] == 0


def test_disabled_channel_not_reported():
    cfg = {'gmail': {**G, 'enabled': False}, 'telegram': T}
    assert set(_by(ch.report(cfg, True))) == {'telegram'}


def test_missing_or_null_blocks_not_reported():
    assert ch.report({}, True) == []
    assert ch.report({'gmail': None}, True) == []


def test_unreadable_config_is_fail_loud():
    r = ch.report({}, False)
    assert r == [{'channel': '', 'state': 'unreadable', 'reason': 'Delivery status could not be read', 'at': 0}]


def test_auth_failure_shows_failing_with_fixed_reason(monkeypatch):
    assert _send('gmail', monkeypatch, smtplib.SMTPAuthenticationError(535, b'bad pw-SECRET')) is False
    e = _by(ch.report(CFG, True))['gmail']
    assert e['state'] == 'failing' and e['reason'] == 'Gmail rejected the login' and e['at'] > 0


def test_success_clears_failure_and_nothing_shown(monkeypatch):
    _send('gmail', monkeypatch, OSError('down'))
    assert _by(ch.report(CFG, True))['gmail']['state'] == 'failing'
    assert _send('gmail', monkeypatch, True) is True
    assert 'gmail' not in _by(ch.report(CFG, True))


def test_success_then_failure_shows_failing(monkeypatch):
    _send('telegram', monkeypatch, True)
    assert 'telegram' not in _by(ch.report(CFG, True))
    _send('telegram', monkeypatch, httpx.ConnectError('x'))
    assert _by(ch.report(CFG, True))['telegram']['reason'] == 'Telegram could not be reached'


def test_send_returning_false_is_not_configured(monkeypatch):
    _send('gmail', monkeypatch, False)
    assert _by(ch.report(CFG, True))['gmail']['reason'] == 'Gmail is not configured'


@pytest.mark.parametrize('status,reason', [
    (401, 'Telegram rejected the bot token or chat id'),
    (404, 'Telegram rejected the bot token or chat id'),
    (500, 'Telegram returned an error'),
])
def test_telegram_http_status_reasons(status, reason):
    req = httpx.Request('POST', 'https://api.telegram.org/bot123:TOKEN-SECRET/sendMessage')
    exc = httpx.HTTPStatusError('boom', request=req, response=httpx.Response(status, request=req))
    assert ch.reason_for('telegram', exc) == reason


def test_other_errors_have_generic_fixed_reason():
    assert ch.reason_for('gmail', ValueError('pw-SECRET')) == 'Gmail send failed'
    assert ch.reason_for('gmail', smtplib.SMTPException('x')) == 'Gmail could not reach the mail server'


def test_no_secret_in_payload_or_failure_log(monkeypatch, caplog):
    req = httpx.Request('POST', 'https://api.telegram.org/bot123:TOKEN-SECRET/sendMessage')
    exc = httpx.HTTPStatusError('Client error for url https://api.telegram.org/bot123:TOKEN-SECRET/sendMessage',
                                request=req, response=httpx.Response(401, request=req))
    with caplog.at_level(logging.DEBUG):
        _send('telegram', monkeypatch, exc)
        _send('gmail', monkeypatch, smtplib.SMTPAuthenticationError(535, b'pw-SECRET'))
    blob = repr(ch.report(CFG, True)) + caplog.text
    assert 'TOKEN-SECRET' not in blob and 'pw-SECRET' not in blob
    assert '999' not in repr(ch.report(CFG, True)) and 'me@x.com' not in repr(ch.report(CFG, True))
    assert all(r.exc_info is None for r in caplog.records if 'Alert notification failed' in r.getMessage())


@pytest.mark.parametrize('field,value', [('smtp_password', 'new'), ('to', 'other@x.com'), ('smtp_user', 'v@x.com')])
def test_changed_gmail_credentials_make_old_record_unverified(monkeypatch, field, value):
    _send('gmail', monkeypatch, True)
    assert 'gmail' not in _by(ch.report(CFG, True))
    new = {**CFG, 'gmail': {**G, field: value}}
    assert _by(ch.report(new, True))['gmail']['state'] == 'unverified'


def test_changed_failing_credentials_become_unverified_not_hidden(monkeypatch):
    _send('gmail', monkeypatch, OSError())
    new = {**CFG, 'gmail': {**G, 'smtp_password': 'fixed'}}
    assert _by(ch.report(new, True))['gmail']['state'] == 'unverified'


def test_changed_telegram_credentials_make_old_record_unverified(monkeypatch):
    _send('telegram', monkeypatch, True)
    for k, v in (('bot_token', 'new'), ('chat_id', '1')):
        assert _by(ch.report({**CFG, 'telegram': {**T, k: v}}, True))['telegram']['state'] == 'unverified'


def test_send_in_flight_during_config_change_is_ignored(monkeypatch):
    """Old-config send finishing after the config changed must not describe the new config."""
    _send('gmail', monkeypatch, True, cfg=CFG)  # send used the OLD creds
    new = {**CFG, 'gmail': {**G, 'smtp_password': 'changed'}}
    assert _by(ch.report(new, True))['gmail']['state'] == 'unverified'


def test_same_credentials_keep_record_across_disable_enable(monkeypatch):
    _send('gmail', monkeypatch, OSError())
    off = {**CFG, 'gmail': {**G, 'enabled': False}}
    assert 'gmail' not in _by(ch.report(off, True))
    assert _by(ch.report(CFG, True))['gmail']['state'] == 'failing'


def test_env_fallback_fingerprints_agree(monkeypatch):
    monkeypatch.setenv('BAMENDJOU_GMAIL_PASSWORD', 'envpw')
    monkeypatch.setenv('BAMENDJOU_TELEGRAM_BOT_TOKEN', 'envtok')
    cfg = {'gmail': {'enabled': True, 'to': 'a@x.com', 'smtp_user': 'u'},
           'telegram': {'enabled': True, 'chat_id': '5'}}
    kw_g = dict(to='a@x.com', smtp_user='u', smtp_password='')
    kw_t = dict(bot_token='', chat_id='5')
    assert ch.fp_from_send('gmail', kw_g) == ch.fp_from_cfg('gmail', cfg['gmail'])
    assert ch.fp_from_send('telegram', kw_t) == ch.fp_from_cfg('telegram', cfg['telegram'])
    before = ch.fp_from_cfg('gmail', cfg['gmail'])
    monkeypatch.setenv('BAMENDJOU_GMAIL_PASSWORD', 'rotated')
    assert ch.fp_from_cfg('gmail', cfg['gmail']) != before  # env is read at call time


def test_report_never_raises_on_odd_config():
    assert ch.report({'gmail': {'enabled': True, 'chat_id': 5, 'smtp_password': ['x']}}, True)[0]['channel'] == 'gmail'


def test_fingerprint_never_in_payload(monkeypatch):
    _send('gmail', monkeypatch, True)
    fp = ch.fp_from_cfg('gmail', G)
    assert fp not in repr(ch.report({**CFG, 'gmail': {**G, 'to': 'z@x.com'}}, True))


# ── route ────────────────────────────────────────────────────────────────────

def test_health_route_includes_delivery_and_keeps_ok(monkeypatch):
    from app.routers import config as cr
    monkeypatch.setattr(cr, 'read_notification_config', lambda: (CFG, True))
    out = cr.get_config_health()
    assert 'ok' in out and isinstance(out['delivery'], list)
    assert {e['channel'] for e in out['delivery']} == {'gmail', 'telegram'}


def test_health_route_never_500_when_delivery_step_raises(monkeypatch):
    from app.routers import config as cr
    def boom():
        raise RuntimeError('pw-SECRET')
    monkeypatch.setattr(cr, 'read_notification_config', boom)
    out = cr.get_config_health()
    assert out['delivery'] == [{'channel': '', 'state': 'unreadable',
                                'reason': 'Delivery status could not be read', 'at': 0}]
    assert 'pw-SECRET' not in repr(out)


def test_test_endpoint_records_nothing(monkeypatch):
    import app.routers.chart_alerts as ca
    import app.services.notifications.gmail as gmail_mod
    monkeypatch.setattr(ca, '_load_notification_config', lambda: {})
    async def boom(**kw):
        raise smtplib.SMTPAuthenticationError(535, b'x')
    monkeypatch.setattr(gmail_mod, 'send_gmail', boom)
    with pytest.raises(Exception):
        asyncio.run(ca.test_notification(ca.NotificationTestRequest(channel='gmail', smtp_user='a', smtp_password='b')))
    assert _by(ch.report(CFG, True))['gmail']['state'] == 'unverified'
