# Mobile access - setup guide (backend half, MOBILE-P1A)

This guide puts the backend behind a passkey so a phone on your own VPN can
read it from outside the mini PC, read-only. It covers the backend, Caddy, DNS
and the Firewalla. The phone app itself (the screens, Chrome install, the
Xiaomi battery settings, registering the passkey on the phone) is the next
piece of work, #719; those sections are marked below.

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
  lets it through only with a passkey session, read-only.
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
| Edge, session, any method except GET/HEAD/OPTIONS | 403 read-only. |
| Edge, session, path under `/settings/credentials`, `/broker`, `/auto-trade` | 403, any method. |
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
   environment in step 6. Never commit it.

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
   `FORWARDED_ALLOW_IPS=*`. `start-backend.bat` does not pass
   `--no-proxy-headers` today: add it to the `uvicorn` line yourself (see
   "Needs Kenneth"). The guard does not depend on this flag (any request with a
   forwarded header and no secret is refused before the peer address is looked
   at); it is defence in depth. The passkey challenges and the login rate
   limiter live in memory, which assumes a single worker (the default).

4. Restart the backend (`start-backend.bat`; it also runs `alembic upgrade head`,
   which creates the three passkey tables on PostgreSQL; on SQLite the backend
   creates them itself at startup).

5. Look in the console of the backend for the policy line. It must read like
   this (values are yours):

   ```
   mobile access policy: active; edge secret set; api host api.<domain>; trusted direct networks 127.0.0.0/8, ::1/128, <lan-subnet>; edge requests need a passkey session (14 days), read-only (GET/HEAD/OPTIONS only), denied for any method: /settings/credentials, /broker, /auto-trade; passkey login mounted at /api/mobile-auth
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
   launcher already serves it there) and the backend on `127.0.0.1:8000`.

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
the backend). `https://app.<domain>` must load the app shell.

Once a login has worked (needs the phone app, #719), copy the session cookie
`bamendjou_session` from the browser's developer tools (Application > Cookies,
`api.<domain>`; it is HttpOnly so a script cannot read it, the tools can) and
check:

```powershell
$c = "bamendjou_session=<cookie value>"
curl.exe -i https://api.<domain>/api/watchlist -H "Cookie: $c"                       # [200]
curl.exe -i -X POST https://api.<domain>/api/watchlist -H "Cookie: $c" `
  -H "Content-Type: application/json" --data "{}"                                    # [403 read-only]
curl.exe -i https://api.<domain>/broker/ -H "Cookie: $c"                             # [403 not available]
```

## Step 6 - first enrolment with the CLI

Passkeys are created and removed only with an enrolment code from the console
of the mini PC. There is no network path around it.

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
  `enrol` once for each, and use each code in the app's registration screen.
  Registration itself happens in the phone app (added with the phone app,
  #719). Failed codes and failed logins are rate limited to 5 per minute.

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

## Known caveats

- **One shared rate-limit bucket.** The login and code rate limiter (5 failures
  per minute) is keyed on the connecting address. Through Caddy that address is
  always the proxy (`127.0.0.1`), so all edge clients share one bucket: five
  bad attempts from anywhere briefly lock the login for everyone. Acceptable
  for one user; it is not a per-client limit.
- The websocket (`/ws/alerts`, the chart socket) needs the session cookie like
  any other edge request; without it the socket is closed (4401).
- `app.<domain>` is only the app shell. All data comes from `api.<domain>`, which
  is where the passkey is enforced.

## Phone app sections - added with the phone app (#719)

These are intentionally empty until #719 lands:

- Frontend variable `MOBILE_API_BASE_URL` (the runtime API address for the phone
  screens). *Added with the phone app (#719).*
- Installing the app in Chrome on the phone. *Added with the phone app (#719).*
- Xiaomi battery and Autostart settings. *Added with the phone app (#719).*
- Registering the passkey on the phone with the enrolment code. *Added with the
  phone app (#719).*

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
- [ ] Add `--no-proxy-headers` to the `uvicorn` line of `start-backend.bat`
      (it is not there today; this guide does not change that file).
- [ ] Firewalla Purple: WireGuard server and phone client; DNS rebinding
      allowance or local DNS override for both names (and VPN clients using the
      Firewalla as DNS); the rule blocking VPN clients from TCP 3001 and 8000.
- [ ] Windows Firewall: inbound 443; no port forwarding on the router.
- [ ] Caddy with the Cloudflare DNS module installed as a Windows service that
      starts at boot, certificates issued, `Caddyfile` upstreams `127.0.0.1`.
- [ ] Run the smoke tests of step 5 and confirm every expected result,
      including that the VPN cannot reach `<lan-ip>:3001` or `:8000`.
- [ ] Enrol two passkeys (phone and spare) with `enrol`; after the phone app
      exists (#719), run the logged-in checks (read 200, write 403, `/broker`
      403) and test `reset` once.
