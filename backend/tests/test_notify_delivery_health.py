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
T = {'enabled': True, 'bot_token': '123:TOKEN-SECRET', 'chat_id': 'CHAT-ID-SECRET'}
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
    assert 'CHAT-ID-SECRET' not in repr(ch.report(CFG, True)) and 'me@x.com' not in repr(ch.report(CFG, True))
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


def test_failed_settings_test_does_not_overwrite_existing_record(monkeypatch):
    import app.routers.chart_alerts as ca
    import app.services.notifications.gmail as gmail_mod
    import app.services.notifications.telegram as tg_mod
    from fastapi import HTTPException

    monkeypatch.setattr(ca, '_load_notification_config', lambda: CFG)

    async def gmail_boom(**kw):
        raise smtplib.SMTPAuthenticationError(535, b'bad')

    async def tg_boom(**kw):
        raise RuntimeError('boom')

    monkeypatch.setattr(gmail_mod, 'send_gmail', gmail_boom)
    monkeypatch.setattr(tg_mod, 'send_telegram', tg_boom)

    # Unverified stays unverified after failed test.
    with pytest.raises(HTTPException) as e:
        asyncio.run(ca.test_notification(ca.NotificationTestRequest(channel='gmail')))
    assert e.value.status_code == 400
    assert _by(ch.report(CFG, True))['gmail']['state'] == 'unverified'

    # Healthy stays healthy after failed test (both gmail and telegram).
    _send('gmail', monkeypatch, True)
    _send('telegram', monkeypatch, True)
    assert ch.report(CFG, True) == []
    with pytest.raises(HTTPException):
        asyncio.run(ca.test_notification(ca.NotificationTestRequest(channel='gmail')))
    with pytest.raises(HTTPException):
        asyncio.run(ca.test_notification(ca.NotificationTestRequest(channel='telegram')))
    assert ch.report(CFG, True) == []


def test_successful_matching_gmail_test_clears_unverified_and_failing(monkeypatch):
    import app.routers.chart_alerts as ca
    import app.services.notifications.gmail as gmail_mod

    monkeypatch.setattr(ca, '_load_notification_config', lambda: CFG)

    async def ok(**kw):
        return True

    monkeypatch.setattr(gmail_mod, 'send_gmail', ok)

    # Clears unverified.
    assert _by(ch.report(CFG, True))['gmail']['state'] == 'unverified'
    res = asyncio.run(ca.test_notification(ca.NotificationTestRequest(channel='gmail')))
    assert res == {'status': 'sent', 'channel': 'gmail'}
    assert 'gmail' not in _by(ch.report(CFG, True))

    # Clears failing.
    _send('gmail', monkeypatch, OSError('down'))
    assert _by(ch.report(CFG, True))['gmail']['state'] == 'failing'
    res = asyncio.run(ca.test_notification(ca.NotificationTestRequest(channel='gmail')))
    assert res == {'status': 'sent', 'channel': 'gmail'}
    assert 'gmail' not in _by(ch.report(CFG, True))


def test_successful_matching_telegram_test_clears_unverified(monkeypatch):
    import app.routers.chart_alerts as ca
    import app.services.notifications.telegram as tg_mod

    monkeypatch.setattr(ca, '_load_notification_config', lambda: CFG)

    async def ok(**kw):
        return True

    monkeypatch.setattr(tg_mod, 'send_telegram', ok)

    assert _by(ch.report(CFG, True))['telegram']['state'] == 'unverified'
    res = asyncio.run(ca.test_notification(ca.NotificationTestRequest(channel='telegram')))
    assert res == {'status': 'sent', 'channel': 'telegram'}
    assert 'telegram' not in _by(ch.report(CFG, True))


def test_successful_unsaved_creds_test_does_not_overwrite_saved_record(monkeypatch):
    import app.routers.chart_alerts as ca
    import app.services.notifications.gmail as gmail_mod
    import app.services.notifications.telegram as tg_mod

    monkeypatch.setattr(ca, '_load_notification_config', lambda: CFG)

    async def ok(**kw):
        return True

    monkeypatch.setattr(gmail_mod, 'send_gmail', ok)
    monkeypatch.setattr(tg_mod, 'send_telegram', ok)

    # Failing saved records must stay failing when testing different (unsaved) creds.
    _send('gmail', monkeypatch, OSError('down'))
    _send('telegram', monkeypatch, httpx.ConnectError('down'))
    assert _by(ch.report(CFG, True))['gmail']['state'] == 'failing'
    assert _by(ch.report(CFG, True))['telegram']['state'] == 'failing'

    assert asyncio.run(ca.test_notification(
        ca.NotificationTestRequest(channel='gmail', smtp_password='other-password')
    )) == {'status': 'sent', 'channel': 'gmail'}
    assert asyncio.run(ca.test_notification(
        ca.NotificationTestRequest(channel='telegram', chat_id='other-chat')
    )) == {'status': 'sent', 'channel': 'telegram'}

    r = _by(ch.report(CFG, True))
    assert r['gmail']['state'] == 'failing'
    assert r['telegram']['state'] == 'failing'

    # Healthy saved records must also stay healthy when testing different creds.
    _send('gmail', monkeypatch, True)
    _send('telegram', monkeypatch, True)
    assert asyncio.run(ca.test_notification(
        ca.NotificationTestRequest(channel='gmail', to='other@x.com')
    )) == {'status': 'sent', 'channel': 'gmail'}
    assert asyncio.run(ca.test_notification(
        ca.NotificationTestRequest(channel='telegram', bot_token='other:tok')
    )) == {'status': 'sent', 'channel': 'telegram'}
    assert ch.report(CFG, True) == []


