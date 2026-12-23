# Mobile access - setup guide

This guide puts the backend behind a passkey so a phone on your own VPN can
read it from outside the mini PC. The phone is read-only except nine writes (start or
cancel a saved scan, turn push notifications on or off, and the five paper-order calls
under `/api/phone-orders`). Steps 1-6 cover the mini PC side
(backend, Caddy, DNS, Firewalla, enrolment codes). Steps 7-10 cover the phone
app (the `/m` page of the frontend, installed from Chrome), followed by what it
shows, how it behaves offline and what it cannot do.

Everything here is opt-in. With none of the variables below set, the desktop
works exactly as it always has (one exception: see "What the backend does").

Placeholders: `<domain>` is your domain (for example `example.com`),
`<lan-ip>` is the mini PC's fixed LAN IP, `<lan-subnet>` is your LAN as a CIDR
(for example `192.168.1.0/24`). Commands are Windows PowerShell 5.1 and run on
the mini PC unless said otherwise. Use `curl.exe` (in PowerShell 5.1 plain
`curl` is a different command).

## How it fits together

```
phone --WireGuard--> Firewalla Purple --> mini PC :443  (Caddy, HTTPS)
                                              |-- app.<domain> -> 127.0.0.1:3001  (Next.js)
                                              '-- api.<domain> -> 127.0.0.1:8000  (backend)
                                                    adds header X-Bamendjou-Edge: <secret>
```

- Both names resolve (public DNS at Cloudflare) to the mini PC's private LAN
  IP. They are reachable only from the LAN or through the VPN.
- Caddy sets `X-Bamendjou-Edge` on every request it proxies to the backend. The
  backend treats a request carrying the right secret as an **edge request** and
  lets it through only with a passkey session, read-only except the nine phone writes below.
- Anything else reaching the backend directly is either the desktop/LAN (as
  before) or refused.

## What the backend does (so you know what to expect)

Read from `backend/app/mobile_auth_guard.py`. The guard is a plain ASGI
middleware for HTTP and websockets.

| Request | Result |
|---|---|
| No `MOBILE_*` / `WEBAUTHN_*` variable anywhere (inactive) | Unchanged from today, except a request carrying `X-Forwarded-For`, `X-Forwarded-Host`, `Forwarded` or `X-Real-IP` is refused 403. So a Caddy started before `.env` exists cannot present proxied traffic as the desktop. |
| Active, no edge secret, but a forwarded header or `Host` = `MOBILE_API_HOST` | 403, even from a trusted address (a wrong `header_up`, a second site block without it, a LAN-address upstream). |
| Active, no edge secret, peer on loopback or in `MOBILE_TRUSTED_NETS` | Passes as today (desktop, localhost, your LAN). |
| Active, no edge secret, any other peer (for example a VPN client going straight to `<lan-ip>:8000`) | 403. |
| Edge, `GET`/`HEAD /health`, anything under `/api/mobile-auth` | Passes without a session (the login ceremonies). |
| Edge, no or expired session | 401 (websocket: closed with 4401). |
| Edge, session, path under `/settings/credentials`, `/broker`, `/auto-trade`, `/api/stock-scan` | 403, any method. This is checked first, so nothing below can rescue a denied path. |
| Edge, session, exactly `POST /api/scan-jobs`, `POST /api/scan-jobs/{id}/cancel` (id = 32 lowercase hex), `POST /api/push/subscribe`, `DELETE /api/push/subscribe` | Passes: the four scan and push writes (start or cancel a saved scan, turn push notifications on or off). Matched on the exact path as received, which must already be in normal form (no `//`, `.`, `..`, trailing slash, or `root_path` prefix), and on the exact method; a near miss is a 403 like any other write. |
| Edge, session, exactly `POST /api/phone-orders/exit-methods`, `/api/phone-orders/preview`, `/api/phone-orders/confirm`, `POST /api/phone-orders/{rec_id}/cancel`, `POST /api/phone-orders/{rec_id}/reconcile` (rec_id = `REC-` + 13 digits + `-` + 4 of A-Z0-9) | Passes: the five paper-order writes (see "Paper orders"), same exact-path and exact-method matching. The router checks the session and the `Origin` again, and `/confirm` needs a fresh passkey check. `/broker` stays denied. |
| Edge, session, any other method except GET/HEAD/OPTIONS | 403 read-only. |
| Edge, session, GET on anything else (including `/ws/alerts`) | Passes. |

Startup rules:

- If **any** environment variable starting `MOBILE_` or `WEBAUTHN_` exists (even
  an empty one), the guard is active and the backend **refuses to start**
  unless `MOBILE_EDGE_SECRET` is at least 32 characters. This is deliberate: it
  can never run "configured but open".
- The passkey login endpoints (`/api/mobile-auth/...`) are mounted only when the
  secret is valid **and** `WEBAUTHN_RP_ID` and `WEBAUTHN_ORIGIN` are both set.
  With the secret set but `WEBAUTHN_*` missing, the guard is active and login
  is unavailable: every request from outside is refused (fail-closed), and the
  log says so with a warning.
- The backend logs one policy line at startup (never the secret).

## Step 1 - write `.env`, restart the backend, check the policy line (do this FIRST)

Order matters. Do **not** install or start Caddy before this step is done and
the log line is verified.

1. Generate the edge secret (32 random bytes as 64 hex characters):

   ```powershell
   $b = New-Object byte[] 32
   [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
   ($b | ForEach-Object { $_.ToString('x2') }) -join ''
   ```

   Keep the value; it goes into `.env` now and into the Caddy service
   environment in step 4. Never commit it.

