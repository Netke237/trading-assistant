# Glossary

Terms as they are used in this repo's code, plans, tickets and PROJECT_STATE.json.

## Screening

**Pullback Stage** — How far a setup has progressed toward an entry signal. Early and Developing precede confirmation, Confirmed means the trigger has fired, and Invalidated means the setup has broken down.

**Decision status** — The overall qualification grade of PASS, CAUTION or REJECT. A confirmed setup can still receive CAUTION or REJECT when other checks fail.

**Anticipatory entry** — A discretionary entry before the setup's trigger is confirmed, subject to the applicable risk and order rules.

**Primary trend** — The prevailing direction of the underlying over the broader timeframe selected for the intended hold.

**Secondary trend** — The direction on the pullback timeframe. It can oppose the primary trend while the broader structure remains intact.

**Trend strength** — The intensity of a trend, independent of whether prices are rising or falling.

**Trend alignment** — The degree of agreement among the directions measured across the selected timeframes.

**Multi-Factor Trend** — A proposed assessment of how well the underlying supports the requested direction across multiple timeframes. Its score measures qualification on a 0–100 scale and carries no probability interpretation.

**Pullback health** - The quality of a correction, independent of how far recovery has progressed.

**Trading setup** - One underlying market movement for a particular direction and holding horizon. Several profiles can assess the same setup.

**Entry signal** - One confirmed entry opportunity within a setup. A later qualifying entry has its own identity and validity history.

**Scan assessment** - A profile and engine's recorded evaluation of a symbol at a specific time, including unavailable evidence.

**Entry Validity** - Whether a particular confirmed entry remains timely under the applicable conditions.

**Setup Lifecycle** - The monitoring state of a setup, independent of its grade and Pullback Stage.

## Stocks parameter tuning

**Horizon** — A holding-period preset chosen on Step 3: Swing 5–15d, Position 15–45d, Quarterly 45–60d, Semi-annual 90–105d, Annual 165–200d (Intraday 0–2d is Options-only for tuning). Defined in `frontend/lib/horizonPresets.ts`. Not the same as the *scoring horizon* (Intraday / Swing / Position), which is what the scorer understands.

**Cell** — One strategy × direction × horizon combination, e.g. `pullback_ema / Bullish / Swing`. The unit that gets tuned, validated and labelled.

**Horizon profile** — The tuned parameter set of every cell for one horizon. Stocks mode loads it when the horizon is picked; the user can still override values in the Step-4 panel. Avoid: "default profile", "preset" (a preset is the hold window, the profile is the parameters).

**Time exit** — Closing a stock trade when it has been held for the horizon's `holdMax` without hitting its stop or target. Applied in backtests and tuning; live it raises a `TIME_STOP` alert (no auto-close).

**Fire-rate floor** — The minimum expected number of candidates a cell must produce per scan of the tuning universe (S&P 500 + NDX 100 minus the exclusion list). A hard constraint on tuning: the tuner maximises net expectancy only among parameter sets that meet it. Never met by loosening thresholds alone.

**Held-out year** — The most recent 12 months of bars, never seen by the tuner, used once to confirm a proposal.

**Adoption bar** — What a tuned cell must clear to be adopted: walk-forward out-of-sample net expectancy with 95% CI lower bound > 0, held-out year net positive, ≥ 100 pooled OOS trades and ≥ 20 contributing symbols. Adoption is always Kenneth's click.

**Unvalidated** — Label for a cell that has not cleared the adoption bar. Visible for research and analysis; cannot reach PASS, cannot be auto-armed, cannot be sent to a broker. Applies to every bearish cell now; to bullish cells only once tuned verdicts exist (never on default-value results). A symbol with missing backtest confidence also reads Unvalidated, never PASS.

**Pooled gate** — The backtest verdict for a cell, computed from all its symbols' out-of-sample trades together. Replaces the per-symbol backtest gate; the per-symbol check survives only as an enough-data check.

**Default-value results** — Evidence measured with the untuned parameters in `strategy_params.yaml` (e.g. the 2026-10-05 Phase C reports). Kept as a baseline to compare tuned values against; never used to label, gate or hide a cell.

**Exclusion list** — One shared list of symbols (bad or unadjusted bars, delisted, ticker reused) that scans, evidence scripts and tuning all skip.