def test_inflight_config_change_during_settings_test_does_not_verify_new_config(monkeypatch):
    import app.routers.chart_alerts as ca
    import app.services.notifications.gmail as gmail_mod

    current = {'cfg': CFG}
    new_cfg = {'gmail': {**G, 'smtp_password': 'rotated'}, 'telegram': T}
    monkeypatch.setattr(ca, '_load_notification_config', lambda: current['cfg'])

    async def ok_after_save(**kw):
        current['cfg'] = new_cfg
        ch.record('gmail', False, 'Gmail rejected the login', ch.fp_from_cfg('gmail', new_cfg['gmail']))
        return True

    monkeypatch.setattr(gmail_mod, 'send_gmail', ok_after_save)
    assert asyncio.run(ca.test_notification(ca.NotificationTestRequest(channel='gmail'))) == {
        'status': 'sent', 'channel': 'gmail'
    }
    e = _by(ch.report(new_cfg, True))['gmail']
    assert e['state'] == 'failing' and e['reason'] == 'Gmail rejected the login'
    assert _by(ch.report(CFG, True))['gmail']['state'] == 'unverified'


def test_gmail_spaced_app_password_matches_and_strips_spaces_on_send(monkeypatch):
    import app.routers.chart_alerts as ca
    import app.services.notifications.gmail as gmail_mod

    spaced_cfg = {'gmail': {**G, 'smtp_password': 'abcd efgh'}, 'telegram': T}
    assert ch.fp_from_cfg('gmail', spaced_cfg['gmail']) == ch.fp_from_send(
        'gmail', {'to': G['to'], 'smtp_user': G['smtp_user'], 'smtp_password': 'abcdefgh'}
    )

    monkeypatch.setattr(ca, '_load_notification_config', lambda: spaced_cfg)
    real_send_gmail = gmail_mod.send_gmail

    async def ok(**kw):
        return True

    monkeypatch.setattr(gmail_mod, 'send_gmail', ok)
    assert asyncio.run(ca.test_notification(ca.NotificationTestRequest(channel='gmail'))) == {
        'status': 'sent', 'channel': 'gmail'
    }
    assert 'gmail' not in _by(ch.report(spaced_cfg, True))

    # Real send_gmail must strip spaces before SMTP login.
    seen = {}

    class FakeSMTP:
        def __init__(self, *a, **k):
            self.esmtp_features = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def ehlo(self):
            self.esmtp_features = {'auth': 'PLAIN'}

        def login(self, user, pw):
            seen['user'] = user
            seen['pw'] = pw

        def send_message(self, msg):
            seen['sent'] = True

    monkeypatch.setattr(smtplib, 'SMTP_SSL', FakeSMTP)
    assert asyncio.run(real_send_gmail(
        to='me@x.com', subject='s', body='b',
        smtp_user='u@gmail.com', smtp_password='abcd efgh',
    )) is True
    assert seen['pw'] == 'abcdefgh'


