FIXTURE - NOT EVIDENCE

# Income Stage 2A Validation Study

## Inputs

| Field | Value |
| --- | --- |
| bar_source | bars_json |
| bars_file | bars.json |
| start | 2024-11-05 |
| end | 2025-03-11 |
| skip_sensitivity | False |
| git_commit | 6118702bd6726680d86cdff50fe45e9cad0350c7 |
| raw_scale_unknown | QQQ, SPY, TSLA |
| missing_symbols | none |
| vix_file | VIX.csv |
| vix_sha256 | a33f410d9591040a01f2c6441f5ca553453a8c50e55ffe04a327897af6e12aac |
| vix_range | 2024-10-01..2025-03-11 (110 rows, verified=True) |
| macro_file | macro.csv |
| macro_sha256 | 5e650d941fceae550752233e21806fa2640593fcd09d97109c52f8bede20e92a |
| macro_range | 2026-12-16..2026-12-16 (1 rows, verified=False) |
| macro_coverage | n/a..n/a |

### Symbol Coverage

| Symbol | Bars | First Date | Last Date | raw_scale_unknown |
| --- | --- | --- | --- | --- |
| QQQ | 110 | 2024-10-01 | 2025-03-11 | True |
| SPY | 110 | 2024-10-01 | 2025-03-11 | True |
| TSLA | 110 | 2024-10-01 | 2025-03-11 | True |

## Synthetic Chains

- `no_iv_inputs`: 0

| Symbol | As Of | Status | Spot | Expiry | DTE | Rows |
| --- | --- | --- | --- | --- | --- | --- |
| QQQ | 2025-03-11 | ok | 353.5176 | 2025-04-11 | 31 | 212 |
| SPY | 2025-03-11 | ok | 404.0201 | 2025-04-11 | 31 | 242 |
| TSLA | 2025-03-11 | ok | 31.6962 | 2025-04-11 | 31 | 19 |

## Gate Replay

- `daily_lookback_days`: 1137
- `trading_days`: 85
- `signal_sessions`: 84
- `partner_not_listed_drops`: 84

| Run | Sessions | G1 Pass | G1 Unsafe | G2 Pass | G2 No IV | G2 No Bars | G2 Partner Unlisted | G3 Pass | G4 Pass | G5 Pass | Signals | No Fill G1 | Fill Candidates |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| full | 84 | 0 | 84 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate1 | 84 | 84 | 0 | 84 | 0 | 0 | 84 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate3 | 84 | 0 | 84 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate4 | 84 | 0 | 84 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate5 | 84 | 0 | 84 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| mechanical | 84 | 84 | 0 | 84 | 0 | 0 | 84 | 0 | 0 | 0 | 84 | 0 | 84 |

## Trades

- `contracts_per_trade`: 1 (collateral = `strike * 100`)

| Run | Variant | Candidates | No Fill | No Put | Skipped Overlap | Incomplete | VIX Missing | Completed |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| full | monthly_churn | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| full | low_risk_weekly | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| full | set_and_forget | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| full | aggressive_assignment | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate1 | monthly_churn | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate1 | low_risk_weekly | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate1 | set_and_forget | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate1 | aggressive_assignment | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate3 | monthly_churn | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate3 | low_risk_weekly | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate3 | set_and_forget | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate3 | aggressive_assignment | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate4 | monthly_churn | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate4 | low_risk_weekly | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate4 | set_and_forget | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate4 | aggressive_assignment | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate5 | monthly_churn | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate5 | low_risk_weekly | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate5 | set_and_forget | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| drop_gate5 | aggressive_assignment | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| mechanical | monthly_churn | 84 | 0 | 0 | 66 | 12 | 0 | 6 |
| mechanical | low_risk_weekly | 84 | 0 | 0 | 58 | 6 | 0 | 20 |
| mechanical | set_and_forget | 84 | 0 | 4 | 37 | 42 | 0 | 1 |
| mechanical | aggressive_assignment | 84 | 0 | 84 | 0 | 0 | 0 | 0 |

## Statistics

- Splits: evaluation = entry from 2009-01-01 with expiry <= 2024-12-31; purged = entry before 2025-01-01 with expiry on or after it (counted only); holdout = entry 2025-01-01..2026-12-31.
- Returns are net return on collateral as fractions. CI = 95% bootstrap of the mean, resampling entry months.
- Skipped Overlap is split by the skipped signal's entry date.

