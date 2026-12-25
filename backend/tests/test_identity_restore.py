"""#936 restore: the serialized "checked" stamp, the restored desktop scan, the
phone's manual run and the unverified state of runs saved before the check
(plan docs/search-profiles/redesign/P01-936-restore-plan.md, tests 1-9).

Synthetic only: the producer fixtures of test_producer_identity.py (fake chain,
temp SQLite), the real scan-jobs router and the real order-path loader.
"""
from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select, text

from app.models.scan_session import ScanSession
from app.routers import scan as scan_module
from app.routers.tradecards import get_tradecards
from app.schemas import SCAN_RESULT_SCHEMA_VERSION, ScanResult
from app.services import linked_reads, phone_order
from app.services import scan_report_lifecycle as lifecycle
from tests.conftest import _TestSession
from tests.identity_stamp import stamped
from tests.test_producer_identity import (  # noqa: F401  (env is a fixture)
    EXP, EXP_2, LABEL, SENTINEL_EXPIRY, SENTINEL_ID, broken_primary, broken_runner_up, brk_chains,
    card_of, choose, env, first_leg_qty_true, persist, produce, rows_snapshot, ups_chain,
)

UNCHECKED = ("This scan was saved before contracts were checked, so its contracts cannot be "
             "verified. Run a new scan to trade.")
UNCHECKED_FIX = "Run a new scan: only checked contracts can be ordered."
REPLACED = ("This scan's saved report was replaced by a newer scan, so its contracts cannot be "
            "verified. Use the newest run.")
REPLACED_FIX = "Open the card from the newest run: only its contracts can be checked."
ALT_LABEL = f"UPS|115|{EXP}|C"
MANUAL_URL = "/api/scan-jobs/manual/options"


@pytest.fixture(autouse=True)
def _desktop(monkeypatch):
    """The held desktop result and the DB restore_from_db reads."""
    monkeypatch.setattr(scan_module, "AsyncSessionLocal", _TestSession)
    for name in ("_last_result", "_last_request", "_last_status", "_last_updated_at"):
        monkeypatch.setattr(scan_module, name, getattr(scan_module, name))


def no_runner_up_expiry():
    chains = {"UPS": ups_chain()}
    del chains["UPS"][2]["expiry"]
    return chains


async def stored_blob() -> str:
    async with _TestSession() as db:
        return (await db.execute(select(ScanSession).where(ScanSession.id == "current"))
                ).scalar_one().last_result_json


async def write_blob(blob: str) -> None:
    async with _TestSession() as db:
        await db.execute(text("UPDATE scan_sessions SET last_result_json = :b WHERE id = 'current'"),
                         {"b": blob})
        await db.commit()


def without_identity(blob: str) -> str:
    data = json.loads(blob)
    data.pop("identity_checked")
    for card in data["candidates"]:
        card.pop("contractIdentity")
    return json.dumps(data)


async def restart() -> None:
    scan_module._last_result = None
    await scan_module.restore_from_db()


async def manual_card(env, symbol="UPS"):
    listed = (await env.client.get(MANUAL_URL)).json()
    card = await env.client.get(f"{MANUAL_URL}/{listed['id']}/card/{symbol}")
    assert card.status_code == 200, card.text
    return listed, card.json()


async def manual_choice(env, scan_id, choice="auto"):
    return await choose(env, "manual", scan_id, choice)


# ── 1. the producer stamp ────────────────────────────────────────────────────

def test_a_coherent_run_carries_the_stamp_and_clear_identities(client):
    result, desktop = produce(client, {"UPS": ups_chain()})
    card = card_of(result)
    assert result.identity_checked is True
    clear = {"primary": None, "legs": [], "primaryParts": [],
             "alternatives": [{"summary": None, "legs": [], "summaryParts": []},
                              {"summary": None, "legs": [], "summaryParts": []}]}
    assert card.contractIdentity.model_dump() == clear
    assert desktop["identity_checked"] is True
    assert desktop["candidates"][0]["contractIdentity"] == clear
    last = client.get("/api/scan/last").json()
    assert last["identity_checked"] is True and last["candidates"][0]["contractIdentity"] == clear


