"""Fixtures for the phone app's passkey contract test (MOBILE-P1b B3, #761).

Runs the real P1a ceremonies (app.services.mobile_auth) against a temporary
SQLite file, with the P1a software authenticator (tests/soft_authenticator.py)
answering them, and writes the options and the credentials the service accepted.

From the repo root, with the Python 3.11 backend environment:

    python frontend/scripts/make-passkey-fixtures.py            # regenerate
    python frontend/scripts/make-passkey-fixtures.py --verify   # replay the committed file

Keys, ids and challenges are random, so a regenerated file differs in values
but not in shape.
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from webauthn.helpers import base64url_to_bytes  # noqa: E402

from app.models.mobile_auth import MobileAuthBase  # noqa: E402
from app.services import mobile_auth as svc  # noqa: E402
from tests.soft_authenticator import SoftAuthenticator  # noqa: E402

OUT = REPO / "frontend" / "lib" / "mobile" / "__tests__" / "fixtures" / "passkeyCeremonies.json"
RP_ID = "example.test"
ORIGIN = "https://app.example.test"


def _challenge(credential: dict) -> bytes:
    client_data = json.loads(base64url_to_bytes(credential["response"]["clientDataJSON"]))
    return base64url_to_bytes(client_data["challenge"])


async def _run(verify: bool) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        engine = create_async_engine(f"sqlite+aiosqlite:///{(Path(tmp) / 'm.db').as_posix()}")
        async with engine.begin() as conn:
            await conn.run_sync(MobileAuthBase.metadata.create_all)
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as db:
            code = await svc.create_enrol_code(db)

        if verify:
            fixture = json.loads(OUT.read_text(encoding="utf-8"))
            registration = fixture["registration"]["credential"]
            login = fixture["login"]["credential"]
            svc.challenges.put("register", _challenge(registration), code_hash=svc.sha256_hex(code))
        else:
            auth = SoftAuthenticator(RP_ID, ORIGIN)
            async with factory() as db:
                register_options = await svc.begin_registration(db, code, rp_id=RP_ID)
            registration = auth.create(register_options)

        async with factory() as db:
            await svc.finish_registration(
                db, code, "fixture", registration, rp_id=RP_ID, origin=ORIGIN)

        if verify:
            svc.challenges.put("login", _challenge(login))
        else:
            login_options = await svc.begin_login(rp_id=RP_ID)
            login = auth.get(login_options)

        async with factory() as db:
            result = await svc.finish_login(
                db, login, rp_id=RP_ID, origin=ORIGIN, session_days=14)
        await engine.dispose()

    print(f"accepted by the P1a service: registration and login of {result.credential_id}")
    if not verify:
        fixture = {
            "rpId": RP_ID,
            "origin": ORIGIN,
            "registration": {"options": json.loads(register_options), "credential": registration},
            "login": {"options": json.loads(login_options), "credential": login},
        }
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {OUT.relative_to(REPO).as_posix()}")


if __name__ == "__main__":
    asyncio.run(_run("--verify" in sys.argv[1:]))
