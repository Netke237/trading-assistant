# MOBILE-P1-ACCESS-READONLY (#719, now the phone half P1b) - DRAFT carried over from the combined plan (draft 4)

> **Status 2026-12-01: not an audit target yet.** Kenneth split the combined plan: sections 1, 2, 8 (backend guard, passkeys, guide) moved to `2026-12-01-mobile-p1a-access-backend-plan.md` (#753). The sections below are the combined plan's text, audited in plan rounds 1-3 (round-3 fix R3-F1 not independently audited; Kenneth opened a new plan stage for one more round). It is **re-planned against the built P1a API** when #719 is taken, and that plan gets the extra round. Sections 1, 2 and the setup guide belong to P1a; T1, T2, T8 below are P1a tickets.

Board item #719 (it is the tracking issue). Scope and acceptance are in the item body. Kenneth's answers (comment 2026-12-01, "I agree with all the recommendations Q1 to Q5") fix these decisions:

| Q | Decision |
|---|---|
| Q1 | **Two hostnames.** `app.<domain>` = the Next.js app, `api.<domain>` = the backend, both resolving to the mini PC's private IP; Caddy terminates HTTPS. Phone screens read the API address at runtime; the desktop keeps its build-time address, untouched. |
| Q2 | **The backend verifies the passkey** (WebAuthn) and issues a session. Requests arriving through Caddy (`api.<domain>`) without a session are refused. Desktop and localhost traffic stay unauthenticated as today. |
| Q3 | First passkey is enrolled with a **one-time code created on the mini PC**; Kenneth registers two (phone + spare); a lost phone is fixed by a **reset command run on the mini PC**. |
| Q4 | **Web Push is not in P1**; it moves to #720 (first consumer: "scan done"). P1 keeps Telegram plus the in-app alert list. |
| Q5 | DNS-01 certificates through **Cloudflare DNS** (Caddy `caddy-dns/cloudflare`). |

Out: scan jobs from the phone (#720), any order placement (P3/P4), Analysis deep-dive, Pre-Breakout actions, Web Push, any change to the shared-state stores (#723 is merged; P1 only reads them).

## Gate exposure (`audit_rule`)
- **A wrong order or a wrong write reaching the broker or the data.** The mobile surface is read-only. If the guard failed open, a phone session (or anyone on the VPN) could call `/broker/*`, `/auto-trade/*` or a portfolio write. This is the gate item of the phase; it is tested over **every registered route**, not a sample.
- **A stale number shown as live.** The offline snapshot must never look current: every value rendered from it carries the snapshot's "as of" time, and P&L is never recomputed from stale quotes and shown as live.
- **Corrupt persisted data.** Three new tables (passkeys, sessions, enrolment codes): one-time codes must be single use under concurrent requests; a sign-count regression must reject the login; `reset` must remove sessions together with passkeys.
- Not gate-level (logged, not fixed in-branch): visual polish, wording, Xiaomi battery behaviour.

## Facts found in the code (so tickets do not re-derive them)
- Backend routes have no common prefix (`/api/...`, `/chart`, `/broker`, `/auto-trade`, `/settings`, `/regime`, `/health`, websockets `/ws/alerts` and the chart socket). `/ws/alerts` states in its docstring that it has no auth because the app is localhost-only; this phase is the "needs real auth before it is reachable beyond localhost" case that note names, so that docstring is updated.
- `main.py` `create_app()` adds `NonFiniteJsonGuard`, then `CORSMiddleware` (last added = outermost). `config.py` already has `CORS_EXTRA_ORIGINS` (explicit origins, `allow_credentials=True`). `POST /settings/credentials` stores broker secrets.
- New tables follow the P0 pattern: model in `backend/app/models/`, Alembic migration in `backend/migrations/`, and for SQLite the additive bootstrap in `lifespan` (like `ScanReportBase`).
- The frontend bakes the address in at build time: `API_BASE_URL` in `lib/api.ts` and private copies of `process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'` in `alertStore.ts`, `chartAlertStore.ts`, `chartWS.ts` (also derives the `ws://` base), `drawingStore.ts`, `performanceStore.ts`, `portfolioStore.ts`, `app/(frame)/settings/page.tsx`; `brokerAttempts.ts` and `stockScan.ts` import `API_BASE_URL`.
- `app/layout.tsx` wraps every route in `StoreHydration` (rehydrates and loads ~12 desktop stores, some of which may write) and `MinWidthGate` (overlay under 1280 px) and `ThemeProvider` (theme from the persisted store). All three would break or pollute a phone app. `(frame)/layout.tsx` is desktop-only and does not apply to a new route group.
- There is no `frontend/public` folder yet.
- `fetch` calls in the stores do not set `credentials`; a cross-origin call from `app.` to `api.` therefore sends no cookie unless the call is made with `credentials: 'include'`.

## Design

### 1. Edge classification and the auth guard (backend)
New pure-ASGI middleware `MobileAuthGuard` (`backend/app/mobile_auth_guard.py`), covering `http` and `websocket` scopes, **inactive only when no mobile setting is present at all** (then behaviour is byte-identical to today; there is a test); with any mobile setting present it is active and the startup rules below apply.

A request is an **edge request** iff it carries header `X-Bamendjou-Edge` equal to `MOBILE_EDGE_SECRET` (constant-time compare). Caddy sets that header with `header_up` on every request it proxies, which replaces anything the client sent. Everything else is **direct**.

**Fail closed (plan audit r1 F1).**
- *Startup refusal.* If any mobile setting is present (`WEBAUTHN_RP_ID`, `WEBAUTHN_ORIGIN`, `MOBILE_TRUSTED_NETS`, `MOBILE_API_HOST`) and `MOBILE_EDGE_SECRET` is empty or shorter than 32 characters, `create_app()` raises and the backend does not start. The router `/api/mobile-auth` is mounted only when the secret is valid. So "Caddy and passkeys configured but the secret missing" can never run as an unauthenticated API.
- *Proxy marks without the secret are refused.* A **direct** request that carries any of `X-Forwarded-For`, `X-Forwarded-Host`, `Forwarded`, `X-Real-IP`, or whose `Host` equals `MOBILE_API_HOST` (the `api.<domain>` name), is answered **403 even from a trusted source**. This covers a wrong or missing `header_up` secret in the Caddyfile, a second site block without it, or a Caddy upstream on the LAN address: such a request is refused, never treated as the desktop.
- *Which IP.* The trusted-network test uses the ASGI `scope["client"]`. uvicorn's default `ProxyHeadersMiddleware` rewrites it from `X-Forwarded-For` for a loopback peer, but the rule above makes that rewrite irrelevant: any request that carried a forwarded header and lacks the edge secret is already refused, and a request without forwarded headers is never rewritten, so `scope["client"]` is then the raw TCP peer. The guide still tells Kenneth to start uvicorn with `--no-proxy-headers` and never to set `FORWARDED_ALLOW_IPS=*`; the guard does not depend on either.
- Tests (each failing first): secret unset + mobile settings present -> startup error; secret shorter than 32 -> startup error; wrong secret value; edge header missing with `X-Forwarded-For` from a loopback peer and from a LAN-trusted peer -> 403; same with `Host: api.<domain>`; request with `X-Forwarded-For: 127.0.0.1` from an untrusted peer -> 403; no mobile setting at all -> behaviour identical to today.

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

Rules are checked in this order. The deny and read-only lists are applied by **path prefix after normalisation** (decoded, no `//` or `..` tricks), and a test enumerates `app.routes` to prove that every route with a non-GET method and every route under the denied prefixes is refused for an edge request with a valid session. `MOBILE_TRUSTED_NETS` default is loopback only: when Kenneth turns the feature on he lists his LAN subnet(s) (the guide says so, and that the WireGuard subnet must **not** be in the list). A startup log line prints the effective policy (never the secret).

The guard is added **between** `NonFiniteJsonGuard` and `CORSMiddleware` in `create_app()` (CORS stays outermost, so a 401/403 from the guard still carries the CORS headers and the phone page can read it).

CORS: the app origin `https://app.<domain>` is added through the existing `CORS_EXTRA_ORIGINS`; no code change except that `allow_headers` already covers everything needed.

### 2. Passkeys and sessions (backend)
- Library: `webauthn` (py_webauthn), pinned in `requirements.txt`. Settings: `WEBAUTHN_RP_ID`, `WEBAUTHN_ORIGIN` (`https://app.<domain>`), `MOBILE_SESSION_DAYS` (default 14).
- Tables: `mobile_passkeys(id, credential_id unique, public_key, sign_count, label, created_at, last_used_at)`, `mobile_sessions(token_hash pk, credential_id, created_at, expires_at)`, `mobile_enrol_codes(code_hash pk, expires_at, used_at)`. Only SHA-256 of a session token or code is stored.
- Endpoints (`/api/mobile-auth`): `POST register/begin` and `register/finish` (both require a valid unused enrolment code; `finish` marks the code used in the **same transaction** as the credential insert; the code is single use even under two simultaneous requests: conditional `UPDATE ... WHERE used_at IS NULL`, row count checked), `POST login/begin` and `login/finish` (verifies signature, requires `sign_count` to increase when non-zero, issues the session), `GET session` (valid or 401), `POST logout`. Challenges live in memory with a 5-minute TTL (single worker, as the existing `WEB_CONCURRENCY` guard already assumes). Failed code or login attempts are rate limited (5 per minute per source) so a 6-digit code cannot be brute-forced inside its 10-minute life.
- Session cookie: random 32 bytes, `HttpOnly; Secure; SameSite=Lax`, host-only on `api.<domain>` (a same-site cross-origin credentialed fetch carries it; websockets carry it too). The ceremonies check the `Origin` header equals `WEBAUTHN_ORIGIN`.
- CLI `python -m app.cli.mobile_auth` run on the mini PC: `enrol` (prints a 6-digit code valid 10 minutes), `list`, `reset` (deletes every passkey, session and code in one transaction). There is no network path that creates or removes a passkey without the code or the console.

### 3. Runtime API address (frontend lib)
`frontend/lib/apiBase.ts`: `getApiBase()` returns a runtime override if one was set, else `process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'` (the exact current default), and `getWsBase()`. All eight sites above call it lazily instead of capturing a constant at import time; `API_BASE_URL` stays exported (as a getter-backed value) for its two importers. The desktop never sets an override, so its behaviour is unchanged; a test per converted site proves both the default and the override.

### 4. PWA shell (frontend)
- **One route, hash-routed.** `app/(mobile)/m/page.tsx` renders `<MobileApp/>`, a client component with an internal tab router on the URL hash (`#/home`, `#/portfolio`, `#/watch`, `#/more`, `#/chart/AAPL`, `#/enrol`). One cached document is therefore always enough offline, and no server round trip is needed to change tab.
- `app/(mobile)/m/layout.tsx` is a **server component**: it reads `process.env.MOBILE_API_BASE_URL` at request time (`dynamic = 'force-dynamic'`, so not frozen at build) and passes it to a client `<ApiBaseInit/>` that calls `setApiBase()` during render, before any child effect runs. Missing variable → the unlock screen shows "Phone API address not configured" and nothing else loads. It also sets `metadata.manifest`, `viewport` (initial scale, no width gate) and the apple/Android meta tags.
- The three global wrappers get a path test, nothing else changes for the desktop: `MinWidthGate` renders children only for paths starting `/m`; `StoreHydration` and the `ThemeProvider` effects skip on `/m` (the phone has its own `MobileHydration`, ticket 6a, which loads only the stores the screens read, all by GET).
- Theme follows the system: a `MobileThemeSync` sets `data-theme` from `prefers-color-scheme` and listens for changes; it never writes the persisted theme store.
- `public/m/manifest.webmanifest` (`start_url: /m`, `scope: /m`, `display: standalone`, theme/background colours), icons 192/512 plus maskable generated by a committed script (`frontend/scripts/make-mobile-icons.py` or `.mjs`), reproducible. `public/m-sw.js` registered with `{ scope: '/m' }` (served from the site root so its maximum scope can be `/m`). Service worker: precache the `/m` document and the hashed `_next/static` files it names on first load (cache-first for `_next/static`, network-first with cache fallback for the `/m` document), **never** cache or intercept any request whose origin is not its own (so every API call, including the credentialed ones, is untouched), versioned cache name, old caches deleted on activate.
- `lib/mobile/mobileFetch.ts`: installed once by `ApiBaseInit`, wraps `window.fetch` so that a request whose URL starts with the runtime API address is sent with `credentials: 'include'` (the stores never set it). Requests to any other URL are passed through untouched.

### 5. Unlock (frontend)
- `lib/mobile/passkey.ts`: browser ceremonies against the endpoints above. `<UnlockGate>` wraps every screen: states `checking` → `locked` (button "Unlock", runs the authentication ceremony with `userVerification: 'required'`) → `unlocked`. After a successful unlock the page reloads once so every store hydrates with the session cookie. A 401 at any time returns the app to `locked`.
- `#/enrol`: asks for the 6-digit code, registers the passkey with a label ("Xiaomi 13T Pro"), then explains how to add the spare. Reachable only while locked.
- **Offline unlock** (the VPN can be down, the app must still open its snapshot): when the server cannot be reached, the gate runs `navigator.credentials.get` against the stored credential id with a local random challenge and `userVerification: 'required'`, i.e. the phone's own biometric prompt. This is a **UI gate**: the server cannot verify it, and the snapshot sits in the phone's normal browser storage, protected by the phone's own lock screen. The screen says so ("Offline — unlocked on this phone only"). A rejected passkey (`reset`) clears the snapshot on the next online contact.

### 6. Screens (read-only)
All screens read the existing stores, types and `lib/api.ts`; no new backend data endpoints.

**One rule for every number (plan audit r1 F3).** A value shown on a phone screen comes from `useMobileData(part)`, never straight from a store field. Its live value is the store state **only after a successful fetch in this page session**: `MobileHydration` does **not** call `persist.rehydrate()` on any store that holds quote- or P&L-derived numbers (notably `portfolioStore`, whose `positions` persist `currentPrice`/`pnlDollar`/`pnlPct` under `bamendjou-portfolio-v1`), and treats a store's `lastSyncFailedAt` newer than its last success, or no success yet, as "not live" (`source` falls to `snapshot`/`none`, with the banner). `syncFromBackend` keeping the old `positions` after a failed sync therefore never reaches the screen as live. Test: a sync succeeds, the next one fails -> the screens show the snapshot banner with the first sync's `asOf`, not live values; a persisted `bamendjou-portfolio-v1` payload in localStorage is never shown on `/m`.
- **Home**: regime banner (`GET /api/regime`), portfolio P&L (positions fetched this session through `useMobileData`; the same P&L helper the desktop uses, never a new formula), active alerts (`GET /api/alerts`), backend health (`/health` and `GET /api/config/health`).
- **Portfolio**: positions list (symbol, side, size, entry, last, P&L, stop), tap for a detail sheet and "Open chart". No edit, close or order control exists.
- **Watch**: watchlist rows, watched contracts, alert rules (read-only), the last 50 alerts.
- **More**: risk limits and alert delivery config (read-only, from their stores, shown only when the store is `ready`; `loading`/`unavailable` is shown as such, never a default), config health, data sources (`GET /api/data-sources`), the passkey list, **Lock now**.
- **Chart** (`#/chart/<symbol>`): a phone chart with `lightweight-charts` over the existing candle endpoint, intervals 1D and 1H, no drawing tools, no alert creation.

### 7. Offline snapshot (frontend)
`lib/mobile/snapshot.ts`: one IndexedDB record (key `bamendjou:mobile-snapshot`, `version: 1`, colon form) shaped `{ version, parts: { positions, watchlist, contracts, regime, lastScan, alerts: { data, asOf } } }` (the alerts part holds the last 50). **`asOf` is stored per part**, set to the **request start time** of that part's own successful GET (captured before `fetch` is called, as `portfolioStore.syncFromBackend` already does with `fetchStartedAt`; never the time the promise resolved) and to nothing else; a failed endpoint leaves that part's `data` **and** `asOf` untouched and the other parts are updated independently. There is no record-level time. A hook `useMobileData(part)` returns `{ data, asOf, source: 'live' | 'snapshot' | 'none' }` where `asOf` is that part's; `live` means "this page session has had a successful GET of this part, no later failure, **and that success is younger than `LIVE_MAX_AGE_MS` = 90 000 ms** (3 poll intervals)" - measured from that request start time and evaluated on every render by a 15-second tick **and immediately on `visibilitychange` and `online`** (they force a re-render), so a part that simply stops being fetched falls out of `live` by itself. Otherwise `snapshot` (with that part's own `asOf`) or `none`. **Refresh (plan audit r2 R2-F1).** While the page is visible each part is re-fetched every 30 s (the desktop `portfolioStore` cadence; the timer pauses while hidden), and immediately on `visibilitychange` (to visible) and on the `online` event. A fetch that fails marks the part not live at once. **Every** screen section also prints "Synced hh:mm" (that part's `asOf`) next to its numbers even when `live`, as the desktop's `lib/syncStatus.ts` does. Every screen shows, per section, the banner "<part> as of <local time>" whenever `source === 'snapshot'`. Tests: a fetch starts at t0, is held pending for 3 h under a fake clock and then resolves -> `source` is `snapshot` with the banner, the printed "Synced" is t0, not the resolve time (plan audit r3 R3-F1; **this fix is not independently audited, the plan-stage cap was reached**); succeed at t0, advance the clock past 90 s with no fetch and no failure -> `source` is `snapshot` and the banner shows (no `live`); app hidden for hours then shown -> an immediate refetch runs and until it succeeds the banner shows; regime GET succeeds while positions and alerts GETs fail -> positions and alerts show their old `asOf`, never the regime's. P&L and any value derived from live quotes are **not recomputed** from a snapshot: positions show their stored numbers with the as-of time. Unknown version or malformed object → treated as `none`, never partially rendered. The snapshot is cleared on Lock now and on a 401 caused by a reset.
"Orders blocked offline": the mobile tree has no order control at all (read-only phase). A static test fails the build if any module under `app/(mobile)` or `components/mobile` imports a broker, auto-trade, order-dialog or mutating-store module, and a network test mounts every screen and asserts that only GET requests (plus the `/api/mobile-auth/*` ceremonies) are made.

### 8. Setup guide (docs)
`docs/mobile/SETUP.md` and `docs/mobile/Caddyfile.example`: what Kenneth does (domain on Cloudflare DNS, two A records to the mini PC's private IP, fixed LAN IP, Firewalla Purple WireGuard server, Firewalla DNS rebinding allowance or local DNS override for the two names, a Firewalla rule so VPN clients cannot reach ports 3001/8000 directly, Caddy with the Cloudflare DNS module as a Windows service (upstream `127.0.0.1:8000`, never the LAN address; uvicorn with `--no-proxy-headers`), the `.env` values, Chrome install, Xiaomi: battery "No restrictions" and Autostart for Chrome), the exact variable list (`MOBILE_EDGE_SECRET` (32+ random characters, identical in `.env` and the Caddyfile `header_up`), `MOBILE_API_HOST`, `MOBILE_TRUSTED_NETS`, `WEBAUTHN_RP_ID`, `WEBAUTHN_ORIGIN`, `MOBILE_SESSION_DAYS`, `CORS_EXTRA_ORIGINS`, frontend `MOBILE_API_BASE_URL`), the first-enrolment walk-through, the reset command, and a smoke-test checklist. `CLAUDE.md` gets a short "Mobile" section naming the route, the guard and the variables.

## Tickets

Each ticket is one layer or about 500 lines, ends green (typecheck / tests), and is built test-first. Sequential unless noted; edges are native blocked-by links.

| # | Ticket | Layer | Blocked by | Size / cx |
|---|---|---|---|---|
| T1 | Passkey core: models, Alembic migration, SQLite bootstrap, `mobile_auth` service and router, CLI (`enrol`/`list`/`reset`), settings, `webauthn` pin, `ws_alerts` docstring | backend | — | M / 3 |
| T2 | `MobileAuthGuard` + startup policy log + `.env` example keys; route-enumeration tests | backend | T1 | M / 3 |
| T3 | `apiBase.ts` and conversion of the eight call sites; tests per site | frontend lib | — | S / 2 |
| T4 | PWA shell: route, layout, `ApiBaseInit`, `mobileFetch`, manifest, icons + script, service worker + registration, wrapper bypasses (`MinWidthGate`, `StoreHydration`, theme), tab bar and hash router with empty screens | frontend | T3 | M / 3 |
| T5 | Unlock: `passkey.ts`, `UnlockGate`, `#/enrol`, offline unlock, lock/401 handling | frontend | T1, T4 | M / 3 |
| T6a | `MobileHydration` + Home + More screens | frontend | T5 | M / 2 |
| T6b | Portfolio + Watch screens + phone Chart | frontend | T6a | M / 3 |
| T7 | Offline snapshot, `useMobileData`, as-of banners, read-only static + network tests | frontend | T6b | M / 3 |
| T8 | `docs/mobile/SETUP.md`, `Caddyfile.example`, `CLAUDE.md` Mobile section | docs | T2, T4 | S / 1 |
| T9 | Coordinator ticket: integrate, `git merge origin/main`, full checks, manual-check list, code audit, PR | — | all | — |

Disjoint-file check: T1/T2 own backend files; T3 owns the eight `lib` files; T4 owns new mobile files plus three small wrapper edits (`MinWidthGate`, `StoreHydration`, `ThemeProvider`) that no other ticket touches; T5-T7 only add files under `components/mobile/` and `lib/mobile/` plus the tab registry and `MobileApp` (serialized by the chain). `PROJECT_STATE.json` is the coordinator's alone.

## Verification the coordinator runs (not an implementer's say-so)
- `cd backend && pytest` (Python 3.11), `cd frontend && npm run typecheck && npm run test`.
- A headless-Chromium check (Playwright, in `frontend/e2e`) that the `/m` page serves a valid manifest, registers the service worker, is controlled by it, and loads its shell with the network switched off.
- An end-to-end ceremony test of the guard against the real app: `enrol` code → register → login → read → write refused → `reset` → read refused.

## Needs Kenneth before the final acceptance (cannot be done by an agent)
The acceptance items "installs from Chrome on Android over the VPN with a valid certificate", "passkey/biometric unlock on the phone" and the push-free alert path are verified only on the real phone after Kenneth's setup (domain, Firewalla WireGuard, Caddy, Xiaomi settings). The agent lists these as manual checks in the PR; it does not mark them done.

## State / audit
`PROJECT_STATE.json`: new `phases[]` entry `MOBILE-P1-ACCESS-READONLY` (`tracking_issue: 719`, branch `board/mobile-p1-access-readonly-560e69aa`, size L, complexity 3), `active_phase` set to it. Plan audit (fresh gate-auditor, cap 3) before tickets are cut; code audit once over the integrated diff `origin/main..<branch>` (cap 3). **Known risk:** the integrated diff is two layers (backend auth + guard, frontend PWA) and larger than the ~500-line-per-layer guidance in `audit_rule`; if code round 3 is not clean the phase stops and Kenneth decides how to split it.