def test_the_reasons_are_serialized_at_their_positions(client):
    result, desktop = produce(client, broken_primary(right="P"))
    assert desktop["candidates"][0]["contractIdentity"]["primary"] == "conflict"
    result, desktop = produce(client, no_runner_up_expiry())
    identity = desktop["candidates"][0]["contractIdentity"]
    assert identity["primary"] is None
    assert [a["summary"] for a in identity["alternatives"]] == [None, "missing"]


def test_a_spread_run_has_one_identity_entry_per_leg(client):
    result, _ = produce(client, {"BRK.B": brk_chains()}, direction="Bearish", price=23.0)
    card = card_of(result, "BRK.B")
    assert len(card.contractIdentity.legs) == len(card.legs) == 2
    assert [len(a.legs) for a in card.contractIdentity.alternatives] == [
        len(a.legs or []) for a in card.alternatives]


def test_a_typed_result_built_directly_is_unchecked():
    built = ScanResult(scan_id="x", timestamp="2026-12-22T00:00:00Z", candidates=[], rejected=[])
    assert built.identity_checked is False


def test_only_the_producer_core_writes_the_stamp():
    """No code path other than _execute_scan_core assigns True. The one other
    write is persisted_result copying an existing True stamp onto its dict."""
    app_dir = Path(scan_module.__file__).parents[1]
    writers = []
    for path in app_dir.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        owner = {}
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for node in ast.walk(fn):
                    owner[node] = fn.name
        for node in ast.walk(tree):
            hit = False
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(getattr(node, "value", None), ast.Constant) \
                    and node.value.value is True:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    hit |= isinstance(t, ast.Attribute) and t.attr == "identity_checked"
                    hit |= (isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant)
                            and t.slice.value == "identity_checked")
            elif isinstance(node, ast.keyword) and node.arg == "identity_checked":
                hit = not (isinstance(node.value, ast.Constant) and node.value.value is False)
            elif isinstance(node, ast.Dict):
                hit = any(isinstance(k, ast.Constant) and k.value == "identity_checked" for k in node.keys)
            if hit:
                writers.append((path.name, owner.get(node)))
    assert sorted(writers) == [("scan.py", "_execute_scan_core"),
                               ("scan_report_lifecycle.py", "persisted_result")]


# ── 2. the desktop saved scan ────────────────────────────────────────────────

async def test_the_stamp_and_verdicts_survive_a_restart(client, env):
    result, desktop = await asyncio.to_thread(produce, client, no_runner_up_expiry())
    await restart()
    last = (await asyncio.to_thread(client.get, "/api/scan/last")).json()
    assert last["identity_checked"] is True
    want = [c["contractIdentity"] for c in desktop["candidates"]]
    assert [c["contractIdentity"] for c in last["candidates"]] == want
    assert want[0]["alternatives"][1]["summary"] == "missing"
    async with _TestSession() as db:
        cards = await get_tradecards(db)
    assert [c.contractIdentity.model_dump() for c in cards] == want


async def test_a_blob_saved_before_the_stamp_is_served_unverified(client, env):
    await asyncio.to_thread(produce, client, {"UPS": ups_chain()})
    await write_blob(without_identity(await stored_blob()))
    await restart()
    last = (await asyncio.to_thread(client.get, "/api/scan/last")).json()
    assert last["identity_checked"] is False
    assert [c["contractIdentity"] for c in last["candidates"]] == [None]
    assert last["candidates"][0]["contract"] == LABEL
    async with _TestSession() as db:
        assert [c.contractIdentity for c in await get_tradecards(db)] == [None]


async def test_a_blob_below_the_schema_version_is_still_refused(client, env):
    await asyncio.to_thread(produce, client, {"UPS": ups_chain()})
    old = json.loads(await stored_blob())
    old["schema_version"] = SCAN_RESULT_SCHEMA_VERSION - 1
    await write_blob(json.dumps(old))
    await restart()
    assert scan_module._last_result is None
    async with _TestSession() as db:
        assert await get_tradecards(db) == []


# ── 3, 4. the phone's manual run, fresh and after a restart ──────────────────

