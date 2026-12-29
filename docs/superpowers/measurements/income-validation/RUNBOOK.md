# Income Stage 2A validation: Phase 2B runbook (mini PC)

Runs the study of [`PROTOCOL.md`](PROTOCOL.md) on the real stored bars. The study only reads the database. Steps 1 and 2 are the exception: they change the retention setting and ingest bars.

Commands are PowerShell, from the repo root, with the backend running (`start-backend.bat`, port 8000).

**Time.** The run with sensitivity sweeps may take **hours** on the 17-year range: it costs about 9 times a `--skip-sensitivity` run, and nearly all of it is in scipy `norm.cdf`. Do not stop it because it is silent; it prints only at the end.

## 0. Before you start

```powershell
git status                                   # clean, on the commit you want in the report
backend\.venv\Scripts\python.exe --version   # must be 3.11
git log -1 --format="%h %cd" -- backend/config/income_rules.yaml backend/config/contract_rules.yaml
```

The run reads both YAML files as they are on disk. Check their values against PROTOCOL.md sections 2 and 4; if one differs, stop.

## 1. Keep the history: `history_years` 19 or 20 (before any ingest)

The nightly job deletes every `ohlcv_daily` row older than `today - history_years * 365`, for all symbols. The default 17 omits 2009, and 18 starts pruning 2009-01-02 on 2026-12-30.

| Value | Keeps all of 2009 until | Warm-up before 2009 (run today, 2026-12-29) |
| --- | --- | --- |
| `19` | 2027-12-29 | bars from 2008-01: Gates 1 and 3 fail closed until about September 2009 |
| **`20` (use this)** | 2028-12-28 | bars from 2007-01: the 89-week cloud is ready before 2009 |

In `backend/config/settings.yaml` (copy it from `settings.example.yaml` if it does not exist):

```yaml
scheduling:
  history_years: 20
```

Leave the other keys as they are. Check: `Invoke-RestMethod http://localhost:8000/settings/scheduling` shows `history_years: 20`. Keep this value until the study is finished.

## 2. One-time backfill (21 symbols)

Raising `history_years` does **not** backfill the older years of a symbol that is already stored. This needs `force_backfill`, with the same `years` as step 1, for the 14 non-index ETFs and leveraged partners, plus `SPY` and the 6 pre-2010 mega caps.

```powershell
$body = @{
  years = 20
  force_backfill = $true
  symbols = @(
    'QQQ','IWM','SMH','TQQQ','TNA','SOXL','NVDL','TSLL','AAPU','MSFU','AMZU','GGLL','FBL','AVL',
    'SPY',
    'NVDA','AAPL','MSFT','AMZN','GOOGL','AVGO'
  )
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/data/ingest -ContentType 'application/json' -Body $body
Invoke-RestMethod http://localhost:8000/api/data/ingest/status    # repeat until status is "completed"
```

The reply to the POST must show `total: 21` and `years: 20` (HTTP 409: another ingestion is running; wait and retry). In the final status check `failed` is 0 and read any errors; if the Tiingo budget ran out, run it again later for the symbols that failed.

`META` and `TSLA` listed after 2009 (2012, 2010), so they are not in the list. Funds that listed later start at their listing date (`AVGO` in 2009).

## 3. VIX file

The committed file ends 2026-11-27. Either accept that (later sessions give no trades, and any trade whose expiry settles after that date is left out, winner or loser; PROTOCOL.md limit 9) or run with a refreshed **copy**. Never edit the committed directory, which other studies pin.

```powershell
$vix = "$env:USERPROFILE\income-vix"
Copy-Item -Recurse docs\superpowers\measurements\options-profiles\data $vix
curl.exe -sSfo "$vix\VIX.csv" https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv
backend\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0,'backend'); from app.services.income_validation_data import sha256_lf; from pathlib import Path; print(sha256_lf(Path(sys.argv[1])))" "$vix\VIX.csv"
```

Put the printed hash into `files.VIX.csv.sha256` in `$vix\MANIFEST.json` (update `last_date` and `rows` too), and add `--vix-dir $vix` to the commands below. The report records the hash and last date.

## 4. Run

Set the connection string in this shell only. Use the values the backend uses (Postgres on host port 5433, database `TradingAssistantDB`); a `+asyncpg` suffix is accepted. The report never contains it. Do not paste it into an issue or commit it.

```powershell
cd backend
$env:DATABASE_URL = "postgresql://<user>:<password>@localhost:5433/TradingAssistantDB"
```

First a data check (minutes, not hours):

```powershell
.venv\Scripts\python.exe scripts\income_validation_study.py --start 2009-01-01 --end 2026-12-31 --skip-sensitivity --out "$env:TEMP\income-check"
```

In `$env:TEMP\income-check\report.md`, section **Inputs**, check only this:

- the first line is `REAL DATA`;
- `missing_symbols` is `none`;
- `SPY`, `QQQ` and the mega caps listed before 2009 start in January 2007 (with 20 years), `GOOGL` and `AAPL` included;
- note any `raw_scale_unknown` symbols.

Fix data problems now (repeat step 2). This run also prints verdicts: **change no parameter, config value or symbol list because of them.**

Then the run of record, in the background or overnight, with the PC kept awake:

```powershell
.venv\Scripts\python.exe scripts\income_validation_study.py --start 2009-01-01 --end 2026-12-31 --out ..\docs\superpowers\measurements\income-validation\phase-2b
```

## Flags

| Flag | Meaning |
| --- | --- |
| `--out DIR` | required; gets `report.json` and `report.md` |
| `--dsn DSN` | instead of `DATABASE_URL` (puts the password in the shell history) |
| `--bars-json PATH` | fixture bars, no database; not with `--dsn`; report is `FIXTURE - NOT EVIDENCE` |
| `--start`, `--end` | `YYYY-MM-DD`; defaults 2009-01-01 and today. **Pass `--end`**: a real run ending after 2026-12-31 is refused (macro coverage) |
| `--vix-dir DIR` | VIX file and manifest |
| `--macro-dir DIR` | macro CSV and manifest (default `data/` here) |
| `--macro-csv PATH` | fixture runs only; refused on a database run |
| `--symbols ...` | override for smoke tests (`SPY`, `QQQ` always added); **do not use for the real run** |
| `--skip-sensitivity` | leaves out the eight sensitivity runs |

Exit code 0: both files written. Exit code 2: the message on stderr says why (bad manifest, macro coverage, no DSN, database read failed).

## 5. Result

`docs/superpowers/measurements/income-validation/phase-2b/report.md` and `report.json`. Commit both with the settings used (history years, VIX hash, commit), and hand them to Kenneth. The **Verdicts** table is a recommendation; adopting a variant is Kenneth's decision, and nothing changes until then. An example of the layout is in [`fixture-example/`](fixture-example/report.md).
