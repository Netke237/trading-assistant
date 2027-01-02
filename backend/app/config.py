import os
from collections.abc import Mapping
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    DATABASE_URL: str = "sqlite+aiosqlite:///./dev.db"
    JWT_SECRET_KEY: str = "dev-only-not-used"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    DEBUG: bool = False
    # Comma-separated browser origins allowed on top of the localhost ones,
    # e.g. "http://<lan-ip>:3001" to open the frontend from another PC on
    # the LAN. Empty (the default) keeps the API localhost-only for CORS.
    CORS_EXTRA_ORIGINS: str = ""
    # Mobile access (MOBILE-P1A). The passkey router is mounted only when
    # mobile_auth_enabled() holds: a 32+ character edge secret plus the
    # WebAuthn relying-party id and origin. With none of them set the app is
    # exactly the localhost app it has always been; with ANY of them set the
    # MobileAuthGuard is active and a missing/short secret refuses startup.
    MOBILE_EDGE_SECRET: str = ""
    WEBAUTHN_RP_ID: str = ""
    WEBAUTHN_ORIGIN: str = ""
    MOBILE_SESSION_DAYS: int = 14
    # The api.<domain> name Caddy serves; a request for it that lacks the edge
    # secret is refused. Empty = no name rule.
    MOBILE_API_HOST: str = ""
    # Comma-separated CIDRs allowed to reach the backend directly (the LAN
    # subnet). Loopback is always trusted; the VPN subnet must NOT be listed.
    MOBILE_TRUSTED_NETS: str = ""
    # Web Push (MOBILE-P2-SCAN-JOBS T5). All three set = push enabled; any unset =
    # disabled (push endpoints answer 503, Telegram is unaffected). Deliberately
    # NOT MOBILE_* / WEBAUTHN_*: those names switch the mobile guard on.
    PUSH_VAPID_PUBLIC_KEY: str = ""
    PUSH_VAPID_PRIVATE_KEY: str = ""
    PUSH_VAPID_SUBJECT: str = ""
    # Copy terminal scan evidence into scan_evidence_history (#943). Off until
    # persistence and capacity are validated; only the owner switches it on.
    SCAN_EVIDENCE_HISTORY_ENABLED: bool = False


MIN_EDGE_SECRET_LENGTH = 32


MOBILE_ENV_PREFIXES = ("MOBILE_", "WEBAUTHN_")


class MobileConfigError(RuntimeError):
    """Mobile access is (partly) configured in a way that would be unsafe to run."""


def mobile_settings_present(settings: "Settings", environ: Mapping[str, str] | None = None) -> bool:
    """True when ANY environment variable starting MOBILE_ or WEBAUTHN_ exists
    (even empty, any letter case), or a value for one of the declared mobile
    settings reached `settings` some other way (a .env file). This, not
    mobile_auth_enabled(), decides whether the MobileAuthGuard is active."""
    source = os.environ if environ is None else environ
    if any(str(name).upper().startswith(MOBILE_ENV_PREFIXES) for name in source):
        return True
    return any((
        settings.MOBILE_EDGE_SECRET, settings.WEBAUTHN_RP_ID, settings.WEBAUTHN_ORIGIN,
        settings.MOBILE_API_HOST, settings.MOBILE_TRUSTED_NETS,
    ))


def mobile_auth_enabled(settings: "Settings") -> bool:
    """True only when the edge secret is 32+ characters AND the WebAuthn
    relying-party id and origin are all set: the passkey router is mounted
    then. (The guard itself is active whenever mobile_settings_present().)"""
    return (
        len(settings.MOBILE_EDGE_SECRET) >= MIN_EDGE_SECRET_LENGTH
        and bool(settings.WEBAUTHN_RP_ID.strip())
        and bool(settings.WEBAUTHN_ORIGIN.strip())
    )


def cors_origins(settings: "Settings") -> list[str]:
    """Localhost dev origins plus any configured CORS_EXTRA_ORIGINS.

    A trailing slash is stripped because browsers send Origin without one and
    Starlette compares the strings exactly. "*" is refused: with
    allow_credentials=True it would let any site on the network drive this
    unauthenticated API from a visitor's browser.
    """
    origins = ["http://localhost:3000", "http://localhost:3001", "http://localhost:3003"]
    for raw in settings.CORS_EXTRA_ORIGINS.split(","):
        origin = raw.strip().rstrip("/")
        if not origin:
            continue
        if origin == "*":
            raise ValueError("CORS_EXTRA_ORIGINS must list explicit origins, not '*'")
        if origin not in origins:
            origins.append(origin)
    return origins


@lru_cache
def get_settings() -> Settings:
    return Settings()