@pytest.fixture(params=["fresh", "restarted"])
def held(request, client):
    """A producer run held in memory, or the same after restore_from_db."""
    async def run(chains, **kw):
        result, _ = await asyncio.to_thread(produce, client, chains, **kw)
        if request.param == "restarted":
            await restart()
            assert scan_module._last_result is not result
        return result
    return run


async def test_manual_refuses_a_conflicting_primary(env, held):
    result = await held(broken_primary(right="P"))
    before = await rows_snapshot(env), await stored_blob()
    listed, shown = await manual_card(env)
    assert shown["card"]["contract"] is None and shown["card"]["contractDetails"]["expiry"] is None
    assert shown["card"]["contractDetails"]["strike"] is None
    assert "identity_unverified" not in shown and "identity_unverified" not in listed
    detail = (await env.client.get(MANUAL_URL)).json()
    assert detail["candidates"][0]["order_hint"]["code"] == "no_contract"
    assert await manual_choice(env, result.scan_id) == "no_contract"
    assert await manual_choice(env, result.scan_id, 0) == ALT_LABEL
    assert (await rows_snapshot(env), await stored_blob()) == before


async def test_manual_refuses_only_the_refused_alternative(env, held):
    result = await held(no_runner_up_expiry())
    _, shown = await manual_card(env)
    assert shown["card"]["contract"] == LABEL
    assert [a["strike"] for a in shown["card"]["alternatives"]] == [115, None]
    assert await manual_choice(env, result.scan_id, 1) == "no_contract"
    assert await manual_choice(env, result.scan_id, 0) == ALT_LABEL
    assert await manual_choice(env, result.scan_id) == LABEL


async def test_manual_orders_a_coherent_run_as_before(env, held):
    result = await held({"UPS": ups_chain()})
    listed, shown = await manual_card(env)
    assert shown["card"]["contract"] == LABEL and "identity_unverified" not in shown
    detail = (await env.client.get(MANUAL_URL)).json()
    assert detail["candidates"][0]["order_hint"]["state"] == "open_card"
    assert await manual_choice(env, result.scan_id) == LABEL
    assert await manual_choice(env, result.scan_id, 1) == f"UPS|120|{EXP_2}|C"
    async with env.factory() as db:
        loaded = await phone_order.load_card(db, {"origin": "manual", "id": result.scan_id, "symbol": "UPS"})
    assert "contractIdentity" not in loaded.card


async def test_manual_blanks_every_leg_of_a_refused_spread(env, held):
    await held({"BRK.B": brk_chains()}, direction="Bearish", price=23.0,
               extra=(patch("app.routers.scan.build_bear_call", first_leg_qty_true),))
    card = card_of(scan_module._last_result, "BRK.B")
    assert card.contractIdentity.legs == ["malformed", None], card.contractIdentity
    _, shown = await manual_card(env, "BRK.B")
    view = shown["card"]
    assert view["spreadType"] == "bear_call" and view["contract"] is None
    for leg in view["legs"]:
        assert (leg["strike"], leg["expiry"], leg["right"]) == (None, None, None)


async def test_a_pre_stamp_blob_is_shown_but_never_ordered(client, env):
    result, _ = await asyncio.to_thread(produce, client, {"UPS": ups_chain()})
    await write_blob(without_identity(await stored_blob()))
    await restart()
    before = await rows_snapshot(env), await stored_blob()
    summaries = (await env.client.get("/api/scan-jobs/manual")).json()
    assert summaries["options"]["identity_unverified"] is True
    listed, shown = await manual_card(env)
    assert listed["identity_unverified"] is True and shown["identity_unverified"] is True
    assert shown["card"]["contract"] == LABEL
    detail = (await env.client.get(MANUAL_URL)).json()
    assert detail["candidates"][0]["order_hint"] == {
        "state": "blocked", "code": "identity_unverified",
        "text": "blocked: " + UNCHECKED[0].lower() + UNCHECKED[1:]}
    ref = {"origin": "manual", "id": result.scan_id, "symbol": "UPS"}
    async with env.factory() as db:
        with pytest.raises(phone_order.PhoneOrderRefused) as refused:
            await phone_order.load_card(db, ref)
        assert (refused.value.code, refused.value.message) == ("identity_unverified", UNCHECKED)
        checked = await phone_order.check_order(db, ref)
    assert checked["reasons"] == [{"code": "identity_unverified", "message": UNCHECKED,
                                   "fix": UNCHECKED_FIX}]
    assert (await rows_snapshot(env), await stored_blob()) == before


