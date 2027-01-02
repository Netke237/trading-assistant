"""#937 parity, T1: the phone's card golden against the real readers, on the one
hand-written fixture the desktop and phone Jest tests also read
(tests/fixtures/ups_display_parity.json; plan
docs/search-profiles/redesign/P01-937-parity-plan.md).

Synthetic only: temp SQLite, fake notifications, no network, no broker. The
goldens are literals in the fixture, never built by calling the code under test.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import text

from app.routers import scan as scan_module
from app.schemas import ScanResult
from app.services import phone_order
from tests.test_producer_identity import env, persist, rows_snapshot  # noqa: F401  (env is a fixture)

FIXTURE = json.loads((Path(__file__).parent / "fixtures/ups_display_parity.json").read_text(encoding="utf-8"))
SCAN = FIXTURE["scan"]
NOW = datetime.fromisoformat(FIXTURE["now"])
SYMBOLS = ("UPS", "BRK.B", "MSFT")
ORIGINS = ("manual", "phone", "schedule")
MANUAL_URL = f"/api/scan-jobs/manual/options/{SCAN['scan_id']}"

# Keys a job or scheduled card may differ on from the manual one. A key may be
# added only with a line in the difference list saying why.
# "company": persisted_result, which writes the job and scheduled copies, stores
# every company name as unavailable, so those cards read None where the manual
# card reads the name.
ORIGIN_ONLY: tuple[str, ...] = ("company",)
NEVER_ORIGIN_ONLY = {"contract", "contractDetails", "stockScore", "contractScore", "finalStatus",
                     "status", "contractBlockedReason"}


@pytest.fixture(autouse=True)
def _desktop(monkeypatch):
    """The held desktop result is put back after each test."""
    monkeypatch.setattr(scan_module, "_last_result", scan_module._last_result)


def typed_scan(*, checked: bool = True) -> ScanResult:
    """The fixture scan, or the same saved before contracts were checked."""
    data = json.loads(json.dumps(SCAN))
    if not checked:
        del data["identity_checked"]
        for card in data["candidates"]:
            del card["contractIdentity"]
    return ScanResult.model_validate(data)


async def saved_run(env, monkeypatch, origin, result):
    """(card url prefix, run id) of `result` as `origin` holds it."""
    if origin == "manual":
        scan_module._last_result = result
        return MANUAL_URL, result.scan_id
    if origin == "schedule":
        # persist() reads the one successful scheduled row: drop an earlier one.
        async with env.factory() as db:
            await db.execute(text("DELETE FROM scheduled_scan_runs"))
            await db.commit()
    saved = await persist(env, monkeypatch, result, origin)
    # The runner stamped the real clock. Put the fixture's scan time back, so no
    # stale-run check depends on the day the test runs.
    table, column = ("scan_jobs", "finished_at") if origin == "phone" else ("scheduled_scan_runs", "fired_at")
    async with env.factory() as db:
        await db.execute(text(f"UPDATE {table} SET {column} = :t WHERE id = :i"),
                         {"t": "2026-12-16 15:00:00.000000", "i": saved.id})
        await db.commit()
    return saved.url, saved.id


async def shown(env, url, symbol) -> dict:
    response = await env.client.get(f"{url}/card/{symbol}")
    assert response.status_code == 200, response.text
    return response.json()


def assert_golden(card, golden, origin, symbol):
    """Key for key. On a job or scheduled card the ORIGIN_ONLY keys read None."""
    assert not NEVER_ORIGIN_ONLY & set(ORIGIN_ONLY)
    if origin != "manual":
        golden = {**golden, **dict.fromkeys(ORIGIN_ONLY)}
    assert card == golden, (origin, symbol)


def test_the_fixture_is_a_checked_options_result():
    result = ScanResult.model_validate(SCAN)
    assert result.identity_checked is True
    assert [c.symbol for c in result.candidates] == list(SYMBOLS)
    # Each identity belongs to its own card: only MSFT conflicts, on its expiry.
    assert {c.symbol: (c.contractIdentity.primary, list(c.contractIdentity.primaryParts))
            for c in result.candidates} == {
        "UPS": (None, []), "BRK.B": (None, []), "MSFT": ("conflict", ["expiry"])}
    for card in result.candidates:
        identity = card.contractIdentity
        assert len(identity.legs) == len(card.legs or []) == 0, card.symbol
        assert len(identity.alternatives) == len(card.alternatives) == 0, card.symbol
    # Calendar days from the scan date 2026-12-16, by hand:
    # UPS 15 + 31+28+31+30+31 + 18 = 184; BRK.B 15 + 29 = 44; MSFT 15 + 15 = 30.
    scanned = date(2026, 12, 16)
    for card, expiry, dte in zip(result.candidates, ("2027-06-18", "2027-01-29", "2027-01-15"), (184, 44, 30)):
        details = card.contractDetails
        assert (details.expiry, details.dte) == (expiry, dte), card.symbol
        assert (date.fromisoformat(expiry) - scanned).days == dte, card.symbol


@pytest.mark.parametrize("symbol", SYMBOLS)
async def test_the_manual_card_is_the_phone_golden(env, monkeypatch, symbol):
    url, _ = await saved_run(env, monkeypatch, "manual", typed_scan())
    response = await shown(env, url, symbol)
    assert response["card"] == FIXTURE["phone"]["checked"][symbol]
    assert FIXTURE["phone"]["identity_unverified"]["checked"] is False
    assert "identity_unverified" not in response


@pytest.mark.parametrize("origin", ["phone", "schedule"])
async def test_job_and_scheduled_cards_equal_the_manual_card(env, monkeypatch, origin):
    url, _ = await saved_run(env, monkeypatch, origin, typed_scan())
    for symbol in SYMBOLS:
        response = await shown(env, url, symbol)
        assert_golden(response["card"], FIXTURE["phone"]["checked"][symbol], origin, symbol)
        assert "identity_unverified" not in response, symbol


@pytest.mark.parametrize("origin", ORIGINS)
async def test_an_unchecked_scan_reads_unverified_on_every_origin(env, monkeypatch, origin):
    url, _ = await saved_run(env, monkeypatch, origin, typed_scan(checked=False))
    for symbol in SYMBOLS:
        response = await shown(env, url, symbol)
        assert_golden(response["card"], FIXTURE["phone"]["unchecked"][symbol], origin, symbol)
        assert response["identity_unverified"] is FIXTURE["phone"]["identity_unverified"]["unchecked"] is True


@pytest.mark.parametrize("origin", ORIGINS)
async def test_the_order_path_refuses_as_the_golden_says(env, monkeypatch, origin):
    for scan_kind, checked in (("checked", True), ("unchecked", False)):
        _, run_id = await saved_run(env, monkeypatch, origin, typed_scan(checked=checked))
        for symbol in SYMBOLS:
            want = FIXTURE["order"][scan_kind][symbol]
            async with env.factory() as db:
                try:
                    loaded = await phone_order.load_card(db, {"origin": origin, "id": run_id, "symbol": symbol})
                    got = phone_order.select_contract(loaded, "auto", now=NOW).option_symbol
                except phone_order.PhoneOrderRefused as refused:
                    got = {"code": refused.code, "message": refused.message}
            assert got == want, (scan_kind, symbol)


async def test_reading_the_cards_writes_nothing(env, monkeypatch):
    for checked in (True, False):
        for origin in ORIGINS:
            url, run_id = await saved_run(env, monkeypatch, origin, typed_scan(checked=checked))
            before = await rows_snapshot(env)
            for symbol in SYMBOLS:
                await shown(env, url, symbol)
                async with env.factory() as db:
                    try:
                        loaded = await phone_order.load_card(
                            db, {"origin": origin, "id": run_id, "symbol": symbol})
                        phone_order.select_contract(loaded, "auto", now=NOW)
                    except phone_order.PhoneOrderRefused:
                        pass
            assert await rows_snapshot(env) == before, (origin, checked)
