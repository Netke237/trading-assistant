# Interview decision register

Closed after Q83. The 83 primary questions and four Q48 subquestions form 87 decisions. Later clarifications control. Each row specifies an observable acceptance case and its principal phase. P00–P14 refer to the [plan](plan.md). Evidence is pending implementation. Use the [rules](rules.md) and [initial trend ADR](../../adr/0005-horizon-trend-and-setup-maturity.md) for the numerical hypotheses.

| ID | Frozen requirement | Acceptance example | Phase |
|---|---|---|---|
| Q1 | Shared underlying assessment across Stocks and Options | Equal inputs produce equal underlying evidence while instrument grades remain separate | P02 |
| Q2 | Six independent holding presets plus range-derived Custom | SemiAnnual retains its distinct identity through resolution even where Classic scores Position | P02 |
| Q3 | Separate PASS, CAUTION, REJECT from Pullback Stage (formerly setup maturity) | Early, Developing, Confirmed and Invalidated remain visible, WATCH stays an action | P03 |
| Q4 | Preserve anticipatory inspection and existing order restrictions | Unconfirmed Enhanced candidate can be inspected but cannot earn PASS | P03 |
| Q5 | Retain five categories, raw scores, weights, contributions and reasons | Reconstruct the displayed total from unrounded contributions | P02 |
| Q6 | Symmetric directional rules | Mirror support, directional strength, break and reclaim cases for bearish searches | P03 |
| Q7 | Historical comparison before changing defaults | Classic remains default without validated evidence and approval | P14 |
| Q8 | Separate trend, pullback and trigger timeframes | Exercise all six ADR rows, including shared bars | P02 |
| Q9 | Multi-Factor Trend as fourth method | Select Additive, Crossover, Relative Strength and new method independently | P02 |
| Q10 | Confirmed swings and evolving structure | Later confirmation never backdates a swing into an earlier assessment | P02 |
| Q11 | Directional ADX evidence | High ADX with opposing DI ordering receives no directional credit | P02 |
| Q12 | Benchmark against market, sector and own history | Distinguish relative weakness from unavailable references | P02 |
| Q13 | Advanced Step 3 controls and reset | Override periods, types, lookbacks, benchmarks, sensitivity, thresholds and weights, then restore approved defaults | P02 |
| Q14 | Explain direction separately from strength and alignment | Opposing secondary momentum remains visible alongside primary direction | P02 |
| Q15 | Continuation, healthy pullback, recovery, potential or confirmed reversal | Display condition separately from decision | P03 |
| Q16 | Pullback health within Pullback | Reconcile seven weighted components with category contribution | P03 |
| Q17 | Depth in pre-correction ATR units | A warning crossing alone never invalidates | P03 |
| Q18 | Invalidate confirmed break or failed recovery | A first touch leaves the setup intact or under pressure, independent stops still operate | P03 |
| Q19 | Qualitative reversal risk with evidence | Show Low, Moderate, Elevated or Severe without extra numerical risk score | P03 |
| Q20 | Discover early setups even at zero trigger | Eligible contracts, alert and discretionary review remain available subject to existing safeguards | P06 |
| Q21 | Recovery needs two independent evidence groups, one price or structure | RSI plus MACD alone fails | P03 |
| Q22 | Preserve comparable assessment history | Changed profile parameters suppress misleading market deltas | P04 |
| Q23 | Inventory and independently verify all existing capabilities | Unapproved omission blocks acceptance even after clean numeric audit | P00 |
| Q24 | Three synchronized views | Switching Overview, Technical Qualification and Trade Economics preserves selection, chart, filters and navigation | P06 |
| Q25 | Preserve Options R/R and checklist thresholds | Compare same-fixture R/R and Step 7 decisions with Classic | P06 |
| Q26 | Separate confirmed and early allocations in both modes | Full PASS list cannot displace Early | P06 |
| Q27 | Profile-level independent limits, defaults 10 and 10 | Preserve existing confirmed limits, support disabling and show overflow without padding | P06 |
| Q28 | Horizon qualification plus trigger-independent quality | Zero trigger can qualify, failed mandatory criteria cannot be averaged away | P03 |
| Q29 | Options-only No Eligible Contract list | Technical candidate opens share research, missing chain is distinct and never qualifies as Options PASS | P06 |
| Q30 | Early ranking by Quality First, Entry Readiness First or Balanced | Default Quality First, retain profile choice | P06 |
| Q31 | Same choices for no-contract list, default 10 | Ignore contract score, filter by stage, risk and failure, expose Analysis | P06 |
| Q32 | Confirmed Classic, Technical Quality, Contract Quality, Reward/Risk or Balanced ranking | Default Classic, exclude inapplicable contract factors from Stocks, rank before limit, grade unchanged | P06 |
| Q33 | Independent optional confirmed CAUTION section, default 5 | Filter by cause and collapse without reducing PASS capacity | P06 |
| Q34 | Optional Recovery Watch within early results, default 5 | Elevated, valid, unconfirmed setup stays outside ordinary Early and PASS | P06 |
| Q35 | Complete searchable saved log plus shortlisted Step 4 | Inspect over-cap or rejected evidence and chart without rerun, deep-link ranked rows | P05 |
| Q36 | Previous comparable scan automatically plus selectable history | Trace changes in stage, risk and qualification including departures, no automatic scoring effect | P05 |
| Q37 | Permanent assessments and searchable library, configurable bulky data retention | Find excluded and unshortlisted symbols across dates, sources, profiles, horizons, engines, directions, modes, grades, stages and risks | P04 |
| Q38 | At Scan, Since Scan and Current charts | Historical default hides future bars, marker and timeframe annotations respect evidence time | P05 |
| Q39 | Transfer scan to Original, Current and isolated What-If Analysis | Change assumptions without altering saved settings, manually investigate shares or options | P07 |
| Q40 | Preserve instrument separation | Opening Analysis does not launch dual scoring or an extra chain search | P07 |
| Q41 | Complete, Partial and Unavailable data states | Missing trigger is distinct from observed zero, cannot confirm | P02 |
| Q42 | Completed candles confirm, forming candles warn | Intrabar break can be withdrawn, cannot independently promote | P03 |
| Q43 | Dominance and explicit conflicts | Weekly dominates SemiAnnual, monthly dominates Annual, opposing primary bars block Enhanced PASS | P02 |
| Q44 | Seven independent reversal evidence groups and structural override | Correlated momentum warnings count once, confirmed failure overrides high scores | P03 |
| Q45 | Intact, Under Pressure, Breached and Broken | Test boundary equality, fleeting touch, closed breach, failed recovery and gap on both sides | P03 |
| Q46 | Temporary breach may recover, broken setup stays invalidated | Confirmed new structure gets a new identity | P04 |
| Q47 | Stock, structural setup and profile assessment identities | Three comparable profiles over ten runs may represent one structural opportunity and 30 assessments | P04 |
| Q48 | Active, Stagnating, Expired, Invalidated, Completed | Material progress permits bounded renewal, manual indefinite watch is distinct, downtime is not deterioration | P08 |
| Q48A | Configurable automatic and individual manual monitoring | Default on for approved list categories in enabled monitoring, overflow optional and rejects manual only | P08 |
| Q48B | Adaptive cadence and settled-candle reassessment | Calendar-aware evaluations resume without duplicate events or false intrabar confirmation | P08 |
| Q48C | Event catalogue, four priorities, global/profile/opportunity overrides | Consolidate related events and preserve new critical warnings | P09 |
| Q48D | Five delivery channels and notification centre | Test quiet hours, privacy, retries, fallback, history and authentication with fake transports | P09 |
| Q49 | Fresh, Valid, Extended, Expired, Withdrawn entries | Reassess time, extension, volatility, economics and technical conditions without changing order rules | P08 |
| Q50 | Subsequent entries require fresh independent confirmation | Preserve previous entry outcome, no automatic extra purchase | P08 |
| Q51 | Existing and projected portfolio exposure | Include same, increased, opposing, limit and unknown states without hiding qualified rows | P07 |
| Q52 | Sector, industry, historical correlation and directional exposure | Show window and coverage, distinguish stock correlation from derivative risk, no new veto | P07 |
| Q53 | Personal performance includes executed trades only | Exclude unexecuted signals and research simulations from portfolio metrics | P07 |
| Q54 | Preserve linked discovery, execution assessment and actual outcome | Explicitly linked trade retains historical snapshots and fees, missing assessment stays unknown | P07 |
| Q55 | No automatic trade attribution | No inferred matching or compulsory fields, registration works without a link | P07 |
| Q56 | Classic, Enhanced, Comparison by profile | Old profile produces Classic results, Enhanced activation remains gated | P02 |
| Q57 | One operational authority | Secondary results cannot register watches, issue operational alerts or authorize orders | P06 |
| Q58 | Summary, categories, calculation details, plain English and charts | Each sentence traces to frozen operands or missing evidence in Enhanced and Comparison | P05 |
| Q59 | Full universe comparison before caps | Default Step 4 shortlist union, compare exclusive candidates, disagreement, score, rank and missing evidence separately | P06 |
| Q60 | Independent horizon approval with five gates | A validated horizon cannot enable an unvalidated one, Classic remains available | P14 |
| Q61 | Coverage targets, independent evidence layers and walk-forward tests | Missing contract history leaves contract validation unavailable despite strong underlying evidence | P11 |
| Q62 | Extend tuning with versioned proposals and robustness checks | No optimizer writes active parameters without explicit approval | P11 |
| Q63 | Five objectives, default Balanced per horizon | Show trade-offs and normalized inputs, unchanged safety limits | P11 |
| Q64 | Reuse existing simulation and independently audit extensions | Reproduce old results before testing fills, costs, gaps and ambiguous bars | P11 |
| Q65 | Layered optimization, filter contributions and full workflow replay | Disclose omitted filters, distinguish sequential and leave-one-out effects | P11 |
| Q66 | Scheduled resource-limited research jobs | Interrupt, resume compatible checkpoints once, yield to operational workloads | P12 |
| Q67 | Periodic validation and degradation warnings | Insufficient evidence requests observation, full rerun opt-in and no automatic adoption | P12 |
| Q68 | System, approved horizon and explicit profile settings | Preview affected values, apply selectively, revalidate combinations and roll back | P12 |
| Q69 | Existing monitors remain pinned unless explicitly migrated | Distinguish configuration migration from market change, compare without duplicate alerts | P12 |
| Q70 | Follow approved version or pin scheduled and mobile profiles | Display exact effective version, no silent fallback, verify same-input contract parity | P10 |
| Q71 | Expandable phone cards | Authorized detail, warnings, charts and summaries remain readable without new write privileges | P10 |
| Q72 | Selectable category counters | Open PASS or first populated section, restore filter after chart | P10 |
| Q73 | Authenticated event links | Open original assessment and show newer expiry, never execute a trade | P09 |
| Q74 | Analysis perspectives with optional comparison | Independent launch retains defaults, desktop side by side, mobile one view plus summary | P07 |
| Q75 | Restore investigation context | Back restores run, profile, engine, symbol, setup, entry, category, filters, sort, search, page, scroll, chart and comparison | P05 |
| Q76 | Current, Delayed, Stale and Unavailable by source | Show actual timestamps and session basis, refresh stale data without overwriting history | P02 |
| Q77 | Explicit partial, interrupted and recovered execution | Reconcile every intended symbol, mark provisional rankings, retain previous success and prevent duplicate effects | P04 |
| Q78 | Protect historical market data and avoid lengthy re-ingestion. Verify backups and successful restoration before production database changes. Encryption is optional only for non-sensitive local backups under owner control. | Isolated synthetic implementation and testing may proceed. No destructive recovery or external target without approval. [Owner decision](https://github.com/Netke237/trading-assistant/issues/936) | P00 |
| Q79 | Consolidated service health and failure reporting | Differentiate closed, disabled, degraded, missed, restored, unknown and offline | P13 |
| Q80 | Dependency-ordered phases P00–P14 | Each phase remains independently testable with Classic operational | P00 |
| Q81 | Realistic interactive previews before substantial UI changes | Record owner approval against versioned baseline, prototype and parity matrix | P00 |
| Q82 | Development, integration, preview, parallel and controlled activation | Disable Enhanced and retain original and newly written evidence after rollback | P14 |
| Q83 | Twenty evidence gates and UPS regression | Every release has independent review, explicit residuals and owner acceptance | P14 |