# ── 5. a checked result with a missing or short identity fails closed ────────

async def test_manual_fails_closed_per_card(client, env):
    result, _ = await asyncio.to_thread(produce, client,
                                        {s: ups_chain(s) for s in ("UPS", "MSFT", "AAPL")})
    card_of(result, "UPS").contractIdentity = None
    card_of(result, "MSFT").contractIdentity.alternatives.pop()
    for symbol in ("UPS", "MSFT"):
        _, shown = await manual_card(env, symbol)
        assert shown["card"]["contract"] is None, symbol
        assert shown["card"]["contractDetails"]["strike"] is None
        assert [a["strike"] for a in shown["card"]["alternatives"]] == [None, None]
    _, shown = await manual_card(env, "AAPL")
    assert shown["card"]["contract"] == f"AAPL|110.125|{EXP}|C"
    assert [a["strike"] for a in shown["card"]["alternatives"]] == [115, 120]


async def test_manual_fails_closed_on_a_short_leg_list(client, env):
    result, _ = await asyncio.to_thread(produce, client, {"BRK.B": brk_chains()},
                                        direction="Bearish", price=23.0)
    card_of(result, "BRK.B").contractIdentity.legs.pop()
    _, shown = await manual_card(env, "BRK.B")
    assert shown["card"]["contract"] is None
    assert all(leg["strike"] is None for leg in shown["card"]["legs"])


# ── 6. job and scheduled copies ──────────────────────────────────────────────

async def edit_row(env, origin, rid, fn):
    table = "scan_jobs" if origin == "phone" else "scheduled_scan_runs"
    async with env.factory() as db:
        raw = (await db.execute(text(f"SELECT result_json FROM {table} WHERE id = :i"),
                                {"i": rid})).scalar_one()
        data = json.loads(raw)
        fn(data)
        await db.execute(text(f"UPDATE {table} SET result_json = :r WHERE id = :i"),
                         {"r": json.dumps(data), "i": rid})
        await db.commit()


async def assert_unverified_unchecked(env, origin, saved):
    before = await rows_snapshot(env)
    shown = (await env.client.get(saved.url + "/card/UPS")).json()
    assert shown["identity_unverified"] is True and shown["card"]["contract"] == LABEL
    detail = (await env.client.get(saved.url)).json()
    assert detail["identity_unverified"] is True
    assert detail["candidates"][0]["order_hint"]["text"] == "blocked: " + UNCHECKED[0].lower() + UNCHECKED[1:]
    ref = {"origin": origin, "id": saved.id, "symbol": "UPS"}
    async with env.factory() as db:
        with pytest.raises(phone_order.PhoneOrderRefused) as refused:
            await phone_order.load_card(db, ref)
    assert refused.value.message == UNCHECKED
    assert await rows_snapshot(env) == before


async def test_stored_copies_carry_the_stamp_and_no_identity_block(client, env, monkeypatch):
    result, _ = await asyncio.to_thread(produce, client, broken_runner_up(right="P"))
    for origin in ("phone", "schedule"):
        saved = await persist(env, monkeypatch, result, origin)
        for copy_ in (saved.stored, saved.report):
            assert copy_["identity_checked"] is True
            assert "contractIdentity" not in json.dumps(copy_)
            assert copy_["candidates"][0]["alternatives"][1]["expiry_unavailable"] is True
        before = await rows_snapshot(env)
        assert await choose(env, origin, saved.id, "auto") == LABEL
        assert await choose(env, origin, saved.id, 1) == "no_contract"
        assert await rows_snapshot(env) == before