| Run | Variant | Split | Trades | Symbols | Mean RoC | Med RoC | Mean Ann RoC | Assign Rate | Early Exit Rate | P5 RoC | Worst RoC | Tail Adj | CI Low | CI High | Skipped Overlap |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| full | monthly_churn | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| full | monthly_churn | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| full | monthly_churn | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| full | low_risk_weekly | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| full | low_risk_weekly | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| full | low_risk_weekly | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| full | set_and_forget | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| full | set_and_forget | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| full | set_and_forget | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| full | aggressive_assignment | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| full | aggressive_assignment | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| full | aggressive_assignment | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate1 | monthly_churn | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate1 | monthly_churn | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate1 | monthly_churn | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate1 | low_risk_weekly | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate1 | low_risk_weekly | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate1 | low_risk_weekly | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate1 | set_and_forget | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate1 | set_and_forget | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate1 | set_and_forget | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate1 | aggressive_assignment | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate1 | aggressive_assignment | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate1 | aggressive_assignment | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate3 | monthly_churn | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate3 | monthly_churn | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate3 | monthly_churn | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate3 | low_risk_weekly | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate3 | low_risk_weekly | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate3 | low_risk_weekly | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate3 | set_and_forget | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate3 | set_and_forget | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate3 | set_and_forget | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate3 | aggressive_assignment | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate3 | aggressive_assignment | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate3 | aggressive_assignment | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate4 | monthly_churn | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate4 | monthly_churn | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate4 | monthly_churn | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate4 | low_risk_weekly | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate4 | low_risk_weekly | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate4 | low_risk_weekly | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate4 | set_and_forget | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate4 | set_and_forget | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate4 | set_and_forget | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate4 | aggressive_assignment | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate4 | aggressive_assignment | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate4 | aggressive_assignment | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate5 | monthly_churn | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate5 | monthly_churn | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate5 | monthly_churn | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate5 | low_risk_weekly | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate5 | low_risk_weekly | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate5 | low_risk_weekly | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate5 | set_and_forget | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate5 | set_and_forget | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate5 | set_and_forget | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate5 | aggressive_assignment | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| drop_gate5 | aggressive_assignment | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| drop_gate5 | aggressive_assignment | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| mechanical | monthly_churn | evaluation | 2 | 1 | 0.0551 | 0.0551 | 1.3869 | 0.0000 | 1.0000 | 0.0539 | 0.0537 | 1.0225 | n/a | n/a | 34 |
| mechanical | monthly_churn | purged | 2 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| mechanical | monthly_churn | holdout | 2 | 1 | 0.0564 | 0.0564 | 1.2998 | 0.0000 | 1.0000 | 0.0540 | 0.0537 | 1.0449 | 0.0537 | 0.0591 | 32 |
| mechanical | low_risk_weekly | evaluation | 8 | 1 | 0.0123 | 0.0118 | 1.0910 | 0.0000 | 1.0000 | 0.0099 | 0.0099 | 1.2443 | 0.0107 | 0.0132 | 28 |
| mechanical | low_risk_weekly | purged | 2 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| mechanical | low_risk_weekly | holdout | 10 | 1 | 0.0122 | 0.0116 | 1.0894 | 0.0000 | 1.0000 | 0.0099 | 0.0099 | 1.2353 | 0.0121 | 0.0123 | 30 |
| mechanical | set_and_forget | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 37 |
| mechanical | set_and_forget | purged | 1 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| mechanical | set_and_forget | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| mechanical | aggressive_assignment | evaluation | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |
| mechanical | aggressive_assignment | purged | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| mechanical | aggressive_assignment | holdout | 0 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0 |

## Verdicts

- Income adoption bar on the `full` run. A recommendation for review; nothing is changed by it.
- 1: evaluation >= 60 trades on >= 3 symbols and holdout >= 15 trades. 2: evaluation CI low > 0 and holdout mean > 0. 3: beats `mechanical` on mean annualised or tail-adjusted return.
- 4: drawdown > -0.25 in 2020-Q1 and 2022; a window the data does not fully cover does not pass.

| Variant | Verdict | 1 Sample | 2 Edge | 3 Beats Mechanical | 4 Crash DD | Eval Trades | Eval Symbols | Holdout Trades |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| monthly_churn | Inconclusive | False | False | False | False | 0 | 0 | 0 |
| low_risk_weekly | Inconclusive | False | False | False | False | 0 | 0 | 0 |
| set_and_forget | Inconclusive | False | False | False | False | 0 | 0 | 0 |
| aggressive_assignment | Inconclusive | False | False | False | False | 0 | 0 | 0 |

## Crash Windows