2. Add these to the repo-root `.env` (the file the backend already loads; the
   keys are also listed, commented, in `.env.example`):

   | Variable | Value | Notes |
   |---|---|---|
   | `MOBILE_EDGE_SECRET` | the 64-character value from above | 32+ characters or the backend will not start. Identical to the Caddyfile `header_up` value. |
   | `MOBILE_API_HOST` | `api.<domain>` | The name Caddy serves for the API. A request for it that lacks the secret is refused. |
   | `MOBILE_TRUSTED_NETS` | `<lan-subnet>` | Comma-separated CIDRs allowed to reach the backend directly (for example other PCs on your LAN opening `http://<lan-ip>:3001`). Loopback is always trusted. **Do not list the WireGuard (VPN) subnet.** Empty = loopback only. |
   | `WEBAUTHN_RP_ID` | `<domain>` | The registrable domain of the passkey. |
   | `WEBAUTHN_ORIGIN` | `https://app.<domain>` | The exact origin of the app; the login endpoints reject any other `Origin`. |
   | `MOBILE_SESSION_DAYS` | `14` | Optional; session lifetime in days (default 14). |
   | `CORS_EXTRA_ORIGINS` | `https://app.<domain>` | Existing variable. Add the app origin; keep any LAN origin you already have, comma-separated. `*` is refused. |

   If `BAMENDJOU_BACKEND_BIND` is `127.0.0.1` (the default of
   `start-backend.bat`) nothing but this PC can reach port 8000 at all. If you
   bind `0.0.0.0` so other LAN PCs can use the app, `MOBILE_TRUSTED_NETS` must
   contain your LAN subnet or they will get 403.

3. Run the backend with `--no-proxy-headers`, one worker, and never set
   `FORWARDED_ALLOW_IPS=*`. `start-backend.bat` already passes
   `--no-proxy-headers`. The guard does not depend on this flag (any request with a
   forwarded header and no secret is refused before the peer address is looked
   at); it is defence in depth. The passkey challenges and the login rate
   limiter live in memory, which assumes a single worker (the default).

4. Restart the backend (`start-backend.bat`; it also runs `alembic upgrade head`,
   which creates the three passkey tables on PostgreSQL; on SQLite the backend
   creates them itself at startup).

5. Look in the console of the backend for the policy line. It must read like
   this (values are yours):

   ```
   mobile access policy: active; edge secret set; api host api.<domain>; trusted direct networks 127.0.0.0/8, ::1/128, <lan-subnet>; edge requests need a passkey session (14 days), read-only (GET/HEAD/OPTIONS only) except exactly POST /api/scan-jobs, POST /api/scan-jobs/{id}/cancel, POST /api/push/subscribe, DELETE /api/push/subscribe, POST /api/phone-orders/exit-methods, POST /api/phone-orders/preview, POST /api/phone-orders/confirm, POST /api/phone-orders/{rec_id}/cancel, POST /api/phone-orders/{rec_id}/reconcile; denied for any method: /settings/credentials, /broker, /auto-trade, /api/stock-scan; passkey login mounted at /api/mobile-auth
   ```

   - `passkey login NOT mounted (WEBAUTHN_RP_ID / WEBAUTHN_ORIGIN missing)` at the
     end, followed by a warning, means `WEBAUTHN_*` is missing: the guard is
     active but nobody can log in. Fix `.env` and restart.
   - A traceback ending in `Mobile access settings (MOBILE_* / WEBAUTHN_*) are
     present but MOBILE_EDGE_SECRET is missing ...` means the secret is missing
     or shorter than 32 characters. The backend did not start, on purpose.
   - `policy: inactive` means no `MOBILE_*` / `WEBAUTHN_*` variable reached the
     backend; recheck the file and the restart.

   Also check the desktop still works (open the app as usual on this PC).

Only when the line says `active` and `passkey login mounted` continue.

## Step 2 - what Kenneth sets up (domain, DNS, LAN)

1. **Domain on Cloudflare DNS.** Put the domain's DNS on Cloudflare.
2. **Two A records**, `app` and `api`, both pointing to the mini PC's private
   LAN IP `<lan-ip>`, **DNS only** (grey cloud, not proxied). A private address
   is fine in public DNS; nothing outside can reach it.
3. **Fixed LAN IP** for the mini PC (a DHCP reservation on the Firewalla or the
   router, or a static address), so the A records stay correct.
4. **Cloudflare API token** for certificates: limited to this one zone with
   Zone:Zone:Read and Zone:DNS:Edit. Caddy uses it for DNS-01, which is why no
   port needs to be opened. Do not put it in any file in the repo.

## Step 3 - Firewalla Purple

1. Turn on the **WireGuard VPN server**, add the phone as a client.
2. **DNS rebinding.** Public names that answer with a private IP are normally
   blocked by DNS protection. Either allow `app.<domain>` and `api.<domain>`
   through the rebinding protection, or add a local DNS override that maps both
   names to `<lan-ip>`. Make sure VPN clients use the Firewalla as their DNS
   server so this applies to them. (The exact menu names depend on the Firewalla
   firmware; check on the box.)
3. **Rule: VPN clients must not reach the mini PC on 3001 or 8000.** Block TCP
   3001 and 8000 to `<lan-ip>` from the VPN network; allow 443. The backend also
   refuses such direct requests with 403 (the VPN subnet is not trusted), the
   rule is the second lock.
4. No port forwarding for 443 on the router.
5. Windows Firewall on the mini PC: allow inbound TCP 443 on the profile that
   covers your LAN/VPN interface (Private).

## Step 4 - Caddy on Windows (only after step 1 is verified)

1. Get a Caddy build **with the Cloudflare DNS module** (from the Caddy download
   page with `caddy-dns/cloudflare` ticked, or built with `xcaddy build --with
   github.com/caddy-dns/cloudflare`). Put `caddy.exe` in a folder of its own, for
   example `C:\caddy`.
2. Copy `docs/mobile/Caddyfile.example` to `C:\caddy\Caddyfile` and replace
   `example.com` with your domain. It contains two site blocks:
   - `app.<domain>` proxies to `127.0.0.1:3001` (the Next.js app);
   - `api.<domain>` proxies to `127.0.0.1:8000` with
     `header_up X-Bamendjou-Edge {env.MOBILE_EDGE_SECRET}`.

   The upstreams are always `127.0.0.1`, **never the LAN address**: an upstream
   on the LAN address would arrive with a non-loopback peer, and the guide's
   rules assume the loopback path.
