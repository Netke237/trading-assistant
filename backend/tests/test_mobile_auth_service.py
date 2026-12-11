"""MOBILE-P1A T1: passkey and session service, against a real SQLite file.

The WebAuthn ceremony is verified by py_webauthn for real: the test
authenticator (tests/soft_authenticator.py) signs the server's actual
challenge. Only time is injected.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.mobile_auth import MobileAuthBase, MobileEnrolCode, MobilePasskey, MobileSession
from app.services import mobile_auth as svc
from tests.soft_authenticator import SoftAuthenticator

RP_ID = "example.test"
ORIGIN = "https://app.example.test"
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


@pytest_asyncio.fixture
async def factory(tmp_path):
    """A SQLite file per test. With MOBILE_AUTH_TEST_POSTGRES_URL (a throwaway
    database) the same tests, the concurrency ones included, run on PostgreSQL."""
    url = os.getenv("MOBILE_AUTH_TEST_POSTGRES_URL")
    engine = create_async_engine(url or f"sqlite+aiosqlite:///{(tmp_path / 'm.db').as_posix()}")
    async with engine.begin() as conn:
        if url:
            from sqlalchemy import inspect
            present = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
            if present - {"mobile_passkeys", "mobile_sessions", "mobile_enrol_codes"}:
                pytest.fail("MOBILE_AUTH_TEST_POSTGRES_URL is not a throwaway database: "
                            f"{sorted(present)}")
        await conn.run_sync(MobileAuthBase.metadata.create_all)
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    if url:
        async with engine.begin() as conn:
            await conn.run_sync(MobileAuthBase.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
def challenges():
    return svc.ChallengeStore()


async def _register(factory, challenges, auth=None, *, label="phone", now=T0, code=None):
    auth = auth or SoftAuthenticator(RP_ID, ORIGIN)
    async with factory() as db:
        code = code or await svc.create_enrol_code(db, now=now)
    async with factory() as db:
        options = await svc.begin_registration(db, code, rp_id=RP_ID, challenges=challenges, now=now)
    async with factory() as db:
        await svc.finish_registration(
            db, code, label, auth.create(options), rp_id=RP_ID, origin=ORIGIN,
            challenges=challenges, now=now)
    return auth, code


async def _login(factory, challenges, auth, *, now=T0, days=14, **assert_kwargs):
    options = await svc.begin_login(rp_id=RP_ID, challenges=challenges, now=now)
    async with factory() as db:
        return await svc.finish_login(
            db, auth.get(options, **assert_kwargs), rp_id=RP_ID, origin=ORIGIN,
            challenges=challenges, session_days=days, now=now)


async def _count(factory, model):
    async with factory() as db:
        return (await db.execute(select(func.count()).select_from(model))).scalar_one()


@pytest.mark.asyncio
async def test_enrol_code_is_six_digits_valid_ten_minutes_and_stored_only_as_a_hash(factory):
    async with factory() as db:
        code = await svc.create_enrol_code(db, now=T0)
    assert len(code) == 6 and code.isdigit()
    async with factory() as db:
        row = (await db.execute(select(MobileEnrolCode))).scalar_one()
    assert row.code_hash == hashlib.sha256(code.encode()).hexdigest()
    assert code not in repr(row.__dict__)
    assert row.used_at is None
    expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    assert expires == T0 + timedelta(minutes=10)


@pytest.mark.asyncio
async def test_registration_stores_credential_with_zero_count_and_label(factory, challenges):
    auth, _ = await _register(factory, challenges, label="my phone")
    async with factory() as db:
        row = (await db.execute(select(MobilePasskey))).scalar_one()
    assert row.credential_id == auth.credential_id_b64
    assert row.label == "my phone" and row.sign_count == 0
    assert row.public_key and isinstance(row.public_key, bytes)
    assert row.last_used_at is None


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["unknown", "expired", "used"])
async def test_registration_refuses_a_bad_enrolment_code(factory, challenges, which):
    async with factory() as db:
        good = await svc.create_enrol_code(db, now=T0)
    if which == "expired":
        late = T0 + timedelta(minutes=11)
        with pytest.raises(svc.MobileAuthError) as exc:
            async with factory() as db:
                await svc.begin_registration(db, good, rp_id=RP_ID, challenges=challenges, now=late)
        assert exc.value.status_code == 400
        return
    if which == "used":
        await _register(factory, challenges, code=good)
        probe = good
    else:
        probe = "000000" if good != "000000" else "000001"
    with pytest.raises(svc.MobileAuthError) as exc:
        async with factory() as db:
            await svc.begin_registration(db, probe, rp_id=RP_ID, challenges=challenges, now=T0)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_code_expiring_between_begin_and_finish_is_refused_and_registers_nothing(factory, challenges):
    async with factory() as db:
        code = await svc.create_enrol_code(db, now=T0)
    auth = SoftAuthenticator(RP_ID, ORIGIN)
    async with factory() as db:
        options = await svc.begin_registration(db, code, rp_id=RP_ID, challenges=challenges, now=T0)
    with pytest.raises(svc.MobileAuthError) as exc:
        async with factory() as db:
            await svc.finish_registration(
                db, code, "x", auth.create(options), rp_id=RP_ID, origin=ORIGIN,
                challenges=challenges, now=T0 + timedelta(minutes=11))
    assert exc.value.status_code == 400
    assert await _count(factory, MobilePasskey) == 0


@pytest.mark.asyncio
async def test_code_is_single_use_after_a_successful_registration(factory, challenges):
    _, code = await _register(factory, challenges)
    async with factory() as db:
        row = (await db.execute(select(MobileEnrolCode))).scalar_one()
    assert row.used_at is not None
    with pytest.raises(svc.MobileAuthError):
        await _register(factory, challenges, SoftAuthenticator(RP_ID, ORIGIN), code=code)
    assert await _count(factory, MobilePasskey) == 1


@pytest.mark.asyncio
async def test_code_is_single_use_under_concurrent_finish_requests(factory, challenges):
    """Eight phones race to finish with the same code: exactly one wins and
    exactly one passkey exists afterwards (conditional UPDATE, row count)."""
    async with factory() as db:
        code = await svc.create_enrol_code(db, now=T0)
    auths = [SoftAuthenticator(RP_ID, ORIGIN) for _ in range(8)]
    payloads = []
    for auth in auths:
        async with factory() as db:
            options = await svc.begin_registration(db, code, rp_id=RP_ID, challenges=challenges, now=T0)
        payloads.append(auth.create(options))

    async def finish(credential):
        async with factory() as db:
            await svc.finish_registration(
                db, code, "racer", credential, rp_id=RP_ID, origin=ORIGIN,
                challenges=challenges, now=T0)

    results = await asyncio.gather(*(finish(p) for p in payloads), return_exceptions=True)
    wins = [r for r in results if r is None]
    losses = [r for r in results if isinstance(r, svc.MobileAuthError)]
    assert len(wins) == 1 and len(losses) == 7, results
    assert await _count(factory, MobilePasskey) == 1


@pytest.mark.asyncio
async def test_failed_registration_does_not_burn_the_code(factory, challenges):
    """A bad ceremony (wrong origin) rolls back with the credential insert, so
    the code stays usable for the real phone."""
    async with factory() as db:
        code = await svc.create_enrol_code(db, now=T0)
    evil = SoftAuthenticator(RP_ID, ORIGIN)
    async with factory() as db:
        options = await svc.begin_registration(db, code, rp_id=RP_ID, challenges=challenges, now=T0)
    with pytest.raises(svc.MobileAuthError) as exc:
        async with factory() as db:
            await svc.finish_registration(
                db, code, "x", evil.create(options, origin="https://evil.example"),
                rp_id=RP_ID, origin=ORIGIN, challenges=challenges, now=T0)
    assert exc.value.status_code == 400
    assert await _count(factory, MobilePasskey) == 0
    await _register(factory, challenges, code=code)
    assert await _count(factory, MobilePasskey) == 1


@pytest.mark.asyncio
async def test_challenge_is_single_use_and_expires_after_five_minutes(factory, challenges):
    async with factory() as db:
        code = await svc.create_enrol_code(db, now=T0)
    auth = SoftAuthenticator(RP_ID, ORIGIN)
    async with factory() as db:
        options = await svc.begin_registration(db, code, rp_id=RP_ID, challenges=challenges, now=T0)
    cred = auth.create(options)
    late = T0 + timedelta(minutes=5, seconds=1)
    with pytest.raises(svc.MobileAuthError) as exc:
        async with factory() as db:
            await svc.finish_registration(db, code, "x", cred, rp_id=RP_ID, origin=ORIGIN,
                                          challenges=challenges, now=late)
    assert exc.value.status_code == 400
    # A fresh challenge, used once, cannot be replayed.
    async with factory() as db:
        options = await svc.begin_registration(db, code, rp_id=RP_ID, challenges=challenges, now=T0)
    cred = auth.create(options)
    async with factory() as db:
        await svc.finish_registration(db, code, "x", cred, rp_id=RP_ID, origin=ORIGIN,
                                      challenges=challenges, now=T0)
    async with factory() as db:
        code2 = await svc.create_enrol_code(db, now=T0)
    with pytest.raises(svc.MobileAuthError):
        async with factory() as db:
            await svc.finish_registration(db, code2, "x", cred, rp_id=RP_ID, origin=ORIGIN,
                                          challenges=challenges, now=T0)


@pytest.mark.asyncio
async def test_challenge_from_another_code_cannot_finish_this_one(factory, challenges):
    async with factory() as db:
        code_a = await svc.create_enrol_code(db, now=T0)
        code_b = await svc.create_enrol_code(db, now=T0)
    auth = SoftAuthenticator(RP_ID, ORIGIN)
    async with factory() as db:
        options = await svc.begin_registration(db, code_a, rp_id=RP_ID, challenges=challenges, now=T0)
    with pytest.raises(svc.MobileAuthError):
        async with factory() as db:
            await svc.finish_registration(db, code_b, "x", auth.create(options), rp_id=RP_ID,
                                          origin=ORIGIN, challenges=challenges, now=T0)
    assert await _count(factory, MobilePasskey) == 0


@pytest.mark.asyncio
async def test_same_credential_cannot_be_registered_twice(factory, challenges):
    auth, _ = await _register(factory, challenges)
    with pytest.raises(svc.MobileAuthError) as exc:
        await _register(factory, challenges, auth)
    assert exc.value.status_code == 400
    assert await _count(factory, MobilePasskey) == 1


@pytest.mark.asyncio
async def test_registration_requires_user_verification(factory, challenges):
    auth = SoftAuthenticator(RP_ID, ORIGIN, user_verified=False)
    with pytest.raises(svc.MobileAuthError):
        await _register(factory, challenges, auth)
    assert await _count(factory, MobilePasskey) == 0


@pytest.mark.asyncio
async def test_login_issues_a_session_stored_only_as_a_hash(factory, challenges):
    auth, _ = await _register(factory, challenges)
    result = await _login(factory, challenges, auth, now=T0 + timedelta(hours=1), days=14)
    assert len(result.token) >= 43   # 32 random bytes, url-safe base64
    async with factory() as db:
        row = (await db.execute(select(MobileSession))).scalar_one()
        passkey = (await db.execute(select(MobilePasskey))).scalar_one()
    assert row.token_hash == hashlib.sha256(result.token.encode()).hexdigest()
    assert result.token not in repr(row.__dict__)
    assert row.credential_id == auth.credential_id_b64
    expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    assert expires == T0 + timedelta(hours=1, days=14)
    assert passkey.sign_count == 1 and passkey.last_used_at is not None
    async with factory() as db:
        assert await svc.lookup_session(db, result.token, now=T0 + timedelta(hours=2)) == auth.credential_id_b64


@pytest.mark.asyncio
async def test_login_with_unknown_credential_is_refused(factory, challenges):
    await _register(factory, challenges)
    stranger = SoftAuthenticator(RP_ID, ORIGIN)
    with pytest.raises(svc.MobileAuthError) as exc:
        await _login(factory, challenges, stranger)
    assert exc.value.status_code == 400
    assert await _count(factory, MobileSession) == 0


@pytest.mark.asyncio
async def test_login_signed_by_a_different_key_is_refused(factory, challenges):
    auth, _ = await _register(factory, challenges)
    impostor = SoftAuthenticator(RP_ID, ORIGIN)
    impostor.credential_id = auth.credential_id   # same id, different private key
    with pytest.raises(svc.MobileAuthError):
        await _login(factory, challenges, impostor)
    assert await _count(factory, MobileSession) == 0


@pytest.mark.asyncio
async def test_login_with_wrong_origin_is_refused(factory, challenges):
    auth, _ = await _register(factory, challenges)
    with pytest.raises(svc.MobileAuthError):
        await _login(factory, challenges, auth, origin="https://evil.example")
    assert await _count(factory, MobileSession) == 0


@pytest.mark.asyncio
async def test_assertion_replay_is_refused_because_the_challenge_is_consumed(factory, challenges):
    auth, _ = await _register(factory, challenges)
    options = await svc.begin_login(rp_id=RP_ID, challenges=challenges, now=T0)
    assertion = auth.get(options)
    async with factory() as db:
        await svc.finish_login(db, assertion, rp_id=RP_ID, origin=ORIGIN, challenges=challenges,
                               session_days=14, now=T0)
    with pytest.raises(svc.MobileAuthError):
        async with factory() as db:
            await svc.finish_login(db, assertion, rp_id=RP_ID, origin=ORIGIN, challenges=challenges,
                                   session_days=14, now=T0)
    assert await _count(factory, MobileSession) == 1


@pytest.mark.asyncio
async def test_login_challenge_expires_after_five_minutes(factory, challenges):
    auth, _ = await _register(factory, challenges)
    options = await svc.begin_login(rp_id=RP_ID, challenges=challenges, now=T0)
    with pytest.raises(svc.MobileAuthError):
        async with factory() as db:
            await svc.finish_login(db, auth.get(options), rp_id=RP_ID, origin=ORIGIN,
                                   challenges=challenges, session_days=14,
                                   now=T0 + timedelta(minutes=5, seconds=1))


@pytest.mark.asyncio
async def test_sign_count_must_increase_and_a_regression_rejects_the_login(factory, challenges):
    auth, _ = await _register(factory, challenges)
    auth.sign_count = 10
    await _login(factory, challenges, auth, bump=False)         # count 10 stored
    async with factory() as db:
        assert (await db.execute(select(MobilePasskey.sign_count))).scalar_one() == 10
    auth.sign_count = 10                                         # equal: a cloned authenticator
    with pytest.raises(svc.MobileAuthError) as exc:
        await _login(factory, challenges, auth, bump=False)
    assert exc.value.status_code == 400
    auth.sign_count = 3                                          # lower
    with pytest.raises(svc.MobileAuthError):
        await _login(factory, challenges, auth, bump=False)
    async with factory() as db:
        assert (await db.execute(select(MobilePasskey.sign_count))).scalar_one() == 10
    assert await _count(factory, MobileSession) == 1
    auth.sign_count = 11
    await _login(factory, challenges, auth, bump=False)
    assert await _count(factory, MobileSession) == 2


@pytest.mark.asyncio
async def test_authenticators_that_always_report_zero_are_accepted(factory, challenges):
    auth, _ = await _register(factory, challenges)
    auth.sign_count = 0
    await _login(factory, challenges, auth, bump=False)
    await _login(factory, challenges, auth, bump=False)
    assert await _count(factory, MobileSession) == 2


@pytest.mark.asyncio
async def test_concurrent_logins_with_the_same_sign_count_let_only_one_through(factory, challenges):
    """Two assertions carrying the same new count (a cloned authenticator):
    the stored count is advanced with a conditional UPDATE, so one loses."""
    auth, _ = await _register(factory, challenges)
    auth.sign_count = 4
    first = await svc.begin_login(rp_id=RP_ID, challenges=challenges, now=T0)
    second = await svc.begin_login(rp_id=RP_ID, challenges=challenges, now=T0)
    a1, a2 = auth.get(first, bump=False), auth.get(second, bump=False)

    async def go(assertion):
        async with factory() as db:
            return await svc.finish_login(db, assertion, rp_id=RP_ID, origin=ORIGIN,
                                          challenges=challenges, session_days=14, now=T0)

    results = await asyncio.gather(go(a1), go(a2), return_exceptions=True)
    assert sum(isinstance(r, svc.MobileAuthError) for r in results) == 1, results
    assert await _count(factory, MobileSession) == 1


@pytest.mark.asyncio
async def test_session_expires_and_unknown_tokens_are_refused(factory, challenges):
    auth, _ = await _register(factory, challenges)
    result = await _login(factory, challenges, auth, days=2)
    async with factory() as db:
        assert await svc.lookup_session(db, result.token, now=T0 + timedelta(days=1, hours=23)) is not None
        assert await svc.lookup_session(db, result.token, now=T0 + timedelta(days=2, seconds=1)) is None
        assert await svc.lookup_session(db, "not-a-token", now=T0) is None
        assert await svc.lookup_session(db, "", now=T0) is None
        assert await svc.lookup_session(db, None, now=T0) is None


@pytest.mark.asyncio
async def test_a_session_does_not_outlive_its_passkey(factory, challenges):
    auth, _ = await _register(factory, challenges)
    result = await _login(factory, challenges, auth)
    async with factory() as db:
        await db.execute(MobilePasskey.__table__.delete())
        await db.commit()
    async with factory() as db:
        assert await svc.lookup_session(db, result.token, now=T0) is None


@pytest.mark.asyncio
async def test_logout_removes_only_that_session(factory, challenges):
    auth, _ = await _register(factory, challenges)
    one = await _login(factory, challenges, auth)
    two = await _login(factory, challenges, auth)
    async with factory() as db:
        await svc.logout(db, one.token)
    async with factory() as db:
        assert await svc.lookup_session(db, one.token, now=T0) is None
        assert await svc.lookup_session(db, two.token, now=T0) is not None


@pytest.mark.asyncio
async def test_list_passkeys_never_returns_key_material(factory, challenges):
    await _register(factory, challenges, label="phone")
    async with factory() as db:
        rows = await svc.list_passkeys(db)
    assert len(rows) == 1
    assert set(rows[0]) == {"id", "label", "createdAt", "lastUsedAt"}
    assert rows[0]["label"] == "phone" and rows[0]["lastUsedAt"] is None


@pytest.mark.asyncio
async def test_reset_removes_passkeys_sessions_and_codes_and_recounts(factory, challenges):
    auth, _ = await _register(factory, challenges)
    result = await _login(factory, challenges, auth)
    async with factory() as db:
        await svc.create_enrol_code(db, now=T0)
    async with factory() as db:
        before = await svc.count_all(db)
    assert before == {"passkeys": 1, "sessions": 1, "codes": 2}
    async with factory() as db:
        after = await svc.reset_all(db)
    assert after == {"passkeys": 0, "sessions": 0, "codes": 0}
    async with factory() as db:
        assert await svc.lookup_session(db, result.token, now=T0) is None
        assert await svc.count_all(db) == {"passkeys": 0, "sessions": 0, "codes": 0}


@pytest.mark.asyncio
async def test_login_options_are_discoverable_so_the_phone_needs_no_username(factory, challenges):
    import json
    options = json.loads(await svc.begin_login(rp_id=RP_ID, challenges=challenges, now=T0))
    assert options["rpId"] == RP_ID
    assert options.get("allowCredentials", []) == []
    assert options["userVerification"] == "required"


@pytest.mark.asyncio
async def test_registration_options_require_a_resident_verified_credential_and_exclude_known_ones(factory, challenges):
    import json
    auth, _ = await _register(factory, challenges)
    async with factory() as db:
        code = await svc.create_enrol_code(db, now=T0)
    async with factory() as db:
        options = json.loads(await svc.begin_registration(db, code, rp_id=RP_ID, challenges=challenges, now=T0))
    assert options["rp"]["id"] == RP_ID
    assert options["authenticatorSelection"]["residentKey"] == "required"
    assert options["authenticatorSelection"]["userVerification"] == "required"
    assert [c["id"] for c in options["excludeCredentials"]] == [auth.credential_id_b64]


def test_challenge_store_is_bounded_and_drops_expired_entries():
    store = svc.ChallengeStore(max_entries=3)
    for i in range(3):
        store.put("login", bytes([i]) * 32, now=T0)
    with pytest.raises(svc.MobileAuthError) as exc:
        store.put("login", b"\x09" * 32, now=T0)
    assert exc.value.status_code == 429
    store.put("login", b"\x09" * 32, now=T0 + timedelta(minutes=6))   # the old three expired
    assert store.pop("login", b"\x09" * 32, now=T0 + timedelta(minutes=6)) is not None
    assert store.pop("login", b"\x09" * 32, now=T0 + timedelta(minutes=6)) is None


def test_rate_limiter_blocks_the_sixth_failure_inside_a_minute_per_source():
    limiter = svc.RateLimiter(limit=5, window_seconds=60)
    for i in range(5):
        limiter.check("1.1.1.1", now=T0 + timedelta(seconds=i))
        limiter.fail("1.1.1.1", now=T0 + timedelta(seconds=i))
    with pytest.raises(svc.MobileAuthError) as exc:
        limiter.check("1.1.1.1", now=T0 + timedelta(seconds=10))
    assert exc.value.status_code == 429
    limiter.check("2.2.2.2", now=T0 + timedelta(seconds=10))            # other source unaffected
    limiter.check("1.1.1.1", now=T0 + timedelta(seconds=61))            # window slid


# ── passkey step-up for a single order (MOBILE-P3 T3, plan 3.5) ──────────────

DRAFT = "draft-1"


async def _begin_step_up(challenges, auth, *, binding=DRAFT, now=T0):
    return await svc.begin_step_up(
        auth.credential_id_b64, binding, rp_id=RP_ID, challenges=challenges, now=now)


async def _finish_step_up(factory, challenges, assertion, credential_id, *, binding=DRAFT, now=T0):
    async with factory() as db:
        return await svc.finish_step_up(
            db, assertion, credential_id, binding, rp_id=RP_ID, origin=ORIGIN,
            challenges=challenges, now=now)


async def _refused(factory, challenges, assertion, credential_id, **kwargs):
    with pytest.raises(svc.StepUpError) as exc:
        await _finish_step_up(factory, challenges, assertion, credential_id, **kwargs)
    assert exc.value.status_code == 403
    assert exc.value.code == "passkey_failed"


async def _stored_count(factory, auth):
    async with factory() as db:
        return (await db.execute(select(MobilePasskey.sign_count).where(
            MobilePasskey.credential_id == auth.credential_id_b64))).scalar_one()


@pytest.mark.asyncio
async def test_step_up_options_name_only_the_session_passkey_and_require_verification(factory, challenges):
    import json
    auth, _ = await _register(factory, challenges)
    await _register(factory, challenges, label="second")
    options = json.loads(await _begin_step_up(challenges, auth))
    assert options["rpId"] == RP_ID
    assert [c["id"] for c in options["allowCredentials"]] == [auth.credential_id_b64]
    assert options["userVerification"] == "required"


@pytest.mark.asyncio
async def test_step_up_succeeds_advances_the_count_and_creates_no_session(factory, challenges):
    auth, _ = await _register(factory, challenges)
    options = await _begin_step_up(challenges, auth)
    assert await _finish_step_up(
        factory, challenges, auth.get(options), auth.credential_id_b64) is None
    async with factory() as db:
        row = (await db.execute(select(MobilePasskey))).scalar_one()
    assert row.sign_count == 1 and row.last_used_at is not None
    assert await _count(factory, MobileSession) == 0


@pytest.mark.asyncio
async def test_step_up_assertion_cannot_be_replayed(factory, challenges):
    auth, _ = await _register(factory, challenges)
    assertion = auth.get(await _begin_step_up(challenges, auth))
    await _finish_step_up(factory, challenges, assertion, auth.credential_id_b64)
    await _refused(factory, challenges, assertion, auth.credential_id_b64)


@pytest.mark.asyncio
async def test_step_up_challenge_expires_after_five_minutes(factory, challenges):
    auth, _ = await _register(factory, challenges)
    assertion = auth.get(await _begin_step_up(challenges, auth))
    await _refused(factory, challenges, assertion, auth.credential_id_b64,
                   now=T0 + timedelta(minutes=5, seconds=1))


@pytest.mark.asyncio
async def test_step_up_challenge_of_another_draft_is_refused_and_consumed(factory, challenges):
    auth, _ = await _register(factory, challenges)
    assertion = auth.get(await _begin_step_up(challenges, auth, binding="draft-a"))
    await _refused(factory, challenges, assertion, auth.credential_id_b64, binding="draft-b")
    await _refused(factory, challenges, assertion, auth.credential_id_b64, binding="draft-a")
    assert await _stored_count(factory, auth) == 0


@pytest.mark.asyncio
async def test_step_up_by_another_enrolled_passkey_is_refused(factory, challenges):
    mine, _ = await _register(factory, challenges)
    other, _ = await _register(factory, challenges, label="other")
    options = await _begin_step_up(challenges, mine)
    await _refused(factory, challenges, other.get(options), mine.credential_id_b64)
    assert await _stored_count(factory, other) == 0


@pytest.mark.asyncio
async def test_step_up_challenge_issued_for_another_passkey_is_refused(factory, challenges):
    mine, _ = await _register(factory, challenges)
    other, _ = await _register(factory, challenges, label="other")
    options = await _begin_step_up(challenges, mine)
    await _refused(factory, challenges, other.get(options), other.credential_id_b64)


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["no_user_verification", "wrong_origin", "wrong_key"])
async def test_step_up_failed_verification_still_consumes_the_challenge(factory, challenges, fault):
    auth, _ = await _register(factory, challenges)
    options = await _begin_step_up(challenges, auth)
    if fault == "no_user_verification":
        auth.user_verified = False
        bad = auth.get(options)
        auth.user_verified = True
    elif fault == "wrong_origin":
        bad = auth.get(options, origin="https://evil.example")
    else:
        impostor = SoftAuthenticator(RP_ID, ORIGIN)
        impostor.credential_id = auth.credential_id
        bad = impostor.get(options)
    await _refused(factory, challenges, bad, auth.credential_id_b64)
    await _refused(factory, challenges, auth.get(options), auth.credential_id_b64)
    assert await _stored_count(factory, auth) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("assertion", [None, {}, "x", [], {"response": {"clientDataJSON": "!!"}}])
async def test_step_up_missing_or_malformed_assertion_is_refused(factory, challenges, assertion):
    auth, _ = await _register(factory, challenges)
    await _begin_step_up(challenges, auth)
    await _refused(factory, challenges, assertion, auth.credential_id_b64)


@pytest.mark.asyncio
async def test_step_up_with_a_removed_passkey_is_refused(factory, challenges):
    auth, _ = await _register(factory, challenges)
    assertion = auth.get(await _begin_step_up(challenges, auth))
    async with factory() as db:
        await db.execute(MobilePasskey.__table__.delete())
        await db.commit()
    await _refused(factory, challenges, assertion, auth.credential_id_b64)


@pytest.mark.asyncio
async def test_login_challenge_cannot_verify_a_step_up(factory, challenges):
    auth, _ = await _register(factory, challenges)
    options = await svc.begin_login(rp_id=RP_ID, challenges=challenges, now=T0)
    await _refused(factory, challenges, auth.get(options), auth.credential_id_b64)


@pytest.mark.asyncio
async def test_registration_challenge_cannot_verify_a_step_up(factory, challenges):
    auth, _ = await _register(factory, challenges)
    async with factory() as db:
        code = await svc.create_enrol_code(db, now=T0)
    async with factory() as db:
        options = await svc.begin_registration(db, code, rp_id=RP_ID, challenges=challenges, now=T0)
    await _refused(factory, challenges, auth.get(options), auth.credential_id_b64)


@pytest.mark.asyncio
async def test_step_up_challenge_cannot_log_in_or_register(factory, challenges):
    auth, _ = await _register(factory, challenges)
    options = await _begin_step_up(challenges, auth)
    with pytest.raises(svc.MobileAuthError) as exc:
        async with factory() as db:
            await svc.finish_login(db, auth.get(options), rp_id=RP_ID, origin=ORIGIN,
                                   challenges=challenges, session_days=14, now=T0)
    assert exc.value.status_code == 400
    assert await _count(factory, MobileSession) == 0

    async with factory() as db:
        code = await svc.create_enrol_code(db, now=T0)
    # The binding is passed as the code too: even a matching string must not cross kinds.
    options = await _begin_step_up(challenges, auth, binding=code)
    with pytest.raises(svc.MobileAuthError) as exc:
        async with factory() as db:
            await svc.finish_registration(
                db, code, "x", SoftAuthenticator(RP_ID, ORIGIN).create(options), rp_id=RP_ID,
                origin=ORIGIN, challenges=challenges, now=T0)
    assert exc.value.status_code == 400
    assert await _count(factory, MobilePasskey) == 1


@pytest.mark.asyncio
async def test_step_up_sign_count_must_increase(factory, challenges):
    auth, _ = await _register(factory, challenges)
    auth.sign_count = 10
    options = await _begin_step_up(challenges, auth)
    await _finish_step_up(factory, challenges, auth.get(options, bump=False), auth.credential_id_b64)
    for count in (10, 3):
        auth.sign_count = count
        options = await _begin_step_up(challenges, auth)
        await _refused(factory, challenges, auth.get(options, bump=False), auth.credential_id_b64)
    assert await _stored_count(factory, auth) == 10


@pytest.mark.asyncio
async def test_step_up_accepts_authenticators_that_always_report_zero(factory, challenges):
    auth, _ = await _register(factory, challenges)
    for _i in range(2):
        options = await _begin_step_up(challenges, auth)
        await _finish_step_up(
            factory, challenges, auth.get(options, bump=False), auth.credential_id_b64)


@pytest.mark.asyncio
async def test_concurrent_step_ups_with_the_same_sign_count_let_only_one_through(factory, challenges):
    auth, _ = await _register(factory, challenges)
    auth.sign_count = 4
    first = await _begin_step_up(challenges, auth, binding="draft-a")
    second = await _begin_step_up(challenges, auth, binding="draft-b")
    results = await asyncio.gather(
        _finish_step_up(factory, challenges, auth.get(first, bump=False),
                        auth.credential_id_b64, binding="draft-a"),
        _finish_step_up(factory, challenges, auth.get(second, bump=False),
                        auth.credential_id_b64, binding="draft-b"),
        return_exceptions=True)
    assert sum(isinstance(r, svc.StepUpError) for r in results) == 1, results
    assert results.count(None) == 1, results


def test_step_up_failures_have_their_own_rate_limit_bucket():
    svc.reset_runtime_state()
    try:
        for _i in range(5):
            svc.step_up_limiter.fail("1.1.1.1", now=T0)
        with pytest.raises(svc.MobileAuthError) as exc:
            svc.step_up_limiter.check("1.1.1.1", now=T0)
        assert exc.value.status_code == 429
        svc.limiter.check("1.1.1.1", now=T0)          # login is not locked out
        svc.reset_runtime_state()
        svc.step_up_limiter.check("1.1.1.1", now=T0)
    finally:
        svc.reset_runtime_state()
