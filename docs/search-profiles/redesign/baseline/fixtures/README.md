# P00.3 · Screening fixtures (#934)

[Phase scope](../../P00.md) · [Plan 00.3](../../plan.md) · [Acceptance ledger and gate U](../../acceptance.md) · [Recovery prerequisite](../recovery/README.md)

The fixture and replay are based on integration revision `87963b04ab2224c7b567ba056dde82c6006c2f54`. [Fixture version 1](cases.json) freezes the request for a manual single-symbol Classic Options scan at 2030-10-15 21:00:00 UTC. The request keeps the SemiAnnual hold preset and its 90–105 calendar-day range, with Position scoring and no per-rule overrides. The replay loads application code and configuration from the current checkout. The baseline uses the backend files at the pinned integration revision. For this fixture the positive volatility input is 30% absolute IV and the next earnings date is 128 calendar days out. The daily candles have synthetic dates and volumes. The final six closes retreat from 114 to 111 on UPS. The bearish fixture reflects prices about 115, swaps each high and low, and retains dates and volume.

| Case | Checked Classic result | Boundary |
|---|---|---|
| Historical UPS record in gate U | 30 + 12.6 + 2 + 18 + 9 = **71.6**, display value **72** | Arithmetic from the ledger. Contract 59, R/R 1.61, CAUTION, 110 call, 185 DTE and premium 8.65 are separate observations. Historical expiry and contract identifier remain unknown. |
| Synthetic UPS bullish | Trend 100, pullback 63, trigger 10, event 90, vol 90. Raw stock score 71.6, rounded stock score 72, scorer PASS. | `score_stock` and the typed saved-report projection and read-back. The independently chosen call has strike 115.5, expiry 2031-04-25, DTE 192 at the frozen clock and mid USD 7.25 per share. |
| Synthetic aligned bearish and contrary bullish | Aligned bearish scores 71.6 and retracement 25.2%. On the same falling series bullish price and slope earn zero, while ADX 77.2 contributes all 30 trend points. Classic marks that trend REJECT and the stock result CAUTION, score 45. | `score_stock` captures the directional breakdown, short-term counter-move and pullback timing cap trace. |
| Synthetic missing evidence | Insufficient history leaves trend unmeasured, earnings days are null and flagged unknown, and volatility records `no_iv_data`. The current Classic score is 27, REJECT. | `score_stock` on 12 daily bars with missing earnings and IV. Classic's placeholder points are part of the numeric baseline. The empty chain is seeded for later dispatch coverage. This check covers the scorer only. Contract selection and the no-contract terminal outcome remain untested here. |
| Synthetic bear put | Buy 1 × 120 put and sell 1 × 110 put, both expiring 2031-04-25. USD 3.25 debit, max loss 3.25, max profit 6.75 and breakeven 116.75, all per underlying share. | `build_bear_put` with long ask 5.75 and short bid 2.50. |

The saved report uses `persisted_result` plus `begin_run`, `finish_run` and `get_run` through a fresh session. The harness supplies a partial candidate payload with the scorer's rounded value and trace and typed contract details. This checks stored numeric precision, the exact contract ID and saved controls. The baseline projection preserves the envelope and result timestamps but flags the nested `evaluated_at` and several explanatory strings as unavailable. Full scan dispatch, candidate assembly, contract validation, browser rendering of this fixture and desktop/mobile parity remain for integrated acceptance. The historical report and frozen original inputs are still required for historical replay. Multi-timeframe priority, structural override, Enhanced eligibility and same-input engine comparison remain open for the later engine milestones.

## Reproduce offline

Use the repository's prepared Python 3.11 environment with backend dependencies installed. From this directory, set the command path to that interpreter.

```sh
git diff --exit-code 87963b04ab2224c7b567ba056dde82c6006c2f54 -- ':(top)backend/app' ':(top)backend/config'
/path/to/venv/bin/python -B test_replay.py -v
env -i /path/to/venv/bin/python -B replay.py
```

The tests launch the replay and its denial probes in separate Python subprocesses with an empty environment. The replay uses an empty temporary working directory so the settings loader has no local `.env`, and sets its only database URL to in-memory SQLite. It creates only the standalone scan report tables and disposes that database after read-back. There is no app startup, scheduler, broker or delivery client. A Python audit hook rejects external socket operations, child processes and SQLite connections to any path outside `:memory:`. The tests probe both Internet socket and disk SQLite denial. A Linux syscall trace showed no Internet sockets and no application network connection. Each Python process attempted two local name-service socket connections that returned ENOENT. The replay used a local socketpair for the async loop. The Python hook protects this harness's Python paths.

Seven fixture checks passed on Linux x86_64 with Python 3.11.18. Two separate replay processes produced identical JSON with SHA-256 `907ec3d4557fcad1d63ef216a55dc0ac8b2f713b7c6f6459a88a11cb5a0e49a6`. Before implementation the UPS test failed because the replay module was absent. Changing only the synthetic contract mid from 7.25 to 7.50 made the saved-report identity and quote test fail on read-back. The original fixture was restored and rechecked.

Substantial UI work needs the owner's approval for each affected preview in the acceptance ledger. Preview approvals, historical validation, the approved real backup and restore, and the independent phase review are outstanding.