def test_env_fallback_for_to_and_chat_id_matches_test_fp_and_dispatch(monkeypatch):
    import json
    from unittest.mock import AsyncMock
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    import app.routers.chart_alerts as ca
    import app.services.notifications.gmail as gmail_mod
    import app.services.notifications.telegram as tg_mod
    from app.database import Base
    from app.models.alert import AlertRuleModel

    monkeypatch.setenv('BAMENDJOU_GMAIL_TO', 'env@x.com')
    monkeypatch.setenv('BAMENDJOU_TELEGRAM_CHAT_ID', '777')
    cfg = {
        'gmail': {'enabled': True, 'to': '', 'smtp_user': 'u@gmail.com', 'smtp_password': 'pw'},
        'telegram': {'enabled': True, 'bot_token': '123:tok', 'chat_id': ''},
    }

    assert ch.fp_from_send('gmail', {'smtp_user': 'u@gmail.com', 'smtp_password': 'pw', 'to': ''}) == \
        ch.fp_from_cfg('gmail', cfg['gmail'])
    assert ch.fp_from_send('telegram', {'bot_token': '123:tok', 'chat_id': ''}) == \
        ch.fp_from_cfg('telegram', cfg['telegram'])

    monkeypatch.setattr(ca, '_load_notification_config', lambda: cfg)
    seen_gmail = {}
    seen_tg = {}

    async def ok_gmail(**kw):
        seen_gmail.update(kw)
        return True

    async def ok_tg(**kw):
        seen_tg.update(kw)
        return True

    monkeypatch.setattr(gmail_mod, 'send_gmail', ok_gmail)
    monkeypatch.setattr(tg_mod, 'send_telegram', ok_tg)

    assert asyncio.run(ca.test_notification(ca.NotificationTestRequest(channel='gmail'))) == {
        'status': 'sent', 'channel': 'gmail'
    }
    assert seen_gmail['to'] == 'env@x.com'
    assert 'gmail' not in _by(ch.report(cfg, True))

    assert asyncio.run(ca.test_notification(ca.NotificationTestRequest(channel='telegram'))) == {
        'status': 'sent', 'channel': 'telegram'
    }
    assert seen_tg['chat_id'] == '777'
    assert 'telegram' not in _by(ch.report(cfg, True))

    # All three direct _dispatch call sites in chart_alerts.py must pass env fallbacks.
    dispatched: list[tuple[str, dict]] = []

    async def fake_dispatch(channel, **kw):
        dispatched.append((channel, kw))
        return True

    monkeypatch.setattr(ca, '_dispatch', fake_dispatch)

    async def run_three_dispatch_sites():
        engine = create_async_engine('sqlite+aiosqlite:///:memory:', connect_args={'check_same_thread': False})
        try:
            Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            monkeypatch.setattr(ca, 'AsyncSessionLocal', Session)

            # 1) create_history_entry
            async with Session() as db:
                db.add(AlertRuleModel(
                    id='r-std', user_id='default', name='Std', symbol='AAPL', interval='15min',
                    enabled=True, rule_json=json.dumps({
                        'logic': 'AND', 'conditions': [{'kind': 'price', 'operator': '>', 'value': 100}],
                    }),
                    cooldown_minutes=0, expiry_date=None,
                    created_at='2024-01-01T00:00:00Z', last_triggered_at=None, condition_state='{}',
                ))
                db.add(AlertRuleModel(
                    id='r-comp', user_id='default', name='Comp', symbol='AAPL', interval='15min',
                    enabled=True, rule_json=json.dumps({
                        '__type': 'composite', 'primary': {'model': 'any'}, 'min_confirmations': 1,
                        'confirmations': [{'type': 'structure', 'signal_kind': 'BOS', 'direction': 'Bullish'}],
                    }),
                    cooldown_minutes=0, expiry_date=None,
                    created_at='2024-01-01T00:00:00Z', last_triggered_at=None, condition_state='{}',
                ))
                await db.commit()
                await ca.create_history_entry(ca.AlertHistoryCreate(
                    rule_id='r-std', symbol='AAPL', interval='15min',
                    triggered_at='2026-12-21T12:00:00Z', candle={'close': 150},
                    trigger_values={'close': 150}, reason='Price > 100',
                ), db=db)

            # 2) WS standard rule + 3) WS composite rule
            monkeypatch.setattr(ca, 'get_bars', AsyncMock(return_value=[]))
            candle = {'time': 1700000000, 'open': 140, 'high': 155, 'low': 139, 'close': 150, 'volume': 1000}
            sigs = [{'kind': 'BOS', 'direction': 'bullish', 'time': 1700000000, 'confidence': 80}]
            await ca.evaluate_and_notify_for_symbol('AAPL', '15min', candle, [candle], sigs, as_of=1700001000)
        finally:
            await engine.dispose()

    asyncio.run(run_three_dispatch_sites())
    gmail_calls = [kw for c, kw in dispatched if c == 'gmail']
    tg_calls = [kw for c, kw in dispatched if c == 'telegram']
    assert len(gmail_calls) == 3, f'expected 3 gmail dispatches, got {len(gmail_calls)}'
    assert len(tg_calls) == 3, f'expected 3 telegram dispatches, got {len(tg_calls)}'
    assert all(kw['to'] == 'env@x.com' for kw in gmail_calls)
    assert all(kw['chat_id'] == '777' for kw in tg_calls)


def test_gmail_test_without_to_or_env_falls_back_to_user_and_does_not_verify(monkeypatch):
    import app.routers.chart_alerts as ca
    import app.services.notifications.gmail as gmail_mod

    cfg = {'gmail': {'enabled': True, 'to': '', 'smtp_user': 'u@gmail.com', 'smtp_password': 'pw'}}
    monkeypatch.setattr(ca, '_load_notification_config', lambda: cfg)
    seen = {}

    async def ok(**kw):
        seen.update(kw)
        return True

    monkeypatch.setattr(gmail_mod, 'send_gmail', ok)
    assert asyncio.run(ca.test_notification(ca.NotificationTestRequest(channel='gmail'))) == {
        'status': 'sent', 'channel': 'gmail'
    }
    assert seen['to'] == 'u@gmail.com'
    assert _by(ch.report(cfg, True))['gmail']['state'] == 'unverified'
