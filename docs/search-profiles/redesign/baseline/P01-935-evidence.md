# P01 #935 synthetic Options read-back

This is the historical baseline. The [#936 projection follow-up](../P01-936-projection.md) converted the eight expected failures to passing regressions on the integration work branch.

The fixture stage uses a fixed-date typed Options result at schema version 3. The phone job launches the real runner and report lifecycle with a fake scan core. A fresh SQLite session reads the completed job result. A separate session uses its stored `report_run_id` to read the matching report's result. A fresh HTTP GET through ASGI reads the phone job card. The report read decodes the saved envelope as written.

| Fixture | Observed |
| --- | --- |
| UPS 110 call | `UPS\|110\|2027-06-18\|C` and the selected strike, expiry and right survive in both records and the card. |
| BRK.B 22.5 put with a bear-call spread | `BRK.B\|22.5\|2027-06-18\|P` stays the selected option. The 25 sell and 30 buy calls retain their own right, expiry and quantity of 1 in that order. |
| TBD, impossible calendar date, date decorated with a fake secret | Both stored results contain empty identity strings and corresponding unavailable flags and paths. The phone card returns null for the label and expiry while retaining strike, right and stock score. The synthetic credential also stays out of raw projection output and unavailable paths. |
| Supported-version job with stripped identity | The card responds 200 with a null label and expiry. It retains DTE and score. |
| Unsupported-version job with intact stored identity | The card responds 404. The synthetic stored result still contains the original label and expiry. |

| Unresolved projection case | Observed at this base | Desired under #936 |
| --- | --- | --- |
| Individually shaped labels contradict the selected symbol, strike, date or right | The projector retains each conflicting label with no unavailable marker. | The label is unavailable. |
| Individually shaped dates or labels appear in non-Options candidate, setup, request or diagnostics slots | The raw projector retains the string at each tested path with no unavailable marker. | Identity outside the authorized paths is unavailable. |

The eight expected failures are strict and scoped to their identity assertions. Run with `--runxfail` to see the eight actual projection values reported as assertion failures. These are synthetic projection results. The cases provide no evidence about live archives, provider output, order selection, tracking, scheduling, desktop hydration, visual parity, recovery or release gates. The broader scope and unresolved findings remain in [P01](../P01.md).

## Backend verification

Python 3.11.18. From `backend/`, run the following in Bash with the Python 3.11 virtual environment available. The worktree used `/workspace/trading-assistant/.venv/bin/python`.

```bash
PY311=/workspace/trading-assistant/.venv/bin/python
run_fixture_tests() (
  local isolated
  isolated=$(mktemp -d /tmp/935-pytest.XXXXXX)
  trap 'rm -rf -- "$isolated"' EXIT
  env -i PATH=/usr/bin:/bin HOME="$isolated" XDG_CACHE_HOME="$isolated/cache" \
    PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 \
    DATABASE_URL="sqlite+aiosqlite:///$isolated/bootstrap.db" \
    BAMENDJOU_SCAN_SCHEDULE_PATH="$isolated/bootstrap-schedule.yaml" \
    "$PY311" -m pytest -p no:cacheprovider "$@"
)
run_fixture_tests -q tests/test_scan_report_lifecycle.py tests/test_scan_job_runner.py
run_fixture_tests -q tests/test_scan_report_lifecycle.py tests/test_scan_job_runner.py \
  tests/test_phone_trade_card.py
run_fixture_tests --runxfail -q --tb=short tests/test_scan_report_lifecycle.py \
  -k 'contradictory_selected_option or wrong_path_option_identity'
```

The two-module run returned 68 passed and 8 expected failures. With the adjacent phone trade card module, the run returned 80 passed and 8 expected failures. The explicit reproduction returned 8 failures from the targeted assertion. For sabotage, a temporary test-only monkeypatch changed the job's UPS label to 115 and reversed the report's spread legs. The following selection returned 2 failures at the job label and report leg assertions, respectively. The sabotage patch was removed.

```bash
run_fixture_tests -q --tb=short tests/test_scan_job_runner.py -k preserve_option_identity
```

The pytest process starts with an allowlisted environment and unique temporary database and schedule paths before `conftest.py` imports the app. The job fixture shares a disposable SQLite session factory between the runner and report lifecycle and replaces the runner/router schedule store with disposable storage. The new job identity cases deny Python socket connect and DNS calls and check for zero attempts. The app uses ASGI transport without lifespan startup. The notification boundary records only the synthetic job summary and bypasses channel dispatch and push. The scan core is a fake. The socket guard applies at Python's socket boundary during the new job identity tests.

## Independent code audit

Round 1 reviewed the exact `bdff0824..834ba988` test and evidence diff. Reviewer `p935codeaudit` found zero gate issues. The independent Python 3.11 run repeated the 80 passes and 8 expected failures. A separate `--runxfail` run reproduced all eight with the intended identity assertions. This verdict covers the fixture stage. The original P01 audit cap and unresolved product changes remain in [P01](../P01.md).