3. Give the service its two secrets as **system** environment variables (admin
   PowerShell), then restart the service after any change:

   ```powershell
   [Environment]::SetEnvironmentVariable('MOBILE_EDGE_SECRET', '<the value from step 1>', 'Machine')
   [Environment]::SetEnvironmentVariable('CLOUDFLARE_API_TOKEN', '<your Cloudflare token>', 'Machine')
   ```

   `MOBILE_EDGE_SECRET` must be exactly the value in `.env`. If it is empty or
   different in the Caddy service, the backend refuses everything coming
   through Caddy with 403; it never opens up.
4. Validate, then run as a **Windows service** that starts at boot (admin).
   Caddy's own documentation describes running it as a service with `sc.exe` or
   a wrapper such as WinSW or NSSM; follow it for the version you installed:

   ```powershell
   C:\caddy\caddy.exe validate --config C:\caddy\Caddyfile
   ```

   The first start obtains the certificates through Cloudflare (a minute or so).
5. Make sure the Next.js app answers on `127.0.0.1:3001` (the live-frontend
   launcher already serves it there) and the backend on `127.0.0.1:8000`. The
   phone app also needs that frontend to be a production build with one extra
   variable: step 7.

## Step 5 - smoke tests (before any phone is involved)

Run on the mini PC or any LAN device. Expected results in brackets.

```powershell
# 1. Open health check through Caddy
curl.exe -i https://api.<domain>/health                        # [200]

# 2. A data route without a session
curl.exe -i https://api.<domain>/api/watchlist                 # [401  {"detail":"No valid session."}]

# 3. The login ceremony endpoints need the app's Origin header
#    (curl sends none by default, so add it, or you get 403 "Origin not allowed.")
curl.exe -i -X POST https://api.<domain>/api/mobile-auth/login/begin `
  -H "Origin: https://app.<domain>" -H "Content-Type: application/json" --data "{}"   # [200 with options]
curl.exe -i -X POST https://api.<domain>/api/mobile-auth/login/begin `
  -H "Content-Type: application/json" --data "{}"              # [403 Origin not allowed]

# 4. The desktop path is unchanged
curl.exe -i http://127.0.0.1:8000/health                       # [200]

# 5. Proxy marks without the secret are refused
curl.exe -i http://127.0.0.1:8000/health -H "X-Forwarded-For: 203.0.113.9"   # [403]
curl.exe -i http://127.0.0.1:8000/health -H "Host: api.<domain>"             # [403]
```

From the phone over the VPN (or any VPN client): `http://<lan-ip>:8000/health`
and `http://<lan-ip>:3001` must **not** answer (the Firewalla rule, or 403 from
the backend). `https://app.<domain>/m` must load the phone app: its "Locked"
screen once step 7 is done, "Phone API address not configured" before that.
(The root address `https://app.<domain>` is the desktop app; on a phone it only
says "Desktop required".)

Once a login has worked (after step 10), copy the session cookie
`bamendjou_session` from the browser's developer tools (Application > Cookies,
`api.<domain>`; it is HttpOnly so a script cannot read it, the tools can) and
check. Developer tools need a desktop browser (for example the one holding the
spare passkey) or Chrome's USB debugging of the phone.

```powershell
$c = "bamendjou_session=<cookie value>"
curl.exe -i https://api.<domain>/api/watchlist -H "Cookie: $c"                       # [200]
curl.exe -i -X POST https://api.<domain>/api/watchlist -H "Cookie: $c" `
  -H "Content-Type: application/json" --data "{}"                                    # [403 read-only]
curl.exe -i -X POST https://api.<domain>/api/scan-jobs -H "Cookie: $c" `
  -H "Content-Type: application/json" --data "{}"                                    # [not 403: the guard lets this write through (422 for the empty body)]
curl.exe -i -X POST https://api.<domain>/api/scan-jobs -H "Content-Type: application/json" --data "{}"   # [401, no session]
curl.exe -i -X POST https://api.<domain>/api/scan-jobs/ -H "Cookie: $c"              # [403, trailing slash is not the allowed path]
curl.exe -i https://api.<domain>/broker/ -H "Cookie: $c"                             # [403 not available]
```

## Step 6 - first enrolment with the CLI

A passkey is created only with an enrolment code from the console of the mini
PC, and passkeys are removed only with the console's `reset`. There is no
network path around that.

The code is typed into the phone app and lives 10 minutes, so do steps 7-9
first and run `enrol` when the phone is in your hand (step 10).

```powershell
cd backend
.\.venv\Scripts\Activate.ps1          # the Python 3.11 environment
python -m app.cli.mobile_auth list     # first run: "Passkeys: 0"
python -m app.cli.mobile_auth enrol    # prints a 6-digit code, valid 10 minutes, single use
python -m app.cli.mobile_auth list     # after enrolling: label, created, last used
```

- Every command first prints `Database: ...` (dialect and host or file, never a
  password). **Check it is the database the backend uses.** The CLI loads the
  same `.env` as the backend; it refuses to run if it would fall back to the
  SQLite default while `.env` names another database. A `DATABASE_URL` set in
  your shell overrides `.env`: unset it.
- If it says `Missing tables ...`, the backend has not run with mobile access
  configured on this database yet: start the backend once (SQLite) or run
  `alembic upgrade head` (PostgreSQL). The CLI creates no tables.
- One code enrols one passkey. Enrol **two** (the phone and a spare): run
  `enrol` once for each, and use each code in the app's registration screen
  (step 10). Failed codes and failed logins are rate limited to 5 per minute.

### Reset (lost phone, or start over)

```powershell
cd backend
python -m app.cli.mobile_auth reset
```

In one transaction it deletes **every** passkey, **every** session and **every**
enrolment code, then counts again after the commit and prints
`mobile_passkeys: 0 left`, `mobile_sessions: 0 left`, `mobile_enrol_codes: 0
left` and `Reset complete`. If any row remains it prints `RESET INCOMPLETE` and
exits non-zero (check `$LASTEXITCODE`). Every phone that was logged in is
refused (401) on its next request, because the guard checks the session on each
request; no restart is needed. After a reset, enrol again with `enrol`.

**A reset does not erase anything on a phone by itself.** The data saved for
offline use is deleted only when the phone, online, tries to unlock and the
server rejects its passkey (see "Offline behaviour"). A lost phone that never
does that keeps its saved data, readable by anyone who passes the phone's own
fingerprint or screen-lock prompt. For a lost phone, run `reset` **and** erase
the phone remotely if you can.

## Step 7 - serve the phone app (frontend)

The phone app is the `/m` page of the same Next.js frontend as the desktop. It
needs two things.

### A production build

The service worker, which is what lets the app open without a connection, is
registered **only in a production build** (`next build`, then `next start`).
Under `next dev` the page loads but nothing is kept for offline use.
`start-frontend.bat` in this repository runs `npm run dev`, so it is **not
enough** for the phone. A launcher of your own that runs `next build` and
`next start` is fine; keep using it.

By hand, after stopping whatever serves port 3001 (set the variable of the next
section first):

```powershell
cd <repo>\frontend
npm.cmd ci
npm.cmd run build
npm.cmd start -- --port 3001
```

Never build in a folder while a server is serving from it.

### `MOBILE_API_BASE_URL`

The address the phone uses for the API: `https://api.<domain>`. The code accepts
any absolute `http://` or `https://` address (a trailing slash is dropped), but
the app is an HTTPS page and the session cookie is HTTPS only, so use the
`https://` name. The desktop does not use this variable; its
`NEXT_PUBLIC_API_URL` stays as it is.

