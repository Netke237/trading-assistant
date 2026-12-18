"""Replay frozen synthetic inputs through the existing Classic public seams."""
import asyncio
from dataclasses import asdict
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
from unittest.mock import patch
from uuid import UUID

FIXTURES = Path(__file__).with_name("cases.json").resolve()
ROOT = FIXTURES.parents[5]


def load_fixtures():
    return json.loads(FIXTURES.read_text())


def block_side_effects(event, args):
    # asyncio's local AF_UNIX socketpair is needed for loop wakeups.
    local_socket = event == "socket.__new__" and args[1] == socket.AF_UNIX
    if event.startswith("socket.") and not local_socket:
        raise PermissionError("External socket operation blocked")
    if event == "sqlite3.connect" and args[0] != ":memory:":
        raise PermissionError("Only in-memory SQLite is allowed")
    if event in {"subprocess.Popen", "os.system", "os.posix_spawn", "os.exec"}:
        raise PermissionError("Child processes are blocked")


def isolate_process():
    if sys.version_info[:2] != (3, 11):
        raise SystemExit("Use Python 3.11 for the fixed numerical baseline")
    os.environ.clear()
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "backend"))
    sys.addaudithook(block_side_effects)
    # Pydantic's application settings loader looks for .env relative to cwd.
    scratch = tempfile.TemporaryDirectory()
    os.chdir(scratch.name)
    os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
    return scratch


def daily_bars(recipe, as_of):
    closes = [recipe["start_close"] + i * recipe["initial_increment"]
              for i in range(recipe["initial_bars"])]
    closes += [recipe["gap_start_close"] + i * recipe["gap_increment"]
               for i in range(recipe["gap_bars"])]
    for stage in ("advance", "deterioration"):
        previous = closes[-1]
        closes += [previous + i * recipe[f"{stage}_increment"]
                   for i in range(1, recipe[f"{stage}_bars"] + 1)]
    # Consecutive synthetic dates are labels, not exchange sessions.
    return [
        dict(timestamp=(as_of - timedelta(days=len(closes) - i - 1)).isoformat(),
             open=close, close=close, high=close + recipe["half_range"],
             low=close - recipe["half_range"], volume=recipe["volume"])
        for i, close in enumerate(closes)
    ]


def mirror(bars, total):
    return [dict(bar, open=total - bar["open"], close=total - bar["close"],
                 high=total - bar["low"], low=total - bar["high"]) for bar in bars]


async def round_trip(request, result, clock):
    from app.models.scan_report import ScanReportBase
    from app.services import scan_reports
    from app.services.scan_report_lifecycle import persisted_result, project
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(ScanReportBase.metadata.create_all)
        with (patch.object(scan_reports, "datetime", clock),
              patch.object(scan_reports, "uuid4", return_value=UUID(int=1))):
            async with sessions() as session:
                envelope = await scan_reports.begin_run(
                    session, category="options", trigger="manual", inputs=project(request))
                await scan_reports.finish_run(
                    session, envelope["run_id"], status="complete",
                    result=persisted_result(result))
            async with sessions() as session:
                return await scan_reports.get_run(session, envelope["run_id"])
    finally:
        await engine.dispose()


def run(fixtures):
    from app.scoring import stock_scorer
    from app.scoring.spread_builder import build_bear_put
    from app.schemas import ContractDetails, ScanRequest

    sample = fixtures["synthetic"]
    as_of = datetime.fromisoformat(sample["timestamp"])
    request = ScanRequest.model_validate(sample["request"])
    bars = daily_bars(sample["daily"], as_of)
    bearish = mirror(bars, sample["mirror"]["price_axis_sum"])
    missing = sample["missing"]

    class FrozenDate(date):
        @classmethod
        def today(cls):
            return as_of.date()

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return as_of.astimezone(tz) if tz else as_of.replace(tzinfo=None)

    def evaluate(symbol, direction, candles, earnings, iv):
        with (patch.object(stock_scorer, "date", FrozenDate),
              patch.object(stock_scorer, "datetime", FrozenDateTime)):
            return stock_scorer.score_stock(
                symbol, direction, request.horizon, candles,
                earnings_date=date.fromisoformat(earnings) if earnings else None,
                iv_rank=iv, iv_basis=sample["iv_basis"] if iv is not None else "none",
                overrides=request.overrides,
            ).explanation

    positive = (sample["earnings_date"], sample["iv"])
    ups = evaluate(request.universe[0], request.direction, bars, *positive)
    bear = evaluate(sample["mirror"]["symbol"], "Bearish", bearish, *positive)
    contrary = evaluate(sample["mirror"]["symbol"], "Bullish", bearish, *positive)
    absent = evaluate(missing["symbol"], "Bullish", bars[-missing["bars"]:],
                      missing["earnings_date"], missing["iv"])
    contract = sample["contract"]
    dte = (date.fromisoformat(contract["expiry"]) - as_of.date()).days
    details = ContractDetails.model_validate({**contract, "dte": dte, "iv": sample["iv"]})
    spread = build_bear_put(**sample["bear_put"])

    return {
        "ups_synthetic": {"score": ups, "saved_report": asyncio.run(round_trip(
            request, {"timestamp": sample["timestamp"], "candidates": [{
                "symbol": ups["symbol"],
                "direction": ups["direction"],
                "stockScore": ups["score"],
                "stockConfidence": ups["status"],
                "stockExplanation": ups,
                "contract": contract["contract"],
                "contractDetails": details.model_dump(mode="json"),
            }]}, FrozenDateTime))},
        "bearish_mirror": bear,
        "contrary_bullish_on_bearish_bars": contrary,
        "missing": absent,
        "bear_put": asdict(spread),
    }


if __name__ == "__main__":
    with isolate_process():
        print(json.dumps(run(load_fixtures()), indent=2, sort_keys=True))
