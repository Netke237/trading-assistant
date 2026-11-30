"""T2-C: no stock auto-arm path exists, so no stock position can open without a grant.

Plan 2.3: ``ArmedStrategy`` is an options object and stays untouched; strategy watches are
notify-only. These are source-level greps, so a future stock arm path cannot appear silently.
"""
from __future__ import annotations

import dataclasses
import re
from pathlib import Path

from app.services import auto_trader

APP = Path(__file__).resolve().parents[1] / "app"
SOURCES = {p.relative_to(APP).as_posix(): p.read_text(encoding="utf-8") for p in APP.rglob("*.py")}


def test_armed_strategy_is_an_options_object():
    fields = {f.name: f for f in dataclasses.fields(auto_trader.ArmedStrategy)}
    assert "option_symbol" in fields
    assert fields["option_symbol"].default is dataclasses.MISSING          # required: no bare-stock arm
    assert "sec_type" not in fields and "cell_grant" not in fields


def test_only_the_manual_stock_route_builds_a_stock_broker_order():
    builders = sorted(p for p, text in SOURCES.items()
                      if re.search(r"sec_type\s*=\s*[\"']STK[\"']", text))
    assert builders == ["routers/broker.py"]


def test_auto_trade_and_watch_modules_never_reach_the_stock_send_path():
    pattern = re.compile(r"stock-order|place_stock_order|StockOrderRequest|sec_type\s*=\s*[\"']STK[\"']")
    for path in ("services/auto_trader.py", "routers/auto_trade.py", "services/auto_trade_booking.py",
                 "services/strategy_watch_evaluator.py", "services/strategy_watch_scheduler.py"):
        if path in SOURCES:
            assert not pattern.search(SOURCES[path]), path


def test_strategy_watch_modules_are_notify_only():
    forbidden = re.compile(r"BrokerOrder|place_order|broker_router|\.arm\(|ArmedStrategy|auto_trader")
    for path, text in SOURCES.items():
        if path.startswith("services/strategy_watch"):
            assert not forbidden.search(text), path


def test_only_the_broker_router_consults_the_stock_open_grant():
    users = sorted(p for p, text in SOURCES.items() if "require_stock_open_grant" in text)
    assert users == ["routers/broker.py", "services/cell_grant.py"]


def test_time_stop_alerts_do_not_consult_the_cell_gate():
    for path in ("services/alert_generator.py", "routers/alerts.py", "services/notifications/alert_notifier.py"):
        text = SOURCES[path]
        assert "cell_grant" not in text and "stock_cell_gate" not in text and "horizon_verdicts" not in text, path
