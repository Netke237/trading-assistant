# P03 · #942 Retain early and recovery evidence before trigger filtering

[claude] Slice plan for #875 / #942 (P03.2). Branch `board/trend-validation-p03-2-537edff4`, base `integration/trend-validation-875` at `2c91c8495` (P03.1 merged in PR #1162). Claim `TREND-VALIDATION-P03`. PR into `integration/trend-validation-875`. **Door: two-way.** Size L, complexity 4, P2.

## Scope

Three parts, all inert in production:

1. **Owner answer on #941 Q1** (Kenneth, 2026-12-31: "Agree with all 3 recommendations"): recovery qualifies only with `price_structure` **plus** `volume` or `relative_strength`. `momentum` stays a recorded group but no longer qualifies a recovery as the second group. Q2 and Q3 keep the P03.1 behaviour (no code change).
2. One new pure module `backend/app/scoring/prefilter_evidence.py` that turns a scored card and a setup assessment into trigger-independent evidence: early quality, trigger state, preserved vetoes, Pullback Stage, list outcome and the Enhanced PASS block.
3. A **sandbox hook** in `backend/app/routers/scan.py` (`_process_symbol`) and `backend/app/routers/stock_scan.py` (`_process_stock`) that records this evidence **before** each trigger-dependent rejection, into a caller-supplied list. No production caller passes the list in this slice, and Enhanced stays refused at the request (P02.1, 422), so Classic output, grades, risk checks, routing, reports, API payloads and saved data are unchanged. The evidence is not persisted, not returned by any endpoint and not shown anywhere until P04 (durable evidence) and P06 (lists).

Sources: [rules.md](rules.md) "Proposed transition contract" and "Routing, scores and comparison" (early quality formula, preserved vetoes, Early/Developing eligibility, Recovery Watch, no options PASS without a contract); decisions Q3, Q4, Q20, Q21, Q26, Q28, Q34, Q41, Q43; ADR 0005; P03.1 plan ([P03-941-setup-assessment-plan.md](P03-941-setup-assessment-plan.md)); #941 owner answers.

Out of scope: persistence or schema (P04); ranking, caps, list limits, No Eligible Contract and Step 4 (P06); any UI; enabling Enhanced or `multi_factor`; the seven-component pullback health score (Q16, separate); pullback-timeframe bars other than daily (no 4h / 15min / weekly pullback feed exists in the scan routers yet); any change to `scoring_rules.yaml`, `trend_methods.yaml`, `SCORING_VERSION`, Classic scores, caps or statuses.

## Part 1: recovery qualification (setup_assessment.py)

- `qualified(groups)` becomes: `"price_structure" in groups and ("volume" in groups or "relative_strength" in groups)`.
- `SETTINGS_VERSION = "setup-trial-2"`.
- `SetupAssessment` gains `correction: bool | None = None`, the replay's existing local `correction` (some close after the peak bar below the peak bar's low), set on every available result and `None` when unavailable. No other field changes meaning.
- Everything that reads qualification follows automatically (breach close, `recovery_qualified`, condition `recovery`).
- rules.md gets one dated line under "Proposed transition contract" recording the owner answer (the momentum group alone no longer qualifies with price/structure), with a link to the #941 comment.
- Tests (red first): price structure + momentum only → not qualified (breach stays open, condition not `recovery`); price structure + volume → qualified; price structure + relative strength → qualified; volume + relative strength without price structure → not qualified; all four mirrored for Bearish; `correction` is True after a pullback below the peak bar's low, False on a straight rise, None when unavailable. Existing P03.1 tests that relied on momentum as the second group are updated to add a volume or relative-strength fixture, never deleted.

## Part 2: `prefilter_evidence.py`

### Interface

`build_prefilter_evidence(card, setup, *, bar_count, direction, horizon_preset, instrument, router_vetoes=(), unknown_vetoes=(), classic_reject_cause=None) -> PrefilterEvidence`

