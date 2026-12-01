# MOBILE-P1A-ACCESS-BACKEND - plan (draft 2: plan audit round 1 fixes F1-F3)

Board item #753 (it is the tracking issue). Split out of #719 on Kenneth's instruction (2026-12-01, "split"): #719 (MOBILE-P1-ACCESS-READONLY) is now the phone half (P1b) and is blocked by this item. The text of sections 1, 2 and 8 below is the draft-4 design of the combined plan (audited in three rounds as part of it; see the P1b draft file for the history); **this file is a new audit target with its own plan stage and cap.** Scope: the backend can be reached from outside the mini PC only through a passkey session, read-only, and the written setup guide exists. No frontend change.


| Q | Decision |
|---|---|
| Q1 | **Two hostnames.** `app.<domain>` = the Next.js app, `api.<domain>` = the backend, both resolving to the mini PC's private IP; Caddy terminates HTTPS. Phone screens read the API address at runtime; the desktop keeps its build-time address, untouched. |
| Q2 | **The backend verifies the passkey** (WebAuthn) and issues a session. Requests arriving through Caddy (`api.<domain>`) without a session are refused. Desktop and localhost traffic stay unauthenticated as today. |
| Q3 | First passkey is enrolled with a **one-time code created on the mini PC**; Kenneth registers two (phone + spare); a lost phone is fixed by a **reset command run on the mini PC**. |
| Q4 | **Web Push is not in P1**; it moves to #720 (first consumer: "scan done"). P1 keeps Telegram plus the in-app alert list. |
| Q5 | DNS-01 certificates through **Cloudflare DNS** (Caddy `caddy-dns/cloudflare`). |

