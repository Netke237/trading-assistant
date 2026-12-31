# P03 · #941 Recognize reversals and structural failures in both directions

[claude] Slice plan for #875 / #941 (P03.1). Branch `board/trend-validation-p03-f56ae0c3`, base `integration/trend-validation-875` at `73fb2b9bb`. Claim `TREND-VALIDATION-P03`. **Door: two-way.** Size L, complexity 4, P2.

## Scope

One new pure module `backend/app/scoring/setup_assessment.py` with tests. No I/O, no router, scorer, schema, store, config, frontend or order change. **Nothing imports it in this slice** (P03.2 / #942 wires it), so Classic results cannot change and `multi_factor` stays disabled.

Sources: [rules.md](rules.md) "Proposed transition contract", ADR 0005 Q15, Q17, Q18, Q19, Q21, decisions Q6, Q15, Q17-Q19, Q21, Q42, Q44, Q45.

Out of scope: the seven-component pullback health score (Q16), the Early / Developing / Confirmed stage and list eligibility (#942), "decisive breakdown" confirmation (rules.md requires independent validation, none exists), persistence, UI.

## Interface

`assess_setup(bars, *, direction, horizon_preset, swing_left, swing_right, primary_thesis_intact, alignment=None, benchmark_bars=None, forming_bar=None) -> SetupAssessment`

- `bars`: settled pullback-timeframe bars, oldest first, `time/open/high/low/close/volume`. The caller cuts them to the assessment time (P02.2 adapter). Only these bars confirm anything.
- `swing_left`, `swing_right`: the caller passes the horizon's values from `trend_methods.yaml`.
- `primary_thesis_intact`: `True`, `False` or `None` (unknown).
- `alignment`: the P02.3 alignment label or `None`.
- Unknown direction or preset, or a swing width below 1, raises `ValueError`.

`apply_structural_override(status, assessment) -> str`: returns `REJECT` when `setup_ended`, else `status` unchanged. A score total never enters it.

## Trial settings (module constants, `SETTINGS_VERSION = "setup-trial-1"`, uncalibrated)

| Horizon | Break tolerance (ATR, rules.md) | Depth warn above (ATR, ADR Q17) | Depth normal up to |
|---|---|---|---|
| Intraday | 0.25 | 2 | 1.5 |
| Swing | 0.50 | 2.5 | 2 |
| Position | 0.50 | 3 | 2.5 |
| Quarterly | 0.75 | 3.5 | 3 |
| SemiAnnual | 0.75 | 4 | 3.5 |
| Annual | 1.00 | 5 | 4 |

ATR period 14 (simple mean of true range, as `stock_scorer._atr`), RSI 14, MACD 12/26/9, volume average 20 bars, relative-strength window 5 bars.

## Rules

**Mirroring.** Bearish runs the bullish code on reflected prices (`high' = -low`, `low' = -high`, open and close negated; volume unchanged); reported price levels are negated back and benchmark return differences are negated. Below, everything is written bullish. Percentages of reflected prices are never taken (returns use real prices).

**Invalid input.** Any non-finite or non-positive price, high below open/close/low, low above open/close, or negative / non-finite volume → unavailable, reason `invalid_bar_data`.

**Swings** reuse `trend_methods._detect_confirmed_swings` (strict extremes, confirmed `swing_right` bars later). A swing is never used before its confirmation bar; nothing is backdated.

**Anchor.** The latest confirmed swing high `H` that is above the previous confirmed swing high, where the last confirmed swing low `L` before `H` is above the confirmed swing low before it. Support `S = L.price`. No such pair → unavailable, reason `no_confirmed_thesis`.

**Anchor succession.** The first qualifying pair is the current anchor once its high is confirmed. At every later bar `t`, the current anchor A (support `S_A`) is judged on the bars up to `t`, and a later pair C whose high is confirmed by `t` replaces it when (latest eligible pair wins; a pair not eligible yet is looked at again on every later bar):
- A was never breached: always.
- A has an open breach: only when C's support is above `S_A`, C's high bar is before the bar that opened the breach, and C's boundary at its high is not below A's current boundary. C then judges those same bars against its own stricter level, so no failure is erased.
- A had a breach that the replay closed: only when C's high is above `S_A`.
- A is Broken: only when C's high bar is after the bar that broke it and C's high is above `S_A`. A bounce below the failed level never revives a setup (rules.md: a new pullback after recovery creates a new setup).

**Replay** from the bar after `H`, in time order:
- Running correction peak: each bar is judged against the highest high from `H` to the bar **before** it, so a bar can never widen its own tolerance; the bar then joins the peak for the next one (and for the reported values). It stops moving while a breach is open. `atr_pre` = ATR of the 14 true ranges ending at the peak bar (needs 15 bars). Too few bars → unavailable `insufficient_bars`; `atr_pre <= 0` → unavailable `zero_atr`. Unavailable never means broken.
- `boundary = S - tolerance × atr_pre`, frozen when a breach opens.
- Breach: close strictly below `boundary` (equality is not a breach).
- With a breach open: the very next close also below `boundary` (two consecutive closes) → **Broken**; a close inside the band keeps the breach open and restarts that count; a bar with `high >= S` and `close <= S` → **Broken** (failed reclaim); a close strictly above `S` with qualified recovery evidence as of that bar closes the breach. The replay uses price and recovery evidence only; `primary_thesis_intact` never changes a breach, the peak, the boundary or the close count, and never creates Broken.
- **Thesis hold** (reported state only): when a breach of this anchor was closed by the replay, the replay is not Broken and `primary_thesis_intact` is not `True`, the reported state is `Breached` (reclaim unproven).
- Broken is final for the anchor. The setup stays ended until a new anchor forms.

**Structural state**: `Broken`; else `Breached` while a breach is open; else `Under Pressure` when the last bar's `low <= S`; else `Intact`. `unavailable` when no judgement is possible.

**Correction** exists when some close after the peak bar is below the peak bar's low. `depth_atr = (peak high - lowest low after the peak) / atr_pre`, `None` when the peak is the last bar.

**Recovery evidence** (groups, each counted once, as of a bar):
- `price_structure`: close above the previous bar's high, or a close back above `S` from an open breach, or a confirmed swing low whose own bar is after the peak bar, at or above `boundary`, with no later low below it up to the bar being judged.
- `momentum`: RSI rose, or MACD histogram rose (both are one group).
- `volume`: close above previous close on volume above the prior 20-bar average.
- `relative_strength`: symbol return minus benchmark return over 5 bars above 0 in the requested direction, matched on the same `time` values; missing → unavailable, not adverse.
Qualified = at least two groups including `price_structure`.

**Reversal evidence** (seven groups, each counted once): `structure` (state not Intact), `depth` (`depth_atr` strictly above the warn value), `volume` (mean volume of down closes after the peak above the 20-bar average ending at the peak), `momentum` (RSI below 40, or MACD histogram below 0 and falling), `relative_strength` (return difference since the peak below 0), `alignment` (`Conflicting`, `Countertrend`, `Opposite`), `recovery_behavior` (a confirmed swing high after the peak and below it, followed by a last close below the lowest low between the peak and that swing high). A group with no data is listed in `unavailable_groups` and is not counted.

**Risk band**: `Severe` when Broken; else `Elevated` when Breached or three or more groups; else `Moderate` for one or two; else `Low`. Structure unavailable → risk `None` (never `Low`). No number or probability.

**Condition** (Q15): Broken → `confirmed_reversal`; else Elevated → `potential_reversal`; else correction and qualified recovery → `recovery`; else correction → `healthy_pullback`; else `trend_continuation`. Unavailable → `None`. A healthy pullback needs no primary thesis; `primary_thesis_intact = False` turns `recovery` and `healthy_pullback` into `potential_reversal`.

`setup_ended` is true exactly when Broken.

**Forming bar** (Q42): never changes state, risk or condition. When its close is strictly below `boundary`, `forming_warning` is true.

**Result** also carries the frozen operands: support, boundary, peak price, `atr_pre`, `depth_atr`, anchor indexes, recovery groups, reversal groups, unavailable groups, reason, `SETTINGS_VERSION`.

## Tickets

1. Structure: validation, mirroring, anchor, ATR, replay, states, all four recovery groups (the replay needs them to close a breach), forming warning, override helper.
2. Reading: the seven reversal groups, risk band and condition.

## Tests (`backend/tests/test_setup_assessment.py`, synthetic bars, red first)

Mirrored swing confirmation (a swing is absent one bar before confirmation and present at it, both directions); zero ATR; insufficient bars; pre-correction reference (a volatile correction does not widen `atr_pre`); boundary equality; wick-only test is Under Pressure; two closes → Broken; breach, close in band, breach stays Breached and only a second consecutive close below is Broken; thesis False or None reports Breached after a price reclaim, also after further bars, and a later retest of S inside the band never becomes Broken (with True it is Under Pressure); an undercut swing low is not recovery evidence; failed reclaim; support reclaim with and without thesis and evidence; RSI plus MACD alone fails; correlated momentum warnings count once; depth warning alone never invalidates; risk bands including unavailable never Low; Severe overrides a PASS; bounce after a break does not re-anchor; forming bar warns only; every bearish case is the reflection of the bullish one with equal result fields.

Sabotage check: flip the strict boundary comparison, drop the momentum dedup, drop the override; each must turn tests red.

## Acceptance

Module and tests as above; full backend suite run by hand (no CI on the integration branch), with only failures already present on the base; no file outside this plan, the phase record and `PROJECT_STATE.json` changes.