- Windows: 2011 2011-05-01..2011-10-31, 2018-Q4 2018-10-01..2018-12-31, 2020-Q1 2020-02-01..2020-04-30, 2022 2022-01-01..2022-12-31.
- Drawdown of the equal-weighted open puts, marked daily on their collateral. Trade figures cover puts entered in the window.

| Run | Variant | Window | Sessions Covered | Max Drawdown | Trades | Assign Rate | Worst RoC | P5 RoC |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| full | monthly_churn | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| full | monthly_churn | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| full | monthly_churn | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| full | monthly_churn | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| full | low_risk_weekly | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| full | low_risk_weekly | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| full | low_risk_weekly | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| full | low_risk_weekly | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| full | set_and_forget | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| full | set_and_forget | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| full | set_and_forget | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| full | set_and_forget | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| full | aggressive_assignment | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| full | aggressive_assignment | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| full | aggressive_assignment | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| full | aggressive_assignment | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | monthly_churn | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | monthly_churn | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | monthly_churn | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | monthly_churn | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | low_risk_weekly | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | low_risk_weekly | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | low_risk_weekly | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | low_risk_weekly | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | set_and_forget | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | set_and_forget | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | set_and_forget | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | set_and_forget | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | aggressive_assignment | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | aggressive_assignment | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | aggressive_assignment | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate1 | aggressive_assignment | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | monthly_churn | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | monthly_churn | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | monthly_churn | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | monthly_churn | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | low_risk_weekly | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | low_risk_weekly | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | low_risk_weekly | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | low_risk_weekly | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | set_and_forget | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | set_and_forget | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | set_and_forget | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | set_and_forget | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | aggressive_assignment | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | aggressive_assignment | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | aggressive_assignment | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate3 | aggressive_assignment | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | monthly_churn | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | monthly_churn | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | monthly_churn | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | monthly_churn | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | low_risk_weekly | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | low_risk_weekly | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | low_risk_weekly | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | low_risk_weekly | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | set_and_forget | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | set_and_forget | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | set_and_forget | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | set_and_forget | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | aggressive_assignment | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | aggressive_assignment | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | aggressive_assignment | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate4 | aggressive_assignment | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | monthly_churn | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | monthly_churn | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | monthly_churn | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | monthly_churn | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | low_risk_weekly | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | low_risk_weekly | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | low_risk_weekly | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | low_risk_weekly | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | set_and_forget | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | set_and_forget | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | set_and_forget | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | set_and_forget | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | aggressive_assignment | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | aggressive_assignment | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | aggressive_assignment | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| drop_gate5 | aggressive_assignment | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| mechanical | monthly_churn | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| mechanical | monthly_churn | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| mechanical | monthly_churn | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| mechanical | monthly_churn | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| mechanical | low_risk_weekly | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| mechanical | low_risk_weekly | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| mechanical | low_risk_weekly | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| mechanical | low_risk_weekly | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| mechanical | set_and_forget | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| mechanical | set_and_forget | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| mechanical | set_and_forget | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| mechanical | set_and_forget | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |
| mechanical | aggressive_assignment | 2011 | 0/128 | n/a | 0 | n/a | n/a | n/a |
| mechanical | aggressive_assignment | 2018-Q4 | 0/63 | n/a | 0 | n/a | n/a | n/a |
| mechanical | aggressive_assignment | 2020-Q1 | 0/62 | n/a | 0 | n/a | n/a | n/a |
| mechanical | aggressive_assignment | 2022 | 0/251 | n/a | 0 | n/a | n/a | n/a |

## Sensitivity

- One change per run against the baseline (spread 8%, r 0.05, flat smile, shipped config).