- `card`: the `StockScoreCard` from `score_stock` at that checkpoint (read only; its `rules`, `explanation["weights"]`, `explanation["caps"]` and `explanation["raw_status"]`).
- `setup`: a `SetupAssessment` or `None` (not computed, see Part 3).
- `bar_count`: number of settled daily bars the card was scored on.
- `instrument`: `options` or `stocks`.
- `router_vetoes`: names of vetoes the router applies outside the card, already evaluated by the router's own helpers (Part 3), e.g. `earnings`, `regime_headwind`.
- `unknown_vetoes`: names of router vetoes that apply to this request but cannot be judged at this checkpoint (their input is computed later), e.g. `confidence`.
- `classic_reject_cause`: the router's actual rejection cause at this checkpoint, or `None` when Classic continues (Part 3 lists the values).
- Unknown `direction` or `horizon_preset` raises `ValueError`.
- Pure: no I/O, no logging, no globals written; never raises on card content (a malformed card gives unavailable fields with reasons).

`PrefilterEvidence` is a frozen dataclass with `to_dict()` (JSON-safe, tuples to lists, no NaN/inf; non-finite numbers become `None` with a reason). `EVIDENCE_VERSION = "prefilter-trial-1"`.

### Fields and rules (trial values, module constants, uncalibrated)

**Component readings.** For each of `trend`, `pullback`, `trigger`, `event`, `vol`: `raw` (the rule's unrounded `score`), `weight` (from the card's frozen weights) and `available`. A component is **unavailable** when its rule is absent, `measured` is False, `score` is None or non-finite, or `detail.reason` is one of the scorer's placeholder reasons: `insufficient_data`, `insufficient_volume_data`, `no_iv_data`, `no_benchmark_data`, or `detail.scored is False` (the vol rule's unscored `PASS 90` when the horizon has no IV threshold). (Pre-screen options cards are scored with `iv_rank=None`, so `vol` is unavailable there by this rule.)

**Early quality** (rules.md): `Σ(weight × raw) / Σ(weight)` over trend, pullback, event, vol, unrounded, trigger excluded. Any of the four unavailable, any weight negative or non-finite, or `Σ(weight) <= 0` → `early_quality = None` with reason (`missing_input:<name>`, `invalid_weight:<name>`, `zero_denominator`). Missing evidence is never renormalised away. A component with weight exactly 0 (e.g. the stock-mode event weight) still counts as present and contributes 0 to both sums; it is not "missing". Worked example from rules.md: weights 30/20/15/10, raws 90/80/70/60 → 5950/75 = 79.333…; a test pins it exactly.

**Trigger state** (Q41: missing is distinct from an observed zero):
- `missing`: trigger rule absent, `measured` False, or `bar_count < TRIGGER_MIN_BARS = 35` (MACD 26 + signal 9: below that the trigger rule reads every signal as false without saying so).
- `zero`: present, and `detail.momentum_count == 0` and `detail.candle == "none"`.
- `partial`: present, some signal fired, rule status not PASS.
- `complete`: rule status PASS.

**Preserved vetoes** (rules.md: early research cannot bypass fundamental or safety vetoes): every entry of `explanation["caps"]` whose `status` is `REJECT`, by `name` (today: `fundamentals`, `regime`, `confidence`, `trend_method_gate`). Plus `router_vetoes`. A REJECT that comes only from the composite total (`raw_status == "REJECT"` with no REJECT cap) is **trigger-dependent** and is not a veto. The `event` component status is **never** read as a veto: it also rejects on dividends, and Classic stocks never veto on earnings; the earnings veto comes only through `router_vetoes` (Part 3). Vetoes are listed in `vetoes` (sorted, de-duplicated); `unknown_vetoes` are listed separately and never count as passed. `classic_reject_cause` is copied from the router argument, never derived from the card.

**Primary support** from the trend rule's `detail.alignment` when `detail.method == "multi_factor"` (P02.3 labels, already relative to the requested direction):
- `Fully aligned`, `Partially aligned` → `primary_thesis_intact = True`;
- `Conflicting`, `Countertrend`, `Opposite` → `False`;
- anything else (Emerging, Indeterminate, Unavailable, other method, missing) → `None` (unknown, never neutral or good).

