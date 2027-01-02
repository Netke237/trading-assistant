# DOCKER-HISTORY-SWITCH plan (#1192)

Make it possible to switch on scan evidence history (#943) when the backend runs under Docker Compose. Retention stays off by default. Base and PR target: `integration/trend-validation-875`.

## What was confirmed in real containers (2027-01-02, unchanged code, throwaway PostgreSQL 15)

1. With `SCAN_EVIDENCE_HISTORY_ENABLED=True` given to Compose, the rendered config does not contain it and the backend reads `False`.
2. `docker compose exec backend alembic upgrade head` fails: `No 'script_location' key found in configuration`. `/app` in the image holds only `app`, `config`, `scripts`, `requirements.txt`.
3. New: on an empty database the backend cannot start (`recover_interrupted` needs `scan_reports`) and restarts in a loop, so `docker compose exec` is not a usable way to run the first migration. `docker compose run --rm backend ...` is: it starts the database, waits until it is healthy, and does not need a running backend.
4. New: `docker compose restart backend` keeps the old environment. A changed value reaches the container only through `docker compose up -d backend`, which recreates it. This holds for the kill switch too.
5. New (plan round 1, F1; reproduced): recreating the backend container discards everything it saved outside the database. `risk_rules.yaml`, `settings.yaml`, `local_credentials.yaml`, `scan_schedule.yaml`, `strategy_params.yaml`, `strategy_watches.local.yaml`, the other schedule files everything in `/app/data`, `/app/alert_dedup.json`, the trade audit log (`/app/audit.log`, `/app/audit-<year>-<month>.log`) and `/app/sent_messages.log` live only in the container's writable layer; only `backend/app` is mounted. A premium stop saved as 0.40 read 0.60 again after `up -d` with a changed value. This is older than this change ("Update Images" has it too), but switching on and the kill switch both need the recreation. The save-and-restore steps below were run and kept 0.40, the file owner (`appuser`), an audit-log line and a later save.

## Changes (one ticket)

1. `docker-compose.yml`, backend `environment:`: add `SCAN_EVIDENCE_HISTORY_ENABLED: ${SCAN_EVIDENCE_HISTORY_ENABLED:-False}`. The `:-` form also covers a variable set to an empty value, which the backend's boolean setting would otherwise refuse at startup.
2. `backend/Dockerfile`: `COPY migrations/ ./migrations/` after the `config/` line. `migrations/` contains `alembic.ini`, and `script_location = migrations` resolves from `/app`.
3. `docs/infrastructure-setup.md`:
   - Quick start: before the first `docker compose up -d`, build the image and migrate. Point to `.env.example`'s note that the backend container needs `db:5432` in `DATABASE_URL`, not `localhost:5433`.
   - "Running Migrations": `docker compose build backend`, then `docker compose run --rm backend alembic -c migrations/alembic.ini upgrade head`, then `docker compose up -d backend`. Say why: migrations are in the image while `backend/app` is mounted from the checkout, so without a rebuild the command applies only the image's older migrations and still reports success. Nothing migrates at container start.
   - New revisions: run `alembic -c migrations/alembic.ini revision --autogenerate -m "..."` in `backend/` on the host. In the container the file would be lost with it.
   - "Resetting the Database": migrate before `up -d`, with a pointer to the section below.
   - New section "Files lost when the backend container is recreated", placed before "Running Migrations". It lists what is lost (confirmed item 5) and when (`up -d` after a new image or a changed variable, and `down`; not `restart` or `stop`), then gives the steps. No binary data goes through `>` or a pipe, because Windows PowerShell 5.1 corrupts it. The steps also work when the backend cannot start, and the old container stays available as an image until the operator has checked the result.
     1. `docker compose stop backend`, so nothing is written meanwhile, then `docker diff tradingassistant-backend`. To keep: every `A` or `C` file under `/app/config`, plus `data`, `alert_dedup.json`, `audit.log`, each `audit-*.log` and `sent_messages.log` where listed.
     2. `docker commit tradingassistant-backend backend-before-recreate`: a full copy of the old container.
     3. `docker run --name backend-settings backend-before-recreate tar -C /app -cf /tmp/backend-settings.tar <every path from step 1, without /app/>`, `docker cp backend-settings:/tmp/backend-settings.tar .`, `docker rm backend-settings`, then `tar -tf backend-settings.tar` must list every one of them. If not, stop here and repeat this step: nothing is lost yet.
     4. `docker compose up --no-start backend` recreates the container without starting it, so no monitor runs on default risk settings. Put the files back: `docker cp - tradingassistant-backend:/app < backend-settings.tar`; in PowerShell `cmd /c "docker cp - tradingassistant-backend:/app < backend-settings.tar"`. A tar stream keeps the owner; copying loose files makes them unwritable for the app.
     5. `docker compose up -d backend`, then check Settings > Risk and the saved schedules in the app. If something is missing, `backend-before-recreate` still holds it: repeat from step 3.
     6. Only then `docker image rm backend-before-recreate` and delete `backend-settings.tar`. Both can hold broker credentials: never push or commit them.
     If an update also changed one of these files in the repo, restoring brings the old file back: compare the two first.
     The PowerShell line is written from its documented behaviour; there is no Windows machine here to run it on. The docs say so.
   - "Running Migrations" and "Update Images" point to this section before their `up -d`.
4. `docs/search-profiles/redesign/P04-943-evidence-history-runbook.md`:
   - Switching on, two routes. Docker Compose: build, migrate, check `alembic -c migrations/alembic.ini current` prints `b6e1f4a8c2d7` or later with `(head)`, only then set `SCAN_EVIDENCE_HISTORY_ENABLED=True` in the root `.env`, then recreate the backend with the save-and-restore steps of `docs/infrastructure-setup.md`. Outside Docker (`start-backend.bat`): the script migrates before it starts the backend; set the value and restart.
   - State the consequence of the wrong order: table missing, report saves fail, startup can fail.
   - Kill switch under Compose: set `False`, then recreate the backend with the same save-and-restore steps (`restart` keeps the old value). The warning stands next to the command, not only in the other file. The same steps work when the backend cannot start.
   - Remove the now false sentence that the variable is not listed in `docker-compose.yml`.
5. `backend/migrations/README` and the one `alembic upgrade head` mention in `docs/architecture.md`: add `-c migrations/alembic.ini`, run from `backend/`.

Not in scope: retention on, migrating at container start, schema changes, other settings Compose does not pass, a volume for the saved settings (it would hide updated rule files of later images, so it needs its own design; logged as a follow-up).

## Tests (`backend/tests/test_docker_history_switch.py`), red first

- T1 Compose passes the switch: resolve the backend's `environment` value from `docker-compose.yml` with a small `${NAME:-default}` resolver in the test and feed it to `Settings`: unset -> `False`, empty -> `False`, `True` -> `True`, `False` -> `False`. Red today: the key is missing.
- T2 the image can run Alembic: copy only what `backend/Dockerfile` copies into an empty directory and run `alembic -c migrations/alembic.ini current` there as a subprocess, against a temporary SQLite file (`current` loads `alembic.ini`, `env.py` and every model, and changes nothing). Exit code 0. Then `alembic -c migrations/alembic.ini heads` prints exactly one head. Red today: no `migrations/` in that directory.
- T3 no command in `docs/infrastructure-setup.md`, the runbook, `backend/migrations/README` or `docs/architecture.md` runs `alembic` without `-c migrations/alembic.ini`. Red today.

The tests need no Docker.

## Container checks (the acceptance criteria), on a freshly built image

- A1 unset / empty / `True` / `False` read inside the container.
- A2 the documented commands on an empty PostgreSQL volume: version is head, `scan_evidence_history` exists.
- A3 switch on and migrated: backend becomes healthy, a finished scan report gets one history row.
- A4 kill switch: `False` + `up -d`, a further finished report adds no row, the old row stays. A non-default premium stop saved through `POST /settings/risk` and a line in `audit.log` survive switching on and the kill switch when the documented steps are followed.
- A5 upgrade path: a database at `f7a2c9d41b83` with an existing report goes to head and keeps the report. Same database with the switch on and not migrated: the report save fails (the documented reason for the order).

Sandbox limits, to be stated in the PR: `deb.debian.org` is not reachable, so the local base image tagged `python:3.11-slim` is the official `python:3.11` (which already holds `gcc` and `libpq-dev`) plus the sandbox CA; the Dockerfile itself runs unmodified. The guard hook forbids touching `.env` files, so values reach Compose from the shell environment.

## Door

Two-way: no schema change, no code deletes data (the documented recreation steps keep the saved files), the switch stays off, no money, orders, messages or safety rules. Shipping it changes nothing until someone runs a command or sets the variable.