Out: scan jobs from the phone (#720), any order placement (P3/P4), Analysis deep-dive, Pre-Breakout actions, Web Push, any change to the shared-state stores (#723 is merged; P1 only reads them).


## Gate exposure (`audit_rule`)
- **A wrong order or a wrong write reaching the broker or the data.** If the guard failed open, a phone session (or anyone on the VPN) could call `/broker/*`, `/auto-trade/*` or a portfolio write. This is the gate item of the phase; it is tested over **every registered route**, not a sample.
- **Corrupt persisted data.** Three new tables (passkeys, sessions, enrolment codes): one-time codes must be single use under concurrent requests; a sign-count regression must reject the login; `reset` must remove sessions together with passkeys; the migration must be additive and reversible.
- Not gate-level (logged, not fixed in-branch): wording, Caddy/Firewalla steps Kenneth performs himself.

## Facts found in the code (so tickets do not re-derive them)
- Backend routes have no common prefix (`/api/...`, `/chart`, `/broker`, `/auto-trade`, `/settings`, `/regime`, `/health`, websockets `/ws/alerts` and the chart socket). `/ws/alerts` states in its docstring that it has no auth because the app is localhost-only; this phase is the "needs real auth before it is reachable beyond localhost" case that note names, so that docstring is updated.
- `main.py` `create_app()` adds `NonFiniteJsonGuard`, then `CORSMiddleware` (last added = outermost). `config.py` already has `CORS_EXTRA_ORIGINS` (explicit origins, `allow_credentials=True`). `POST /settings/credentials` stores broker secrets.
- New tables follow the P0 pattern: model in `backend/app/models/`, Alembic migration in `backend/migrations/`, and for SQLite the additive bootstrap in `lifespan` (like `ScanReportBase`).
- Frontend facts (build-time API address, wrappers, PWA) belong to #719 and are not touched here. `fetch` calls in the frontend stores do not set `credentials`; the phone app (#719) adds `credentials: 'include'` for the API address, so the cookie, CORS and `SameSite` rules below are written for that.

## Design

### 1. Edge classification and the auth guard (backend)
New pure-ASGI middleware `MobileAuthGuard` (`backend/app/mobile_auth_guard.py`), covering `http` and `websocket` scopes, **in one of two modes**. *Active* when **any environment variable starting `MOBILE_` or `WEBAUTHN_` is present** (the full set, not a list of four: `MOBILE_EDGE_SECRET`, `MOBILE_API_HOST`, `MOBILE_TRUSTED_NETS`, `MOBILE_SESSION_DAYS`, `WEBAUTHN_RP_ID`, `WEBAUTHN_ORIGIN`; plan audit r1 F2); the startup rules and the table below apply. *Inactive* (none present) = the desktop as today **with one exception**: a request that carries `X-Forwarded-For`, `X-Forwarded-Host`, `Forwarded` or `X-Real-IP` is refused 403, so a Caddy installed before the `.env` exists can never present proxied traffic as the desktop. Nothing in this repo (frontend, backend, tests) sends those headers to the backend, so desktop and localhost traffic is otherwise byte-identical to today (tests for both). The guide's first step is "write `.env`, restart the backend, then start Caddy".

A request is an **edge request** iff it carries header `X-Bamendjou-Edge` equal to `MOBILE_EDGE_SECRET` (constant-time compare). Caddy sets that header with `header_up` on every request it proxies, which replaces anything the client sent. Everything else is **direct**.

**Fail closed (plan audit r1 F1).**
- *Startup refusal.* If any mobile setting is present (`WEBAUTHN_RP_ID`, `WEBAUTHN_ORIGIN`, `MOBILE_TRUSTED_NETS`, `MOBILE_API_HOST`) and `MOBILE_EDGE_SECRET` is empty or shorter than 32 characters, `create_app()` raises and the backend does not start. The router `/api/mobile-auth` is mounted only when the secret is valid. So "Caddy and passkeys configured but the secret missing" can never run as an unauthenticated API.
- *Proxy marks without the secret are refused.* A **direct** request that carries any of `X-Forwarded-For`, `X-Forwarded-Host`, `Forwarded`, `X-Real-IP`, or whose `Host` equals `MOBILE_API_HOST` (the `api.<domain>` name), is answered **403 even from a trusted source**. This covers a wrong or missing `header_up` secret in the Caddyfile, a second site block without it, or a Caddy upstream on the LAN address: such a request is refused, never treated as the desktop.
- *Which IP.* The trusted-network test uses the ASGI `scope["client"]`. uvicorn's default `ProxyHeadersMiddleware` rewrites it from `X-Forwarded-For` for a loopback peer, but the rule above makes that rewrite irrelevant: any request that carried a forwarded header and lacks the edge secret is already refused, and a request without forwarded headers is never rewritten, so `scope["client"]` is then the raw TCP peer. The guide still tells Kenneth to start uvicorn with `--no-proxy-headers` and never to set `FORWARDED_ALLOW_IPS=*`; the guard does not depend on either.
- Tests (each failing first): inactive mode with `X-Forwarded-For` / `Forwarded` / `X-Real-IP` from loopback -> 403, same request without those headers -> unchanged; only `MOBILE_EDGE_SECRET` set (shorter than 32) -> startup error; only `WEBAUTHN_RP_ID` set without secret -> startup error; secret unset + mobile settings present -> startup error; secret shorter than 32 -> startup error; wrong secret value; edge header missing with `X-Forwarded-For` from a loopback peer and from a LAN-trusted peer -> 403; same with `Host: api.<domain>`; request with `X-Forwarded-For: 127.0.0.1` from an untrusted peer -> 403; no mobile setting at all -> behaviour identical to today.

| Request | Rule |
|---|---|
| Direct, no forwarded header, `Host` not `MOBILE_API_HOST`, client IP in `MOBILE_TRUSTED_NETS` (CIDR list; default loopback only) | Passes as today (desktop, localhost). |
| Direct, with a forwarded header or `Host` = `MOBILE_API_HOST` (secret missing or wrong) | **Refused 403**, whatever the source. |
| Direct, any other source (e.g. a VPN client reaching the LAN address `:8000` straight, bypassing Caddy) | **Refused 403**, so the VPN cannot be used to skip the passkey. |
| Edge, path in the open list: `GET /health`, `/api/mobile-auth/*` | Passes without a session (the auth ceremonies themselves). |
| Edge, no or invalid/expired session cookie | **401** (websocket: close 4401 before accept). |
| Edge, valid session, method other than GET / HEAD / OPTIONS | **403 read-only** (not for the open list). |
| Edge, valid session, path under `/settings/credentials`, `/broker`, `/auto-trade` (any method) | **403**. |
| Edge, valid session, GET on anything else, websockets `/ws/alerts` and the chart socket | Passes. |

Rules are checked in this order. The deny and read-only lists are applied by **path prefix after normalisation** (decoded, no `//` or `..` tricks), and a test enumerates every route to prove that every route with a non-GET method and every route under the denied prefixes is refused for an edge request with a valid session. **Enumeration (plan audit r1 F3):** `app.routes` is not a flat list on this FastAPI (38 of 42 top-level entries are `_IncludedRouter` objects without `.path`/`.methods`; a flat loop would see only the docs routes and pass vacuously). The test recurses through `_IncludedRouter.original_router.routes` by reusing `_iter_api_routes` from `backend/tests/test_request_finite_inventory.py` (moved to a shared test helper), and also covers the websocket routes and the plain `Route`s. It asserts the enumerated route count is at least 100 (168 leaf routes today) and that it includes routes under `/broker`, `/auto-trade` and `/settings/credentials`, so an empty or truncated walk is a test failure. It must pass on the FastAPI version pinned in `requirements.txt` and on the one installed in dev. `MOBILE_TRUSTED_NETS` default is loopback only: when Kenneth turns the feature on he lists his LAN subnet(s) (the guide says so, and that the WireGuard subnet must **not** be in the list). A startup log line prints the effective policy (never the secret).

The guard is added **between** `NonFiniteJsonGuard` and `CORSMiddleware` in `create_app()` (CORS stays outermost, so a 401/403 from the guard still carries the CORS headers and the phone page can read it).

CORS: the app origin `https://app.<domain>` is added through the existing `CORS_EXTRA_ORIGINS`; no code change except that `allow_headers` already covers everything needed.

### 2. Passkeys and sessions (backend)
- Library: `webauthn` (py_webauthn), pinned in `requirements.txt`. Settings: `WEBAUTHN_RP_ID`, `WEBAUTHN_ORIGIN` (`https://app.<domain>`), `MOBILE_SESSION_DAYS` (default 14).
- Tables: `mobile_passkeys(id, credential_id unique, public_key, sign_count, label, created_at, last_used_at)`, `mobile_sessions(token_hash pk, credential_id, created_at, expires_at)`, `mobile_enrol_codes(code_hash pk, expires_at, used_at)`. Only SHA-256 of a session token or code is stored.
- Endpoints (`/api/mobile-auth`): `POST register/begin` and `register/finish` (both require a valid unused enrolment code; `finish` marks the code used in the **same transaction** as the credential insert; the code is single use even under two simultaneous requests: conditional `UPDATE ... WHERE used_at IS NULL`, row count checked), `POST login/begin` and `login/finish` (verifies signature, requires `sign_count` to increase when non-zero, issues the session), `GET session` (valid or 401), `POST logout`. Challenges live in memory with a 5-minute TTL (single worker, as the existing `WEB_CONCURRENCY` guard already assumes). Failed code or login attempts are rate limited (5 per minute per source) so a 6-digit code cannot be brute-forced inside its 10-minute life.
- Session cookie: random 32 bytes, `HttpOnly; Secure; SameSite=Lax`, host-only on `api.<domain>` (a same-site cross-origin credentialed fetch carries it; websockets carry it too). The ceremonies check the `Origin` header equals `WEBAUTHN_ORIGIN`.
- CLI `python -m app.cli.mobile_auth` run on the mini PC from `backend/` (**it must reach the same database as the running backend**, plan audit r1 F1: only `main.py` calls `load_dotenv()` and `config.py` defaults `DATABASE_URL` to `./dev.db`, so a bare CLI would talk to a different file). The CLI calls `load_dotenv()` before importing settings, exactly as `main.py` does; before any action it prints the effective database dialect and host/file and refuses to run if the URL is the SQLite default while a root `.env` exists with another URL; it **creates no tables** (missing tables -> error "start the backend once"); `reset` re-counts passkeys, sessions and codes after its commit and exits non-zero unless all three are 0. Commands: `enrol` (prints a 6-digit code valid 10 minutes), `list`, `reset` (deletes every passkey, session and code in one transaction). There is no network path that creates or removes a passkey without the code or the console.

### 3. API contract for the phone app (#719 builds against this)
All under `/api/mobile-auth`, JSON. `POST register/begin` `{code}` -> WebAuthn creation options (py_webauthn `options_to_json`); `POST register/finish` `{code, label, credential}` -> `{ok}`; `POST login/begin` `{}` -> request options; `POST login/finish` `{credential}` -> `{ok}` and `Set-Cookie`; `GET session` -> `{ok, credentialCount}` or 401; `POST logout` -> `{ok}`; `GET passkeys` (valid session) -> list of `{id, label, createdAt, lastUsedAt}` (never keys). Errors are `{detail}` with 400 (bad ceremony), 401 (no session), 403 (guard), 429 (rate limit).


### 4. Setup guide (docs)
`docs/mobile/SETUP.md` and `docs/mobile/Caddyfile.example`: **order matters, and the guide's first step is: write `.env` (including `MOBILE_EDGE_SECRET`), restart the backend, check the startup policy line, only then install/start Caddy**; what Kenneth does (domain on Cloudflare DNS, two A records `app.` and `api.` to the mini PC's private IP, fixed LAN IP, Firewalla Purple WireGuard server, Firewalla DNS rebinding allowance or local DNS override for the two names, a Firewalla rule so VPN clients cannot reach ports 3001/8000 directly, Caddy with the Cloudflare DNS module as a Windows service (upstream `127.0.0.1:8000` for `api.`, `127.0.0.1:3001` for `app.`, never the LAN address; uvicorn with `--no-proxy-headers`), the `.env` values, a smoke-test checklist with `curl` against `api.<domain>` (no session -> 401, `/health` -> 200, write -> 403 after login), first enrolment walk-through with the CLI, the reset command. The exact variable list: `MOBILE_EDGE_SECRET` (32+ random characters, identical in `.env` and the Caddyfile `header_up`), `MOBILE_API_HOST`, `MOBILE_TRUSTED_NETS`, `WEBAUTHN_RP_ID`, `WEBAUTHN_ORIGIN`, `MOBILE_SESSION_DAYS`, `CORS_EXTRA_ORIGINS`. The sections about the phone app (frontend variable `MOBILE_API_BASE_URL`, Chrome install, Xiaomi battery and Autostart settings, passkey registration on the phone) are added by #719; the guide marks them "added with the phone app". `CLAUDE.md` gets a short "Mobile access (backend)" section naming the guard, the CLI and the variables.

## Tickets

Each ticket ends green and is built test-first. Sequential (T2 needs T1's session lookup).

| # | Ticket | Blocked by | Size / cx |
|---|---|---|---|
| T1 | Passkey core: models, Alembic migration (SQLite + Postgres tested), SQLite bootstrap, `mobile_auth` service and router, CLI (`enrol`/`list`/`reset`, loads the root `.env`, subprocess test), settings, `webauthn` pin, `ws_alerts` docstring | - | M / 3 |
| T2 | `MobileAuthGuard` + startup policy log + `.env` example keys; route-enumeration tests; end-to-end ceremony test through the real app | T1 | M / 3 |
| T3 | `docs/mobile/SETUP.md`, `Caddyfile.example`, `CLAUDE.md` section | T2 | S / 1 |
| T4 | Coordinator ticket: `git merge origin/main`, full checks, code audit, PR | all | - |

Disjoint-file check: T1 and T2 own backend files (T2 only edits `main.py`, `config.py` and adds `mobile_auth_guard.py` plus tests); T3 only docs. `PROJECT_STATE.json` is the coordinator's alone.

## Verification the coordinator runs (not an implementer's say-so)
- CLI reach test: the CLI run as a **subprocess** with `cwd=backend` and the database URL supplied only through a root-style `.env` (no env var) acts on that database (`enrol` code visible to the app, `reset` empties it); with no `.env` and the SQLite default it refuses when a different URL is configured elsewhere.
- `cd backend && pytest` (Python 3.11); `cd frontend && npm run typecheck && npm run test` (nothing changes there; run to prove it).
- End-to-end ceremony test of the guard against the real app: `enrol` code -> register -> login -> read -> write refused -> `reset` -> read refused. The WebAuthn assertion is produced by a software authenticator in the test (a test key pair signing the challenge), not mocked verification.
- Migration up/down on SQLite and on Postgres (the repo's existing migration test pattern).

## Needs Kenneth before final acceptance (cannot be done by an agent)
Everything in the guide: domain, Cloudflare DNS, Firewalla WireGuard, Caddy on the mini PC, the real passkey on the phone. The agent proves the backend with software authenticators and lists these as manual checks in the PR; it does not mark them done.

## State / audit
`PROJECT_STATE.json`: `phases[]` entry `MOBILE-P1A-ACCESS-BACKEND` (`tracking_issue: 753`, branch `board/mobile-p1a-access-backend-9da0dc81`, size L, complexity 3), `active_phase` set to it; the old combined entry `MOBILE-P1-ACCESS-READONLY` stays (it is #719, now P1b, status `not_started`). Plan audit (fresh gate-auditor, cap 3) before tickets are cut; code audit once over `origin/main..<branch>` (cap 3).