Set it in the environment of the process that runs `next start`. Either set it
in the window before starting:

```powershell
$env:MOBILE_API_BASE_URL = 'https://api.<domain>'
npm.cmd start -- --port 3001
```

or put the line `MOBILE_API_BASE_URL=https://api.<domain>` in
`frontend\.env.production.local` (gitignored; Next.js reads it from the folder
it runs in). If your launcher serves from another copy of the repository, the
line belongs in that copy, and has to still be there after the launcher updates
it. Do not use `frontend\.env.local`: that file is tracked by git.

**Never put it in the repo-root `.env` or in a Windows system or user
environment variable.** Its name starts with `MOBILE_`, so a backend that sees
it counts it as a mobile access setting: the guard switches on, and without a
valid `MOBILE_EDGE_SECRET` the backend refuses to start.

The `/m` page reads the value on each request, not at build time, so changing it
needs no rebuild. Restart `next start` so the process picks it up, then open the
phone app once with a connection: the phone keeps a copy of the page, address
included.

- Missing, or not an `http(s)://` address: the app shows only **"Phone API
  address not configured"** and "Set MOBILE_API_BASE_URL for the frontend,
  restart it, then reload."
- Well formed but wrong: the app shows its lock screen with "Cannot reach the
  server."

The backend side is already done in step 1: `CORS_EXTRA_ORIGINS` and
`WEBAUTHN_ORIGIN` must both name `https://app.<domain>`.

## Step 8 - install the app on the phone (Chrome)

1. Turn on the WireGuard VPN (or be on your home Wi-Fi).
2. In **Chrome**, open `https://app.<domain>/m` (with the `/m`). There must be no
   certificate warning.
3. Open Chrome's menu (three dots) and choose **Install app** or **Add to Home
   screen**, then **Install**. The wording depends on the Chrome version.
4. Open **Bamendjou** from the home screen. It runs without the address bar.
5. Open it at least once with a connection and let it load: that is when the
   phone keeps the app for offline use. After a new frontend build, the new
   version is kept the next time the app is opened with a connection.

The app follows the phone's light or dark setting.

## Step 9 - Xiaomi / HyperOS settings

The menu names below depend on the HyperOS version and were not checked on a
device. For **Chrome**, for **Bamendjou** (if it is listed as an app of its own)
and for the **WireGuard** app:

1. Settings > Apps > Manage apps > the app > **Battery saver** > **No
   restrictions**.