| Setting | Variant | Eval Trades | Eval Mean RoC | CI Low | CI High | Mechanical Mean RoC | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| baseline | monthly_churn | 0 | n/a | n/a | n/a | 0.0551 | Inconclusive |
| baseline | low_risk_weekly | 0 | n/a | n/a | n/a | 0.0123 | Inconclusive |
| baseline | set_and_forget | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| baseline | aggressive_assignment | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| pullback_lookback_126 | monthly_churn | 0 | n/a | n/a | n/a | 0.0551 | Inconclusive |
| pullback_lookback_126 | low_risk_weekly | 0 | n/a | n/a | n/a | 0.0123 | Inconclusive |
| pullback_lookback_126 | set_and_forget | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| pullback_lookback_126 | aggressive_assignment | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| pullback_lookback_42 | monthly_churn | 0 | n/a | n/a | n/a | 0.0551 | Inconclusive |
| pullback_lookback_42 | low_risk_weekly | 0 | n/a | n/a | n/a | 0.0123 | Inconclusive |
| pullback_lookback_42 | set_and_forget | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| pullback_lookback_42 | aggressive_assignment | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| r_0 | monthly_churn | 0 | n/a | n/a | n/a | 0.0560 | Inconclusive |
| r_0 | low_risk_weekly | 0 | n/a | n/a | n/a | 0.0113 | Inconclusive |
| r_0 | set_and_forget | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| r_0 | aggressive_assignment | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| skew_on | monthly_churn | 0 | n/a | n/a | n/a | 0.0610 | Inconclusive |
| skew_on | low_risk_weekly | 0 | n/a | n/a | n/a | 0.0131 | Inconclusive |
| skew_on | set_and_forget | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| skew_on | aggressive_assignment | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| spread_16pct | monthly_churn | 0 | n/a | n/a | n/a | 0.0549 | Inconclusive |
| spread_16pct | low_risk_weekly | 0 | n/a | n/a | n/a | 0.0117 | Inconclusive |
| spread_16pct | set_and_forget | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| spread_16pct | aggressive_assignment | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| spread_4pct | monthly_churn | 0 | n/a | n/a | n/a | 0.0564 | Inconclusive |
| spread_4pct | low_risk_weekly | 0 | n/a | n/a | n/a | 0.0127 | Inconclusive |
| spread_4pct | set_and_forget | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| spread_4pct | aggressive_assignment | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| vix_spike_pct_15 | monthly_churn | 0 | n/a | n/a | n/a | 0.0551 | Inconclusive |
| vix_spike_pct_15 | low_risk_weekly | 0 | n/a | n/a | n/a | 0.0123 | Inconclusive |
| vix_spike_pct_15 | set_and_forget | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| vix_spike_pct_15 | aggressive_assignment | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| vix_spike_pct_25 | monthly_churn | 0 | n/a | n/a | n/a | 0.0551 | Inconclusive |
| vix_spike_pct_25 | low_risk_weekly | 0 | n/a | n/a | n/a | 0.0123 | Inconclusive |
| vix_spike_pct_25 | set_and_forget | 0 | n/a | n/a | n/a | n/a | Inconclusive |
| vix_spike_pct_25 | aggressive_assignment | 0 | n/a | n/a | n/a | n/a | Inconclusive |

## Track 2: Post-2022 Live Swap Slice

- `full` run trades entered from 2022-01-01. Flag: short history / single regime.

| Variant | Group | Key | Trades | Mean RoC | Med RoC | Assign Rate | P5 RoC | Worst RoC | CI Low | CI High |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |

## Track 3: Underlying Entry Study

- `base_symbols` (14): NVDA, AAPL, MSFT, AMZN, GOOGL, META, TSLA, AVGO, QQQ, IWM, SMH, TQQQ, TNA, SOXL
- `horizons`: 10, 30, 75
- `atr_period`: 14
- `excursion_sign`: long_underlying: mfe=(high-close_t)/denom, mae=(close_t-low)/denom (positive=adverse)
- `evaluation`: 2009-01-01..2024-12-31 (entries with `t + h <= 2024-12-31`)
- `holdout`: 2025-01-01..2026-12-31

### Pooled Forward Outcomes

| Split | Horizon | Cohort | Count | Mean Fwd % | Med Fwd % | Mean Fwd ATR | Med Fwd ATR | Mean MFE % | Mean MAE % | Mean MFE ATR | Mean MAE ATR | Missing | Purged |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| evaluation | 10 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 20 | 20 |
| evaluation | 10 | all | 58 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 2.1154 | 2.1331 | 0.5925 | 0.6158 | 20 | 20 |
| evaluation | 30 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 60 | 60 |
| evaluation | 30 | all | 18 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 1.9872 | 2.2541 | 0.5622 | 0.6461 | 60 | 60 |
| evaluation | 75 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 150 | 20 |
| evaluation | 75 | all | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 150 | 20 |
| holdout | 10 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 20 | 20 |
| holdout | 10 | all | 72 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 2.1731 | 2.0787 | 0.6062 | 0.6022 | 20 | 20 |
| holdout | 30 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 60 | 60 |
| holdout | 30 | all | 32 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 2.1731 | 2.0787 | 0.6062 | 0.6022 | 60 | 60 |
| holdout | 75 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 150 | 20 |
| holdout | 75 | all | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 150 | 20 |

### Per-Symbol Coverage and Data Gaps