async def test_an_unlinked_copy_of_a_producer_refusal_shows_no_contract_figure(client, env, monkeypatch):
    result, _ = await asyncio.to_thread(produce, client, broken_primary(right="P"))

    def unlink(data):
        for key in ("report_run_id", "report_generation", "report_persistence"):
            data.pop(key)

    for origin in ("phone", "schedule"):
        saved = await persist(env, monkeypatch, result, origin)
        await edit_row(env, origin, saved.id, unlink)
        view = (await env.client.get(saved.url + "/card/UPS")).json()["card"]
        assert view["contractBlockedReason"] == (
            "This contract's call/put did not match its other saved details, "
            "so it cannot be quoted, tracked or ordered. Run a new scan.")
        for key in ("contract", "contractScore", "rrRatio", "maxLoss", "breakeven", "stopCostPct"):
            assert view[key] is None, key
        for key in ("strike", "expiry", "right", "delta", "iv"):
            assert view["contractDetails"][key] is None, key
        assert view["entry"]["limit"] is None and view["entry"]["maxFill"] is None
        assert view["exit"]["premiumStop"] is None and view["exit"]["stockStopLoss"] is None
        assert view["contractDetails"]["mid"] == 4.5 and view["contractDetails"]["dte"] == 178


@pytest.mark.parametrize("linked", [True, False], ids=["report-present", "unlinked"])
async def test_a_copy_saved_before_the_check_is_unverified(client, env, monkeypatch, linked):
    result, _ = await asyncio.to_thread(produce, client, {"UPS": ups_chain()})

    def pre_check(data):
        del data["identity_checked"]
        if not linked:
            for key in ("report_run_id", "report_generation", "report_persistence"):
                data.pop(key)

    for origin in ("phone", "schedule"):
        saved = await persist(env, monkeypatch, result, origin)
        await edit_row(env, origin, saved.id, pre_check)
        await assert_unverified_unchecked(env, origin, saved)


async def test_a_stored_row_cannot_preset_the_marker_or_its_cause(client, env, monkeypatch):
    result, _ = await asyncio.to_thread(produce, client, {"UPS": ups_chain()})
    for origin in ("phone", "schedule"):
        saved = await persist(env, monkeypatch, result, origin)
        await edit_row(env, origin, saved.id, lambda d: d.update(
            identity_unverified=True, identity_unverified_cause="replaced"))
        assert await choose(env, origin, saved.id, "auto") == LABEL

        def pre_check(d):
            del d["identity_checked"]
            d.update(identity_unverified=False, identity_unverified_cause="replaced")

        await edit_row(env, origin, saved.id, pre_check)
        await assert_unverified_unchecked(env, origin, saved)


def test_the_cause_words_the_refusal():
    for cause, message, fix in (("replaced", REPLACED, REPLACED_FIX), ("unchecked", UNCHECKED, UNCHECKED_FIX),
                                (None, UNCHECKED, UNCHECKED_FIX), ("nonsense", UNCHECKED, UNCHECKED_FIX)):
        assert phone_order.unverified_wording(
            {"identity_unverified": True, "identity_unverified_cause": cause}) == (message, fix)


# ── 7. unchanged paths ───────────────────────────────────────────────────────

def test_an_unchecked_result_is_persisted_without_identity_keys(client):
    result, _ = produce(client, {"UPS": ups_chain()})
    unchecked = ScanResult.model_validate(result.model_dump(mode="json"))
    unchecked.identity_checked = False
    stored = lifecycle.persisted_result(unchecked, mode="options")
    assert "identity_checked" not in stored and "contractIdentity" not in json.dumps(stored)
    dumped = unchecked.model_dump(mode="json")
    del dumped["identity_checked"]
    for card in dumped["candidates"]:
        del card["contractIdentity"]
    assert stored == lifecycle.persisted_result(dumped, mode="options")


def test_the_stamp_survives_persisted_result_only_from_a_typed_checked_result(client):
    result = stamped(ScanResult(scan_id="x", timestamp="2026-12-22T00:00:00Z", candidates=[], rejected=[]))
    assert lifecycle.persisted_result(result, mode="options")["identity_checked"] is True
    as_dict = lifecycle.persisted_result(result.model_dump(mode="json"), mode="options")
    assert "identity_checked" not in as_dict