2. Turn **Autostart** on (same page, or the Security app's Autostart list).

They are meant to stop HyperOS from closing the VPN or the app. They do **not**
make alerts arrive: alerts reach you through Telegram, and scan notices through
Telegram and (if set up, see "Web Push") a push notification. The app itself
does no work in the background.

Do not let a cleaner app clear Chrome's site data. That removes the saved
offline data, the saved app and the app's note of which passkey to use offline.

## Step 10 - register the passkey on the phone, then the spare

The phone needs a screen lock with fingerprint (or PIN): the passkey always asks
for it.

1. VPN on, open the app. On the **Locked** screen tap **Register this phone**.
   (The link is there only while the app is locked and the server answers.)
2. On the mini PC run `python -m app.cli.mobile_auth enrol` (step 6).
3. Within 10 minutes, type the **6-digit code** and a **name for this passkey**
   (for example `Xiaomi 13T Pro`), tap **Register** and confirm with your
   fingerprint.
4. "Passkey registered." Tap **Back to unlock**, then **Unlock**, and confirm
   again. Registering does not log you in by itself. The app reloads, open.

| Message | Meaning |
|---|---|
| That code did not work | Wrong, expired or used code (or the server could not verify the registration). Run `enrol` again. |
| Too many tries, wait a minute | The rate limit (5 failures per minute). |
| Origin or access refused - check the setup guide | `WEBAUTHN_ORIGIN` does not match the address you opened, or the request did not pass the guard. |
| Cannot reach the server - check the VPN | No answer from `api.<domain>`. |
| This phone already has a passkey for this app | This device (or its passkey manager) already holds a registered passkey. |
| The passkey prompt was cancelled or timed out | Try again. |

**The spare.** Run `enrol` again for a new code, open
`https://app.<domain>/m` on the other device and register there the same way.
The spare has to be kept somewhere that does **not already hold the first
passkey**: the server tells the device which passkeys exist, so the same phone,
or another device that already has the first one through password-manager sync,
is refused. Then check on the mini PC that `python -m app.cli.mobile_auth list`
shows two.

## Using the phone app

### Opening and locking

- While your login session is valid (`MOBILE_SESSION_DAYS`, default 14, counted
  from the unlock) the app **opens without asking for a fingerprint**, and it
  does not lock itself when you switch to another app. Your phone's screen lock
  is what protects it.
- A fingerprint is asked after **Lock now**, when the session has expired or was
  removed, and for the offline unlock.
- **More > Lock now** locks the app, deletes the saved offline data and ends the
  session on the server. If the server cannot be reached at that moment, the app
  stays locked and ends the session at the next contact.

### What it shows

| Screen | Content |
|---|---|
| Home | Regime; portfolio totals (deployed, open P&L, return, number of positions, and a note counting positions without a quote); active alerts; whether the backend answers; the config-health verdict. |
| Portfolio | Open positions: symbol, contract, side, size, entry, last, P&L, stop. Tap one for the structural level, the entry date and **Open chart**. A position without a quote reads "no quote" instead of a price and P&L. |
| Watch | Watchlist; watched contracts with the grading stored when they were starred (no quotes); the last 50 alerts. |
| Scan | The saved scans you can start (see "Scan tab"), the last phone run and the latest scheduled run of each, running and finished jobs, a run's candidates, and **My phone orders** (see "Paper orders"). |
| More | Risk limits, alert delivery, config health with its findings, data sources, passkeys, **Turn on notifications**, **Lock now**. |
| Chart | Reached from a position's **Open chart**. Daily (1D) or hourly (1H, last 60 days, times in UTC) candles, with the last candle's time and the request time. No drawing tools, no alerts. |

A watchlist row shows price, score and status only when they match the last
scan, labelled "from the scan of ..."; a symbol the scan did not contain shows
its price alone, labelled "price at ..."; otherwise it shows dashes. A warning
appears when the last scan is more than 24 hours old.

**It writes in exactly nine places.** There is no control to add, edit or close a
position, change a setting or order anything but a paper option (see "Paper
orders"). The writes are `POST /api/scan-jobs` (Start), `POST
/api/scan-jobs/{id}/cancel` (Cancel), `POST` / `DELETE /api/push/subscribe`
(notifications on / off), and the five paper-order calls `POST
/api/phone-orders/exit-methods`, `/preview`, `/confirm`, `/{rec_id}/cancel` and
`/{rec_id}/reconcile`. The backend refuses every other write from outside (see
"What the backend does").

### Scan tab

- **Last runs on the PC:** the last manual options and stocks scan you ran at the
  PC, with its time. **Open results** lists every candidate. A stocks run is shown
  only until the backend restarts ("Result unavailable": run it again on the PC).
  Pre-Breakout scans are not shown.
- **Trade card:** every candidate (manual, phone or scheduled run) has **Open
  trade card**. It is read-only, shows the figures from the time of the scan (not
  a live quote). At the top a **Paper order** box says whether the card can be
  ordered now and why not, and holds **Prepare paper order** when it can ("Paper
  orders", "The order check"). Background runs do not store the
  contract name or some text fields; those show as a dash.
- **Offline:** only the last options scan is shown, without candidate links, and
  its status is the one before the final checks. Trade cards need a connection.
- **A saved scan is a schedule entry on the PC** (Settings > scan schedule). The
  phone only lists and starts entries that already exist there; a profile shows
  up on the phone only after you have a schedule entry for it. An entry that is
  switched off on the PC can still be started from the phone.
- **Start** runs that entry's saved request on the mini PC as a background job.
  It keeps running when the phone sleeps or the app is closed. **Cancel** stops
  it. While a job is live the screen refreshes every 5 seconds.
- **One scan at a time** on the mini PC: scheduled runs and phone jobs share a
  single slot, so a job started while another scan runs shows **queued** until
  it gets the slot. A second Start for a scan that is already queued or running
  does not start another; it shows the existing job.
- **A phone job becomes the desktop's latest attempt** for its category
  (Options or Stocks) in the scan report, exactly as a scheduled run does. This
  is accepted. It does not change the desktop's "last scan" in the Step 3 / Step
  4 flow and it never touches auto-trade.
- **Jobs run with no previous-run deltas** (no rank or score change columns),
  like a scheduled run.
- **Retention:** finished jobs older than 14 days, and any finished job beyond
  the newest 30, are deleted after every job. A running or queued job is never
  deleted. A job that was running when the backend restarted shows
  **interrupted**.
- **Stale banner:** results from an earlier New York trading day open with
  "stale since <time>".
- A failed job shows a fixed reason (`scan_failed`, `cancelled`, `interrupted`,
  or the legacy cap-units message), never raw error text.
- Jobs and results are **not stored for offline use**: starting and reviewing
  need a connection, and the screen says so when offline.
- Pre-Breakout scans, stock orders and editing profiles are not on the phone.

**Income scans on the phone.** An Income scan is a saved scan like any other:
make an Income entry on the PC (Settings > Scheduled scans > **+ Add Income
entry**), then start or cancel it on `/m`, or let it run on its schedule. Its
results (the puts, the market verdict and the paused, waiting and dropped
stocks) are **Unvalidated**, nothing is sent to a broker, and there is no order
or trade-card link. A finished or failed run sends the same Telegram and Web Push
notices as other scans. Cancel marks the job cancelled at once; the scan already
running on the mini PC finishes in the background and its result is dropped.
The last Income scan run on the PC's Income screen also shows under **Last runs
on the PC**, until the backend restarts.

**Scheduled runs.** Each saved scan also shows its latest run by the PC's scan
schedule (a timed run or **Run now** on the PC), next to its last phone job:

- Each run is labelled **Phone** or **Scheduled**; the newer one is marked
  **Latest**. The server decides the order: a queued or running phone job is
  always newest, otherwise the later finish time wins, and an exact tie puts the
  phone job first.
- **Open results** on a scheduled run opens `#/scan/scheduled/<id>` with the
  same summary and candidate cards as a phone job. There is no Cancel and the
  screen does not refresh: a scheduled run is recorded only once it has finished.
- A result stored in an older format or by an older scan version shows
  **Result unavailable** instead of numbers (no count, no PASS/CAUTION/REJECT
  line, no regime, never zeros), because its values may no longer mean what the
  phone would say they mean.
- A failed scheduled run shows only a fixed reason (`scan_failed` or the legacy
  cap-units message), never the stored error text.
- Scheduled runs are kept 90 days (each saved scan's latest successful run is
  always kept); deleting a saved scan on the PC deletes its runs.
- This adds no phone write: the scan and push writes above are unchanged, and Start,
  Cancel and the 5-second refresh still follow the phone job only.

### Web Push

Push notifications tell you a scan finished (counts and labels only, never
error text): a phone job, and also every finished scheduled run, success or
failure, including **Run now** on the PC ("Scheduled scan done" / "Scheduled
scan failed"). They are optional: **Telegram is unaffected and stays the
guaranteed channel**. If push is not set up, the backend answers the push routes
with 503 and More shows notifications as unavailable.

1. Generate a VAPID key pair (P-256) with a tool you trust, for example the one
   that ships with the `pywebpush` / `py-vapid` packages the backend uses; check
   that package's own documentation for the exact command. The public key is the
   base64url-encoded uncompressed point the browser needs.
2. Put the three values in the backend `.env`, then restart the backend:
   `PUSH_VAPID_PUBLIC_KEY`, `PUSH_VAPID_PRIVATE_KEY` and `PUSH_VAPID_SUBJECT`
   (a `mailto:` or `https:` contact for the push services). **All three must be
   set; if any is empty push is disabled.** The names start with `PUSH_`, never
   `MOBILE_`: a `MOBILE_*` variable switches the access guard on.
3. Keep the private key out of git. Never reuse `MOBILE_EDGE_SECRET` for it.
4. On the phone, open **More > Turn on notifications** and accept the browser
   permission prompt once. This sends one subscribe request; turning it off sends
   a delete. The backend keeps at most 10 subscriptions and drops one the push
   service reports as gone (404/410).
5. Allowed push hosts (fixed; anything else is refused when subscribing and
   again when sending): `fcm.googleapis.com`, `*.push.services.mozilla.com`,
   `*.notify.windows.com`, `web.push.apple.com`. Only `https`, port 443, no IP
   address. The backend never follows redirects when sending.
6. The service worker cache is now `v2` (`CACHE_NAME` in `public/m-sw.js`); the
   phone picks it up on its next online open. Tapping a notification opens
   that run: `#/scan/<id>` for a phone job, `#/scan/scheduled/<id>` for a
   scheduled run. The Telegram and Gmail notices of scheduled runs are
   unchanged.

## Paper orders

A bullish options card can be sent to **Tradier paper** from the phone. Nothing else
can be ordered: no stocks, spreads, live accounts, other brokers, closing of
positions, changes of stops, auto-trade or basket. All routes are under
`/api/phone-orders` (router `backend/app/routers/phone_orders.py`, logic
`backend/app/services/phone_order.py`, mounted only when mobile access is on).

**Safety rule.** The phone sends references and choices only: which stored run and
symbol, which contract of that card, a quantity at or below the server's maximum,
limit or market, which computed exit-method row, and a passkey assertion. The
server reads or computes every price, stop, target, contract name and limit
itself, and reuses the PC's save-time caps and the broker order path. Extra
fields in a request are refused (422). **No stop-loss order is sent to the broker.**
The stop is an alert only.

### The flow

1. **Card.** On a bullish options card tap **Prepare paper order** (route
   `#/order/<origin>/<id>/<SYM>`; origin is `manual`, `phone` or `schedule`). The
   screen shows the contract, delta, IV rank, event checks and the exit method.
   Limit, stock stop, quantity and max loss are "set on review" where the phone
   does not have them: it works out no money value. **Market order** is a toggle
   (limit is the default). **Details** opens the read-only card.
2. **Exit method** (`#/.../exit`). Four methods (Ladder, Arithmetic, Monte Carlo,
   Barrier race), each with a **Calculate** button; the server builds the rows and
   keeps the result 15 minutes. Pick one (a row, or the method alone) and what it
   is judged on (stock or premium stop). A pick is required for an order and for
   Track only.
3. **Contract** (`#/.../contract`). The card's own contract or an alternative from
   the card; choosing another contract clears the pick. The server recomputes
   the plan for an alternative.
4. **Review** (`#/.../review`). The server re-checks every gate and prices the
   order: broker Tradier paper, buy to open, limit price, quantity, "Up to N
   contracts", stock stop, max loss, option and stock price now against the scan,
   earnings state, warnings. The quantity can only go down, by one (**-1**); a
   larger quantity is refused, never resized. If the server still asks for the
   REJECT OK (for example a card opened by a link), the review shows its own
   checkbox, already ticked when the OK was given on the card. **Confirm with fingerprint** asks the passkey for this one review
   (valid 5 minutes, single use; a passkey failure is a 403 `passkey_failed` and
   does not wipe the saved data). Nothing is saved before it succeeds.
5. **Confirm.** The server checks the gates again, saves the Portfolio row with
   the PC's own writer, then sends the order. **Track only (no order)** saves
   the row and sends nothing.
6. **Status** (`#/order/status/<recId>`) and **My phone orders** (`#/order/list`,
   linked from the Scan tab, last 7 days, no broker call).

### Gates

Each refusal has a stable code and a plain message; the gates run at the review and
again at the confirm. `stale_run` (scan from an earlier New York trading day),
`bearish` (not a bullish setup: bearish setups are not validated yet),
`spread_card` (a spread), `put_contract` (the chosen contract is a put),
`no_contract` (missing or expired),
`earnings_red` (blocks the order **and** Track only; no override on the phone),
`earnings_unverifiable`, `no_stop`, `no_live_quote`, `reject_unconfirmed` (REJECT
needs the checkbox), `daily_count` (rows created today at or above
`max_daily_recommendations`), and `over_limit` (the risk limits, the daily risk
budget or the quantity above the maximum). Others: `pick_required`,
`duplicate_contract`, `draft_gone` (409: review expired or already used),
`review_changed` (412: values changed since the review; nothing saved or sent,
review again). Runs stored before this feature carry no expiry: the screen says
"Run the scan again".

### The order check

Every trade card opens with a **Paper order** box. It asks the server once when the
card opens, and again only on **Check again** (never by itself). The server runs the
same gates as the review (`GET /api/phone-orders/checks/<origin>/<id>/<SYM>`) for the
card's own contract and, when that is refused for a reason that depends on the
contract, for each alternative the card lists, and stops at the first that passes.
It drafts, saves and sends nothing. The box prints the server's words as sent:

- **Ready**: **Prepare paper order**, when the check ran, any earnings warning
  ("hold through", "date unknown"), and that size, daily budget and duplicate
  positions are checked on review.
- **Needs your OK**: the scan rated it REJECT; the reason and the checkbox "The
  scan rated this REJECT. I want to order it anyway." **Prepare paper order**
  shows once it is ticked (for **Another contract** below, the contract link).
  The OK is kept in memory for this card only, never stored, and the review's
  first check sends it.
- **Another contract**: "The card's own contract: <reason>" and **Choose another
  contract**, which opens the contract step. Every gate runs again for the
  contract you choose.
- **Blocked**: the reason in red with what you can do, and what the other contracts
  were refused for. No button.
- **Checking…**, **The order check needs a connection.** (offline: nothing is
  asked), or **Could not check.** with **Check again**.
- A **stock card**: "Stock orders are not placed from the phone." Nothing is asked.

An order screen opened by a link runs the same check: a blocked card shows the box
instead of the steps; when only another contract passes, the box stands above the
steps and the contract step still works.

### Statuses

| Status | Meaning |
|---|---|
| Still sending | The order is being sent. The screen asks again every 5 seconds; there is no resend. |
| Working / Partly filled | The broker has it. **Cancel order** is offered (session only, no passkey). |
| Filled | Completely filled. Never touched afterwards. |
| Cancelled / Expired / Rejected | Ended. If nothing filled the Portfolio row is removed and today's risk budget released; if part filled the row is cut to the filled quantity. |
| Not sent | Provably not sent; the row is removed. |
| Unknown | "Order status unknown - check your broker before sending again". The phone offers **no resend**. |
| Tracked | Track only: row, no order. |
| Unreadable | The broker did not answer; check again. |

Cancel asks the broker, then re-reads the order; if it has not ended yet the answer
is "Cancel requested". An order that ended unfilled is reconciled once per visit
(`/reconcile`, which cancel also uses): it acts only on the broker's own terminal
status and a whole-number filled quantity, changes the row and the exposure hold
in one step, and a row you changed on the PC is left alone ("left as it is").
Running it twice is harmless. Known limit, as on the PC: a DAY order that expires
while nobody opens the phone leaves its row until the status screen is opened or
the row is removed on the PC.

### Offline

Every order control is disabled and nothing is queued or retried. A lost answer to
**Confirm** sends the phone to the status screen of that order; it never posts it
again. Orders, their status and the list need a connection and are not saved on the
phone.

## Offline behaviour

"Offline" means the app gets no answer it can read from the API (VPN down, no
network, a timeout). A 401 is an answer, so it never opens the offline view.

### Opening without a connection

1. The saved copy of the app opens. This and the check of the server can take
   several seconds each when requests hang rather than fail.
2. The lock screen says "Cannot reach the server." with **Unlock offline** and
   **Try again**. Offline unlock is there only if a passkey has been registered
   or used for an unlock in this browser.
3. **Unlock offline** shows the phone's own fingerprint prompt, and the banner
   "Offline — unlocked on this phone only" stays on.

The offline unlock is a **gate on the phone only**: no server checks it, and the
app does not encrypt the saved data. The phone's own lock protects it.

While unlocked offline the app looks for the server every 30 seconds, and when
you return to it or the phone comes online. With a valid session it carries on
normally; with none it goes back to the lock screen.

An app that is already open when the connection drops stays open; its sections
fall back to their last values with an "as of" banner.

### What is stored on the phone

- **Saved for offline use** (in the browser's IndexedDB): positions, watchlist,
  watched contracts, regime, last scan and the last 50 alerts, each with its own
  time.
- **Not saved**: backend health, config health, data sources, risk limits, alert
  delivery, the passkey list and chart candles. After an offline start these read
  "Unavailable" (config health: "Config unknown"), and the chart says "The chart
  needs a connection".
- Also kept: the app's own files (for opening offline), which passkey to ask for
  offline, whether you pressed Lock now, and the session cookie.

### "As of" times

- Every section with data shows **"Synced hh:mm"**: the time the request for that
  data **started** (with the date if it was not today). Each part has its own.
- A section counts as live only if its data was fetched since the app was opened,
  no later request for it has failed, and that request started less than 90
  seconds ago. Otherwise a banner reads **"<part> as of <time>"**.
- While the app is visible each part is fetched every 30 seconds, and at once
  when you return to it or the phone comes online. A request gives up after 20
  seconds. The screen rechecks the 90-second limit every 15 seconds.
- Risk limits, alert delivery and data sources are shown only while live.
- P&L is never recalculated on the phone: you see the server's numbers as of the
  time shown.

### When the saved data is deleted

| What happens | Saved data |
|---|---|
| **Lock now** | Deleted. |
| The server rejects the passkey at an unlock (after a `reset`) | Deleted, and the app forgets that passkey for the offline unlock. The message is "This passkey was not accepted. If the passkeys were reset, register this phone again." |
| The session expired, or any other 401 | **Kept.** The app locks; unlock again with your fingerprint. |
| A `reset` on the mini PC, and the phone has not tried to unlock since | **Kept** (see "Reset" in step 6). |

The app treats every refusal of a signed login as a rejected passkey, so a login
that fails for another reason on the server's side (for example the backend
restarting in the middle of it) also deletes the saved data; the next successful
unlock fills it again.

After a reset, tap **Unlock** once (this clears the phone), then register again
as in step 10. Remove the old passkey in the phone's passkey manager if it is
still listed.

## Limits

- **Push is optional and only for scan results.** Alerts are not pushed; they
  reach you through Telegram (set up on the desktop in Settings >
  Notifications), which stays your guaranteed channel. The app does nothing
  while closed; a push is delivered by the browser's push service, and only if
  the VAPID variables are set (see "Web Push").
- **Alert delivery** on the phone means only "the channel is switched on and a
  recipient is saved". The Gmail password and the Telegram bot token are not
  checked, and "configured" does not prove a message arrives.
- **A backend that is down behind a running Caddy may look different from a dead
  VPN, or the same.** With the VPN down nothing answers. With the backend down,
  Caddy still answers (502): if the browser lets the app read that answer, the
  lock screen shows "The server answered with an error (502)" and offers no
  offline unlock; if it does not (an error answer without CORS headers), it looks
  like "Cannot reach the server". Neither was tried against a real Caddy. To tell
  them apart, open `https://api.<domain>/health` in Chrome: an answer means VPN
  and backend work, a 502 means the backend is down, no page means the phone
  cannot reach the mini PC.
- **The chart needs a connection.**
- **Offline unlock is not a server check** (see "Offline behaviour").

## Known caveats

- **One shared rate-limit bucket.** The login and code rate limiter (5 failures
  per minute) is keyed on the connecting address. Through Caddy that address is
  always the proxy (`127.0.0.1`), so all edge clients share one bucket: five
  bad attempts from anywhere briefly lock the login for everyone. Acceptable
  for one user; it is not a per-client limit.
- The websocket (`/ws/alerts`, the chart socket) needs the session cookie like
  any other edge request; without it the socket is closed (4401). The phone app
  opens no websocket.
- `app.<domain>` serves only the frontend. All data comes from `api.<domain>`,
  which is where the passkey is enforced.

## Needs Kenneth

Only you can do or verify these; nothing here was tested against real
infrastructure.

- [ ] Own a domain and move its DNS to Cloudflare; create the two A records
      (`app`, `api`, DNS only) to the mini PC's LAN IP; fix that IP.
- [ ] Create the Cloudflare API token (this zone only) and store it as the
      system variable `CLOUDFLARE_API_TOKEN` for the Caddy service.
- [ ] Generate `MOBILE_EDGE_SECRET`, put it in `.env` and in the Caddy service
      environment (same value), and keep it out of git.
- [ ] Fill in the `.env` variables of step 1 (including `CORS_EXTRA_ORIGINS`,
      your LAN subnet in `MOBILE_TRUSTED_NETS`, and **not** the WireGuard
      subnet), restart, and confirm the policy line reads `active ... passkey
      login mounted`.
- [ ] Firewalla Purple: WireGuard server and phone client; DNS rebinding
      allowance or local DNS override for both names (and VPN clients using the
      Firewalla as DNS); the rule blocking VPN clients from TCP 3001 and 8000.
- [ ] Windows Firewall: inbound 443; no port forwarding on the router.
- [ ] Caddy with the Cloudflare DNS module installed as a Windows service that
      starts at boot, certificates issued, `Caddyfile` upstreams `127.0.0.1`.
- [ ] Run the smoke tests of step 5 and confirm every expected result,
      including that the VPN cannot reach `<lan-ip>:3001` or `:8000`.
- [ ] Serve the frontend as a production build on 3001 with
      `MOBILE_API_BASE_URL` set (step 7).
- [ ] Enrol two passkeys (phone and spare) with `enrol` (step 10); run the
      logged-in checks of step 5 (read 200, write 403, `/broker` 403).

### Checks on the real phone

None of these has been done: they need your domain, VPN, Caddy and phone.

- [ ] The app installs from Chrome on Android over the VPN, with a valid
      certificate and no warning, and opens from the home screen.
- [ ] HyperOS: "No restrictions" and Autostart set; after the screen has been off
      for a while, the VPN and the app still work.
- [ ] The passkey registers and unlocks with the fingerprint; the spare is
      registered and `list` shows two.
- [ ] Home, Portfolio, Watch, More and a chart show the same figures as the
      desktop, and there is nothing to edit (the only writes are the scan
      Start/Cancel, the notification switch and the paper orders).
- [ ] VPN off, app closed and reopened: **Unlock offline** works with the
      fingerprint, the saved sections show "as of" times, nothing unsaved is
      shown as current, and the chart says it needs a connection.
- [ ] VPN on again: the "as of" banners disappear and the offline banner goes.
- [ ] **Lock now**, then offline unlock: no saved data is shown.
- [ ] Backend stopped while Caddy runs: note what the lock screen shows.
- [ ] `reset` once: the phone locks, **Unlock** is refused and the saved data is
      gone; enrol both passkeys again.
- [ ] Alerts: a real alert reaches the phone through Telegram (alerts are not
      pushed).

### Real-phone checks for MOBILE-P2-SCAN-JOBS (Kenneth's, not done)

None of these has been done; the build was tested with fakes only.

- [ ] Xiaomi 13T Pro layout of the Scan tab and a job's candidate cards (tab bar
      with five tabs, no clipped text, REJECT/CAUTION visible).
- [ ] Telegram delivery: a started scan sends "Scan done" (and "Scan failed" for
      a failure) to your chat.
- [ ] Real push delivery over Caddy HTTPS: a finished scan arrives as a
      notification with the phone locked and the app closed.
- [ ] The permission prompt appears once when you tap **Turn on notifications**,
      and turning it off stops the notices.
- [ ] Tapping the notification opens the app on that job's result.
- [ ] Start with the phone then put to sleep: the job still finishes; Cancel
      stops a running job.

### Real-phone checks for MOBILE-SCHEDULED-RESULTS (Kenneth's, not done)

None of these has been done; the build was tested with fakes only.

- [ ] The Scan tab shows a saved scan's phone and scheduled runs labelled
      **Phone** / **Scheduled**, the newer marked **Latest**, on the Xiaomi 13T
      Pro without clipped text.
- [ ] **Run now** on the PC: a "Scheduled scan done" notification arrives with
      the phone locked, and tapping it opens that run's candidate cards.
- [ ] A scheduled run's cards match the same run's results on the desktop.

### Real-phone checks for MOBILE-P3-PAPER-TRADE (Kenneth's, not done)

None of these has been done; the build was tested with fakes only. Use the Tradier
sandbox.

- [ ] Send a limit order well below the market: the status reads **Working**.
- [ ] **Cancel order**: the status reads Cancelled and the Portfolio row disappears.
- [ ] Send one that fills: quantity and price match the Portfolio row.
- [ ] The fingerprint prompt appears on the real phone at **Confirm with
      fingerprint**, and a cancelled prompt sends nothing.