## Option contract identity

**Contract identity** — The symbol, strike, expiry and call/put that together name one option contract. Avoid: "contract label", "ticker".

**Conflicting contract** — A contract whose saved details disagree with each other or with the scan that produced them. It stays visible with its reason but cannot be quoted, tracked or ordered; it is never repaired or guessed. Avoid: "invalid contract", "broken contract".

**Unverified contract** — A contract with nothing left to check its **contract identity** against: saved before the check existed, or its saved report was later replaced. It stays visible but cannot be quoted, tracked or ordered until a fresh scan. Avoid: "stale contract", "legacy contract".

## Income (option selling)

**Income mode** — The fourth screener mode: it looks for cash-secured puts to sell. Scan and display only; no order is placed. Its four variants are Monthly churn, Low-risk weekly, Set-and-forget and Aggressive assignment.

**Income variant** — One of the four put-selling presets inside **Income mode** (Monthly churn, Low-risk weekly, Set-and-forget or Aggressive assignment). Each variant is tested and labelled on its own, like a **Cell** in Stocks. Avoid: "Income sub-mode".

**Cash-secured put** — A put you sell while holding the cash to buy the shares at the strike if you are assigned.

**The wheel** — Sell cash-secured puts until assigned, then sell calls on the shares until they are called away. Bamendjou's Income mode covers the put side only.

**Credit** — The premium received for selling the put: the bid by default, or the configured share of the way from bid to ask.

**Yield on collateral** — Credit divided by strike for the put's whole life. **Per week** is that yield x 7 / days to expiry; Low-risk weekly judges and ranks by it.

**Return on collateral** — Net profit or loss of a closed or expired **cash-secured put** divided by its **collateral** (`strike x 100 x contracts`), after bid-ask spread and contract fees.

**Chance of profit** — 1 minus the size of the put's delta. An approximation, not a measured probability.

**Price if assigned** — Strike minus credit: what the shares would cost you, and the breakeven at expiry.

**Breakeven distance** — How far the price if assigned sits below the current stock price, in percent.

**Collateral** — The cash held against the put: strike x 100 x contracts.

**Buy-back price** — The price to buy the put back at to keep the configured share of the credit (`profit_take_pct`).

**Leveraged partner (swap)** — The leveraged fund that replaces a stock whose implied volatility is under the minimum (NVDA to NVDL). The card shows the partner's numbers and `mapped from` the original.

**Paused list / Waiting list** — Stocks not offered today: paused when the weekly trend is red; waiting when the daily trend is red, there is no red day or pullback yet, or weekly RSI is too high.

**Earnings inside the put's life** — A company report from today to the put's expiry day. It is flagged or dropped per `earnings.action`; a leveraged single-stock fund uses its company's date and an ETF has none.

**Unvalidated (Income)** — Label on an **Income variant** whose rules have not yet cleared Bamendjou's historical test (or had too few trades to judge). Visible for research only and blocked from paper or live orders.

**Backtested (estimated premiums)** — Label on an **Income variant** that cleared Bamendjou's offline historical test on local daily price bars using estimated option premiums rather than stored option chains. Eligible for Stage 3 paper-order trials while still stating that historical option chains were not tested. Avoid: "Validated", "Fully validated".

**Income adoption bar** — What an **Income variant** must clear on the 17-year real-bar study to move from **Unvalidated (Income)** to **Backtested (estimated premiums)**: at least 60 de-overlapped trades across at least 3 symbols in 2009–2024 and at least 15 in the sealed 2025–2026 held-out period, positive net **return on collateral** (95% month-clustered CI lower bound > 0 in 2009–2024 and mean > 0 in 2025–2026), better annualized or tail-adjusted return than daily mechanical put-selling without Gates 1/3/4/5, and active-collateral drawdown better than -25% in both 2020-Q1 and 2022. Graduation is always Kenneth's decision after the mini-PC run.

## Phone paper orders

**Order check** — The read-only run of the paper-order gates that says whether a phone trade card can be ordered now and why not: ready, needs your OK (REJECT), only another contract on the card passes, or blocked. It drafts, saves and sends nothing; the review runs every gate again. Avoid: "pre-check" (it is the same gates, not a lighter copy).