def test_non_options_results_are_not_marked():
    for mode in ("stocks",):
        assert linked_reads.IDENTITY_UNVERIFIED not in asyncio.run(
            linked_reads.check(None, "{}", {"candidates": []}, mode))


# ── 8. no leaks ──────────────────────────────────────────────────────────────

async def test_rejected_text_never_reaches_the_new_surfaces(client, env, caplog):
    caplog.set_level("DEBUG")
    chain = ups_chain()
    chain[0]["id"] = SENTINEL_ID
    chain[2]["expiry"] = SENTINEL_EXPIRY
    result, desktop = await asyncio.to_thread(produce, client, {"UPS": chain})
    produced = len(caplog.records)
    await restart()
    seen = [json.dumps([c["contractIdentity"] for c in desktop["candidates"]]),
            json.dumps([c["contractIdentity"] for c in json.loads(await stored_blob())["candidates"]])]
    for url in ("/api/scan-jobs/manual", MANUAL_URL, f"{MANUAL_URL}/{result.scan_id}/card/UPS"):
        response = await env.client.get(url)
        assert response.status_code == 200, url
        seen.append(response.text)
    ref = {"origin": "manual", "id": result.scan_id, "symbol": "UPS"}
    async with env.factory() as db:
        seen.append(json.dumps(await phone_order.check_order(db, ref)))
    seen.append(await manual_choice(env, result.scan_id))
    seen.append(await manual_choice(env, result.scan_id, 1))
    # The SQLite debug echo of the desktop session row keeps the producer's values by design.
    records = [r for i, r in enumerate(caplog.records) if i >= produced or r.name != "aiosqlite"]
    seen.append("\n".join(caplog.handler.format(r) for r in records if r.name != "aiosqlite"))
    for blob in seen:
        assert "LEAK" not in blob, blob


# ── #936 phone slice: the manual run's blocked slots ─────────────────────────

TAIL = "so it cannot be quoted, tracked or ordered. Run a new scan."


async def test_manual_keeps_the_quote_and_says_why(env, held):
    chain = ups_chain()
    chain[0]["right"] = "P"
    del chain[2]["expiry"]
    result = await held({"UPS": chain})
    before = await rows_snapshot(env), await stored_blob()
    _, shown = await manual_card(env)
    view = shown["card"]
    assert view["contractBlockedReason"] == f"This contract's call/put did not match its other saved details, {TAIL}"
    assert (view["contractDetails"]["mid"], view["contractDetails"]["dte"]) == (4.5, 178)
    assert view["contractDetails"]["strike"] is None and view["contractDetails"]["delta"] is None
    first, second = view["alternatives"]
    assert first["blockedReason"] is None
    assert second["blockedReason"] == f"This contract's saved details could not be checked, {TAIL}"
    assert (second["mid"], second["dte"], second["strike"], second["delta"]) == (4.5, 178, None, None)
    ref = {"origin": "manual", "id": result.scan_id, "symbol": "UPS"}
    async with env.factory() as db:
        loaded = await phone_order.load_card(db, ref)
    assert loaded.card["contractDetails"]["mid"] == 4.5 and "strike" not in loaded.card["contractDetails"]
    for choice, text_ in (("auto", view["contractBlockedReason"]), (1, second["blockedReason"])):
        with pytest.raises(phone_order.PhoneOrderRefused) as refused:
            phone_order.select_contract(loaded, choice)
        assert (refused.value.code, refused.value.message) == ("no_contract", text_)
    assert (await rows_snapshot(env), await stored_blob()) == before


async def test_manual_fails_closed_with_the_plain_reason(client, env):
    result, _ = await asyncio.to_thread(produce, client, {"UPS": ups_chain()})
    card_of(result).contractIdentity = None
    _, shown = await manual_card(env)
    plain = f"This contract's saved details could not be checked, {TAIL}"
    assert shown["card"]["contractBlockedReason"] == plain
    assert [a["blockedReason"] for a in shown["card"]["alternatives"]] == [plain, plain]