| Symbol | In Bars | Sessions | Signals | Warmup Skipped | G3 No Data | G4 No Data | G5 No Data | Missing (10/30/75) | Purged (10/30/75) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| NVDA | False | 0 | 0 | 0 | 0 | 0 | 0 | 0/0/0 | 0/0/0 |
| AAPL | False | 0 | 0 | 0 | 0 | 0 | 0 | 0/0/0 | 0/0/0 |
| MSFT | False | 0 | 0 | 0 | 0 | 0 | 0 | 0/0/0 | 0/0/0 |
| AMZN | False | 0 | 0 | 0 | 0 | 0 | 0 | 0/0/0 | 0/0/0 |
| GOOGL | False | 0 | 0 | 0 | 0 | 0 | 0 | 0/0/0 | 0/0/0 |
| META | False | 0 | 0 | 0 | 0 | 0 | 0 | 0/0/0 | 0/0/0 |
| TSLA | True | 85 | 0 | 0 | 85 | 37 | 6 | 10/30/75 | 10/30/10 |
| AVGO | False | 0 | 0 | 0 | 0 | 0 | 0 | 0/0/0 | 0/0/0 |
| QQQ | True | 85 | 0 | 0 | 85 | 37 | 0 | 10/30/75 | 10/30/10 |
| IWM | False | 0 | 0 | 0 | 0 | 0 | 0 | 0/0/0 | 0/0/0 |
| SMH | False | 0 | 0 | 0 | 0 | 0 | 0 | 0/0/0 | 0/0/0 |
| TQQQ | False | 0 | 0 | 0 | 0 | 0 | 0 | 0/0/0 | 0/0/0 |
| TNA | False | 0 | 0 | 0 | 0 | 0 | 0 | 0/0/0 | 0/0/0 |
| SOXL | False | 0 | 0 | 0 | 0 | 0 | 0 | 0/0/0 | 0/0/0 |

### Per-Symbol Forward Outcomes

| Symbol | Split | Horizon | Cohort | Count | Mean Fwd % | Med Fwd % | Mean Fwd ATR | Med Fwd ATR | Mean MFE % | Mean MAE % | Mean MFE ATR | Mean MAE ATR | Missing | Purged |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TSLA | evaluation | 10 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 10 | 10 |
| TSLA | evaluation | 10 | all | 29 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 3.2432 | 3.2541 | 0.5282 | 0.5551 | 10 | 10 |
| TSLA | evaluation | 30 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 30 | 30 |
| TSLA | evaluation | 30 | all | 9 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 3.0255 | 3.4582 | 0.4931 | 0.5902 | 30 | 30 |
| TSLA | evaluation | 75 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 75 | 10 |
| TSLA | evaluation | 75 | all | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 75 | 10 |
| TSLA | holdout | 10 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 10 | 10 |
| TSLA | holdout | 10 | all | 36 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 3.3411 | 3.1623 | 0.5440 | 0.5393 | 10 | 10 |
| TSLA | holdout | 30 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 30 | 30 |
| TSLA | holdout | 30 | all | 16 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 3.3411 | 3.1623 | 0.5440 | 0.5393 | 30 | 30 |
| TSLA | holdout | 75 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 75 | 10 |
| TSLA | holdout | 75 | all | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 75 | 10 |
| QQQ | evaluation | 10 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 10 | 10 |
| QQQ | evaluation | 10 | all | 29 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.9876 | 1.0121 | 0.6569 | 0.6765 | 10 | 10 |
| QQQ | evaluation | 30 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 30 | 30 |
| QQQ | evaluation | 30 | all | 9 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.9489 | 1.0500 | 0.6313 | 0.7020 | 30 | 30 |
| QQQ | evaluation | 75 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 75 | 10 |
| QQQ | evaluation | 75 | all | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 75 | 10 |
| QQQ | holdout | 10 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 10 | 10 |
| QQQ | holdout | 10 | all | 36 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 1.0050 | 0.9950 | 0.6684 | 0.6650 | 10 | 10 |
| QQQ | holdout | 30 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 30 | 30 |
| QQQ | holdout | 30 | all | 16 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 1.0050 | 0.9950 | 0.6684 | 0.6650 | 30 | 30 |
| QQQ | holdout | 75 | signal | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 75 | 10 |
| QQQ | holdout | 75 | all | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 75 | 10 |

## Limits

1. Offline read-only study; live Income scan code and Unvalidated labels are untouched.
2. Gate 7 (earnings dates) and live open-interest history are not replayed.
3. Fixed current universe (survivorship bias biases bullish results upward).
4. Single-stock weeklies are modelled before ~2011-2013 listing availability.
5. Entries fill at the next NYSE session close after the signal session.
6. Option premiums are haircutted Black-Scholes estimates from modelled IV, not real quotes.
7. No dividends or early assignment are modelled.
8. Leveraged partner bars exist only from each fund's listing date (never fabricated).
9. Modelled IV smile is flat; a linear OTM put skew is tried only as a sensitivity run.
10. Point-in-time market capitalisation is not replayed (fixed mega-cap list).