**Pullback Stage** (rules.md transition contract, Q3):
- `setup` is None or `structural_state == "unavailable"` → `stage = None`, reason from the setup or `setup_not_computed`;
- `setup.setup_ended` → `Invalidated`;
- trigger `complete` and (`setup.correction is False`, or `setup.correction is True` and `setup.recovery_qualified`) → `Confirmed`;
- `setup.correction is True` and `setup.recovery_qualified` → `Developing` (a qualifying bar without a preceding correction is not a recovery, matching the setup's own `condition`);
- otherwise → `Early`.
A stage is never inferred from a Classic trigger total alone (rules.md): `Confirmed` needs the setup as well.

**Early eligibility checks** (rules.md "Early or Developing needs …"), each recorded pass/fail/unknown in `checks` with the operand:
- `structure`: setup available and state `Intact` or `Under Pressure`;
- `primary_support`: `primary_thesis_intact is True`;
- `trend_strength`: trend available and `raw >= EARLY_MIN_TREND = 50`;
- `pullback_health`: pullback available and pullback rule status not `REJECT`;
- `quality`: `early_quality` not None and `>= EARLY_MIN_QUALITY = 60`;
- `risk`: `setup.risk` in `Low`, `Moderate`;
- `no_veto`: `vetoes` empty (fail) and `unknown_vetoes` empty (else unknown).
Unknown counts as failed for eligibility (missing proof cannot qualify).

The six checks above apply to Early and Developing only. **Confirmed checks** (rules.md names only these for confirmed results): `no_veto` as above, and `primary_thesis_intact is True` (rules.md alignment table: Conflicting, Countertrend, Opposite fail; Emerging or unknown is unmet); grade and ranking stay Classic/P06 business and are not judged here.

**List outcome** (`list_outcome`, one value; P06 applies caps and limits later):
- any veto, or any unknown veto → `diagnostic` (reasons keep them; the evidence is still recorded, so the failure stays inspectable);
- stage `Invalidated`, or `setup.risk == "Severe"` → `diagnostic`;
- stage `Confirmed` and both confirmed checks pass → `confirmed`;
- stage `Early` or `Developing` and every early check passes → `early`;
- stage `Early` or `Developing`, `setup.risk == "Elevated"`, state not `Broken`, `primary_thesis_intact is True` → `recovery_watch` (Q34: unconfirmed setups only);
- otherwise → `diagnostic`, with the failed or unknown checks as reasons.

**Enhanced PASS block** (Q4, Q43, rules.md): `pass_blocked = True` unless stage is `Confirmed` and `list_outcome == "confirmed"` and the alignment check passes. `pass_block_reasons` lists every cause (`unconfirmed`, `conflicting_primary`, on a Confirmed card `primary_not_supporting` / `primary_unknown`, vetoes, unknown vetoes). Early-only checks such as `quality` never block a Confirmed setup. Options evidence also always carries `contract_stage = "not_evaluated"` and, for options, `pass_blocked` gets reason `no_eligible_contract_evaluated` until a contract is validated (no options PASS without an eligible contract; contract evaluation is P06). This slice never sets any grade: it only records whether an Enhanced PASS would be blocked.

**Classic outcome.** `classic_status` (`card.status`) and `classic_score` (`card.score`) are copied for reference only; nothing in the evidence changes them.

## Part 3: router sandbox hook

Common helper in `prefilter_evidence.py`: `retain_prefilter_evidence(sink, *, checkpoint, symbol, instrument, card, bars, benchmark_bars, direction, horizon_preset, router_vetoes, unknown_vetoes, classic_reject_cause)`:

- `sink is None` → return immediately (the production path).
- Setup input: when `trend_methods.yaml` gives `pullback_timeframe == "daily"` for the preset (Position, Quarterly, SemiAnnual), call `assess_setup(bars, direction=…, horizon_preset=…, swing_left=…, swing_right=… from that preset's row, primary_thesis_intact=<from the card as above>, alignment=<label or None>, benchmark_bars=…)`. Other presets → `setup = None`, reason `pullback_timeframe_not_supplied:<tf>` (no manufactured evidence from the wrong timeframe).
- Appends `{"symbol", "instrument": "options"|"stocks", "checkpoint", "classic_rejected": classic_reject_cause is not None, "evidence": evidence.to_dict()}`.
- Any exception inside the helper is caught: it appends `{"symbol", "instrument", "checkpoint", "error": "evidence_failed"}` and returns; it never raises into the router and never changes the router's control flow or return value.

Call sites (the hook runs before the rejection decision, at every checkpoint, whether or not Classic then rejects):

- `scan.py::_process_symbol` gains keyword `prefilter_sink: list | None = None`. Checkpoint `pre_screen` right after `card_pre` is scored (before `if card_pre.status == "REJECT"`), checkpoint `score_gate` right after the final `card` is scored (before `if card.status == "REJECT"`). Bars: the `candles` the card used; benchmark: `_bench`.
- `stock_scan.py::_process_stock` gains keyword `prefilter_sink: list | None = None`. Checkpoint `status_gate` right after `card` is scored (before the trend-unmeasured check, the `REJECT` check and `_min_score_drop`). Bars: `bars[-120:]` as scored (or the multi-factor window when `_is_mf`); benchmark: the same aligned benchmark.
- **Router vetoes**, evaluated with the routers' existing helpers and inputs, inside the hook's try block (only when a sink is passed):
  - options: `earnings` when `_earnings_veto(card, veto_days)` is True, with `veto_days` resolved exactly as `_process_symbol` does later (`veto_days` argument, else `_resolve_earnings_veto_days(horizon, overrides, hold_max_days, <card event reject_days>)`). Dividends never veto. Regime and fundamentals are card caps at both checkpoints. Confidence is a card cap only at `score_gate` (`card_pre` is scored without confidence): at `pre_screen`, `confidence` goes to `unknown_vetoes` whenever `gate` is not None (the confidence gate applies); at `score_gate` it is read from the card cap.
  - stocks: `regime_headwind` when `req.regime_filter and _regime_headwind(regime_signal, _regime_gate)`; `confidence` goes to `unknown_vetoes` when `req.confidence_reject_below is not None` (confidence is computed after this checkpoint). Earnings never veto a stock (Classic caps at CAUTION).
- **`classic_reject_cause`**, from the existing conditions in the router's own order (no new rejection logic): options, in `_process_symbol`'s own order: (1) `card.status == "REJECT"` and `_is_trend_method_unmeasured(card)` → `trend_unmeasured`; (2) other `REJECT` → `veto` when the card has a REJECT cap, `veto_unknown` when its caps cannot be read, else `composite_total`; (3) at `pre_screen` only: `trend_unmeasured` when `_direction_conviction_drop(symbol, card_pre, direction_min_trend, direction, horizon)` returns a `direction_conviction_unmeasured:` reason or `_is_trend_method_unmeasured(card_pre)` holds; (4) else `None` (at `score_gate` only steps 1-2 apply); stocks `trend_unmeasured`, then `composite_total` / `veto` / `veto_unknown` for `card.status == "REJECT"` as above, then `min_score` when `_min_score_drop(...)` is not None, else `None`. Later rejections (direction conviction, regime headwind, no setup, confidence, contracts) are outside this slice's checkpoints; their vetoes are recorded as above, their cause is not.
- No caller (`_execute_scan_core`, `_execute_stock_scan_core`, scheduler, auto-trader, phone paths) passes `prefilter_sink`. A grep test pins that no production module passes it.

## Tickets (build order)

Cut as vertical slices (ticket review, 2026-12-31; same total scope as Parts 1-3):

1. **T1 recovery qualification** (Part 1). Size S, complexity 2.
2. **T2 evidence module and stocks hook** (Part 2, `retain_prefilter_evidence`, and the stocks half of Part 3, with tests T2 1-11 and the stocks T3 tests, creating `test_prefilter_router_hook.py`). Blocked by T1 (stage rules read `correction` and `recovery_qualified`). Size L, complexity 3.
3. **T3 options hook** (the options half of Part 3; extends `test_prefilter_router_hook.py` with the options record, earnings, confidence and reject-cause tests, options failure containment, an options non-daily preset case, and the no-production-caller test extended to `_process_symbol`). Blocked by T2. Size M, complexity 3.

## Tests (test-first; new files `backend/tests/test_prefilter_evidence.py`, `backend/tests/test_prefilter_router_hook.py`; T1 in `test_setup_assessment.py`)

T2, on hand-built cards (`StockScoreCard` with chosen rules, weights, caps) and real `assess_setup` results from synthetic bars:
1. `test_early_quality_matches_the_rules_example` (5950/75, unrounded).
2. `test_early_quality_excludes_trigger` (trigger raw changes, quality does not).
3. `test_missing_input_gives_unavailable_quality[trend|pullback|event|vol]` and placeholder reasons, never renormalised.
4. `test_zero_weight_component_is_present_not_missing`; `test_zero_denominator_is_unavailable`; `test_negative_or_nan_weight_is_unavailable`.
5. `test_zero_trigger_differs_from_missing_trigger` (zero: momentum_count 0, candle none, 60 bars; missing: 30 bars, and rule absent).
6. `test_composite_reject_is_not_a_veto`, `test_dividend_event_reject_is_not_a_veto`, `test_router_vetoes_and_unknown_vetoes_block_early`, and `test_reject_caps_are_preserved_vetoes[fundamentals|regime|confidence|trend_method_gate]`: a zero-trigger card whose Classic REJECT comes only from the total keeps `early` when every check passes; the same card with a REJECT fundamentals cap is `diagnostic` with the veto listed.
7. `test_stage_rules` (Invalidated, Confirmed needs setup, Developing needs a correction, a qualifying up-bar with no correction stays Early, unavailable); `test_unscored_vol_is_missing` (`detail.scored is False`).
8. `test_list_outcomes` (confirmed, early, recovery_watch, diagnostic for Severe, Invalidated, veto, unknown primary); `test_confirmed_is_not_judged_by_early_checks` (quality None or 58, Elevated risk: still `confirmed`, never `recovery_watch`).
9. `test_enhanced_pass_is_blocked` (unconfirmed, conflicting, options without contract, veto) and `test_confirmed_stock_is_not_blocked`.
10. `test_mirrored_bearish_gives_the_same_outcomes`.
11. `test_to_dict_is_json_safe` (`json.dumps(..., allow_nan=False)`).

T3:
1. `test_options_hook_records_pre_screen_reject` and `..._score_gate_reject` (patched `score_stock` / chain fetch as the existing `_process_symbol` tests do), evidence present with `classic_rejected=True`.
2. `test_stocks_hook_records_status_and_min_score_rejects` (cause `composite_total`, `veto`, `min_score`, `trend_unmeasured`); `test_options_earnings_inside_hold_is_a_router_veto` (Position, earnings 35 days, `veto_days` 45 → `earnings` veto, not `early`); `test_stocks_regime_headwind_and_confidence_vetoes`; `test_options_pre_screen_confidence_is_an_unknown_veto` (gate on, composite REJECT at `pre_screen` → `diagnostic`, `confidence` in `unknown_vetoes`); `test_options_pre_screen_unmeasured_trend_cause` (relative-strength trend with no benchmark, card not REJECT → cause `trend_unmeasured`; multi-factor incomplete REJECT → `trend_unmeasured`, not `composite_total`).
3. `test_hook_does_not_change_classic_results` (options and stocks: same inputs with and without a sink give equal return values, and the same `log_event` / `observe_terminal` calls).
4. `test_hook_failure_is_contained` (helper forced to raise: router result unchanged, sink gets `error`).
5. `test_non_daily_pullback_preset_records_no_setup[Swing|Intraday|Annual]`.
6. `test_no_production_caller_passes_the_sink` (AST/grep over `backend/app`: `prefilter_sink=` appears only in the two signatures and the helper).

Sabotage checks for the code audit: renormalise over available components; count trigger in early quality; treat composite REJECT as a veto; let momentum qualify; default sink to a list in production; let the hook exception escape. Each must turn a named test red.

## Acceptance mapping (#942)

- Retain pre-filter evidence before trigger-dependent rejection in both routers → Part 3 checkpoints, T3 tests 1-2.
- Zero-trigger vs missing trigger → T2 test 5.
- Eligibility with preserved vetoes → T2 test 6.
- Blocked PASS → T2 test 9.
- Recovery and early lists → T2 test 8.
- No change to Classic grade, risk checks or routing → T3 tests 3, 6; no edit to scorer, configs or callers.
- Sandboxed pending P04 → no persistence, no endpoint, no production caller.
- Evidence (revision, fixture, results) → attached in the PR and on #942.

## Door

Two-way: no money, broker orders, data deletion, schema, messages or safety rules. It becomes one-way if the build persists evidence, adds a migration, exposes it on an endpoint, or lets any production caller pass the sink.
