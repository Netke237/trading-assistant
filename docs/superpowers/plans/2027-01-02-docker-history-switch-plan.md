# DOCKER-HISTORY-SWITCH plan (#1192)

Make it possible to switch on scan evidence history (#943) when the backend runs under Docker Compose. Retention stays off by default. Base and PR target: `integration/trend-validation-875`.

## What was confirmed in real containers (2027-01-02, unchanged code, throwaway PostgreSQL 15)

1. With `SCAN_EVIDENCE_HISTORY_ENABLED=True` given to Compose, the rendered config does not contain it and the backend reads `False`.
2. `docker compose exec backend alembic upgrade head` fails: `No 'script_location' key found in configuration`. `/app` in the image holds only `app`, `config`, `scripts`, `requirements.txt`.
3. New: on an empty database the backend cannot start (`recover_interrupted` needs `scan_reports`) and restarts in a loop, so `docker compose exec` is not a usable way to run the first migration. `docker compose run --rm backend ...` is: it starts the database, waits until it is healthy, and does not need a running backend.
4. New: `docker compose restart backend` keeps the old environment. A changed value reaches the container only through `docker compose up -d backend`, which recreates it. This holds for the kill switch too.

## Changes (one ticket)

1. `docker-compose.yml`, backend `environment:`: add `SCAN_EVIDENCE_HISTORY_ENABLED: ${SCAN_EVIDENCE_HISTORY_ENABLED:-False}`. The `:-` form also covers a variable set to an empty value, which the backend's boolean setting would otherwise refuse at startup.
2. `backend/Dockerfile`: `COPY migrations/ ./migrations/` after the `config/` line. `migrations/` contains `alembic.ini`, and `script_location = migrations` resolves from `/app`.
3. `docs/infrastructure-setup.md`:
   - Quick start: before the first `docker compose up -d`, build the image and migrate. Point to `.env.example`'s note that the backend container needs `db:5432` in `DATABASE_URL`, not `localhost:5433`.
   - "Running Migrations": `docker compose build backend`, then `docker compose run --rm backend alembic -c migrations/alembic.ini upgrade head`, then `docker compose up -d backend`. Say why: migrations are in the image while `backend/app` is mounted from the checkout, so without a rebuild the command applies only the image's older migrations and still reports success. Nothing migrates at container start.
   - New revisions: run `alembic -c migrations/alembic.ini revision --autogenerate -m "..."` in `backend/` on the host. In the container the file would be lost with it.
   - "Resetting the Database": migrate before `up -d`.
4. `docs/search-profiles/redesign/P04-943-evidence-history-runbook.md`:
   - Switching on, two routes. Docker Compose: build, migrate, check `alembic -c migrations/alembic.ini current` prints `b6e1f4a8c2d7` or later with `(head)`, only then set `SCAN_EVIDENCE_HISTORY_ENABLED=True` in the root `.env`, then `docker compose up -d backend`. Outside Docker (`start-backend.bat`): the script migrates before it starts the backend; set the value and restart.
   - State the consequence of the wrong order: table missing, report saves fail, startup can fail.
   - Kill switch under Compose: set `False`, `docker compose up -d backend` (not `restart`).
   - Remove the now false sentence that the variable is not listed in `docker-compose.yml`.
5. `backend/migrations/README` and the one `alembic upgrade head` mention in `docs/architecture.md`: add `-c migrations/alembic.ini`, run from `backend/`.

Not in scope: retention on, migrating at container start, schema changes, other settings Compose does not pass.

## Tests (`backend/tests/test_docker_history_switch.py`), red first

- T1 Compose passes the switch: resolve the backend's `environment` value from `docker-compose.yml` with a small `${NAME:-default}` resolver in the test and feed it to `Settings`: unset -> `False`, empty -> `False`, `True` -> `True`, `False` -> `False`. Red today: the key is missing.
- T2 the image can run Alembic: copy only what `backend/Dockerfile` copies into an empty directory and run `alembic -c migrations/alembic.ini current` there as a subprocess, against a temporary SQLite file (`current` loads `alembic.ini`, `env.py` and every model, and changes nothing). Exit code 0. Then `alembic -c migrations/alembic.ini heads` prints exactly one head. Red today: no `migrations/` in that directory.
- T3 no command in `docs/infrastructure-setup.md` or the runbook runs `alembic` without `-c migrations/alembic.ini`. Red today: two commands.

The tests need no Docker.

## Container checks (the acceptance criteria), on a freshly built image

- A1 unset / empty / `True` / `False` read inside the container.
- A2 the documented commands on an empty PostgreSQL volume: version is head, `scan_evidence_history` exists.
- A3 switch on and migrated: backend becomes healthy, a finished scan report gets one history row.
- A4 kill switch: `False` + `up -d`, a further finished report adds no row, the old row stays.
- A5 upgrade path: a database at `f7a2c9d41b83` with an existing report goes to head and keeps the report. Same database with the switch on and not migrated: the report save fails (the documented reason for the order).

Sandbox limits, to be stated in the PR: `deb.debian.org` is not reachable, so the local base image tagged `python:3.11-slim` is the official `python:3.11` (which already holds `gcc` and `libpq-dev`) plus the sandbox CA; the Dockerfile itself runs unmodified. The guard hook forbids touching `.env` files, so values reach Compose from the shell environment.

## Door

Two-way: no schema change, nothing deletes data, the switch stays off, no money, orders, messages or safety rules. Shipping it changes nothing until someone runs a command or sets the variable.
