# P01 · #937 parity: the same UPS-style scan on the desktop and the phone

[claude · board-worker] Slice plan under #875 / #937, branch `board/trend-validation-p01-937-966fb677`, base `integration/trend-validation-875` at 49e4773e (#1029, #1044, #1054, #1058, #1072 and #1080 merged; #936 closed). Claim `TREND-VALIDATION-P01`. Door: **two-way**, because the slice changes only tests and docs: no screen, saved-data, order or authorization change. If the build ends up touching any file under `backend/app/`, `frontend/app/`, `frontend/components/` or `frontend/lib/`, the door becomes one-way and the PR waits for Kenneth. PR into `integration/trend-validation-875`.

**Status: plan audit round 1 clean (0 gate findings, 196680c9).**

## Authority

- **#937 body and plan.md P01.3:** exercise `frontend/components/mobile/ScanJobs` and the desktop with identical provider fixtures. Assert the displayed strike, side, expiry, DTE at scan, premium units and score, plus security negatives in `frontend/__tests__/mobileReadOnly.*`. Do not broaden the mobile authorization boundary. Verify the UPS case under gate U.
- **Kenneth's decisions of 2026-12-22 on #937 (binding):**
  - #937 owns all desktop/phone parity.
  - Scope: tests plus a written list of differences on identical synthetic fixtures. That includes the **blocked-card view** (conflicting and unverified contracts) on both screens.
  - Known wording differences (PC "Option mid $… / share" and "Call/Put"; phone bare "Mid" and "C/P") are **listed, not changed**.
  - **Any screen text change goes to Kenneth as screenshots first.** This plan therefore contains no screen change of any kind.
- **Kenneth 2026-12-23 on #936 (desktop-block plan, Authority):** a blocked contract keeps its name, strike, call/put, expiry and id **on the desktop only**. "The phone keeps hiding them until #937 (parity) decides." This slice does not decide it. It lists the difference and asks Kenneth (question 1).
- **Kenneth 2026-12-22 on #936, decisions 1-10 (ADR 0007, GLOSSARY.md "Conflicting contract" / "Unverified contract"):** both screens block and explain the contract and never repair it. A blocked slot keeps its price and days to expiry. Runs saved before the check read as unverified.
- **Q78 revised (2026-12-20):** isolated work on synthetic data. No production row, table or recovery operation.
- **acceptance.md gate U:** "P01 test: to be written in backend/tests/test_scan_report_lifecycle.py as test_ups_classic_saved_score_round_trip." No test of that name exists on this base (checked with grep), so this slice writes it.

## Today (base 49e4773e)

What each screen renders, read from the code. Every file and symbol named here exists on this branch.

**Desktop:** `frontend/components/organisms/TradeCard/index.tsx`, fed by Step 7 (`frontend/app/(frame)/screener/step-7-trade-card/page.tsx`) with `identity={cardIdentityGate(identity_checked, card)}` from `frontend/lib/contractIdentityGate.ts`.
- **Header identity.** `SymbolHeader` shows `data.status`, the status before gates. Beside it is the Final Status badge: `shownFinalStatus(finalStatus, earningsZone)`, or `BLOCKED` when `identity.shown.status === 'conflicting'`. The headline shows `` `$${strike} ${rightLabel(right)}` `` ("Call" / "Put"), `` `Expires ${readableExpiryLong(expiry)}` `` and `` `${dte} days to expiry · Option mid $${mid.toFixed(2)} / share` ``.
- **Contract Details.** Strike `$<strike>`, Expiry raw ISO, Right "Call" / "Put", Mid `$<mid.toFixed(2)>`, DTE `<dte>d`, and "Capital at risk" `$<(mid × contracts × 100).toFixed(0)>` (`lib/risk.ts` `capitalAtRisk`). The raw contract id is in the panel header.
- **Scores.** The "Stock Qualification" title meta reads `<stockScore>/100 · <stockConfidence> · backtested confidence <confidence>%`. The "Contract Qualification" meta reads `<contractScore>/100 · <contractConfidence>`, or `—` when blocked.
- **Conflicting card.** "Contract blocked", a `BLOCKED — <reason>` line, and the saved name, strike, right, expiry, Mid and DTE kept. Delta, Theta, IV and Capital at risk show `—`.
- **Unverified scan.** A `UNVERIFIED — <UNVERIFIED_REASON>` line, with every figure still shown. `components/organisms/UnverifiedScanNotice` (mounted in `app/(frame)/screener/layout.tsx`) puts an amber banner on steps 4-7.
- **DTE is never recomputed.** No desktop code ages `contractDetails.dte`. Earnings days **are** aged against today, on the Step 7 page (`lib/earningsGate.ts` `earningsGateFor`).

**Phone:** `frontend/components/mobile/ScanJobs/TradeCardScreen.tsx`, which prints the server's whitelist view (`backend/app/services/phone_trade_card.py` `options_card_view`) through `show()` (`CardFields.tsx`): the stored value as text, or `—`.
- **Head.** The badge and the "Final status" field both show `finalStatus`. Then "Score" (`stockScore`).
- **Contract.** Contract (raw id), "Blocked" (the server's `contractBlockedReason`, when present), Strike (bare number), Right (`C` / `P`), Expiry (raw ISO), Days to expiry, Mid (bare number, not rounded by the phone).
- **Score breakdown.** Stock score, Contract score, "Status before gates" (`status`), Contract confidence, and the five stock components.
- **Conflicting slot.** The server blanks it before the phone sees it (`backend/app/services/linked_reads.py` `blank_primary`; manual origin through `manual_run_view._blank_refused`). The name, strike, right, expiry, Greeks, contract score and contract breakdown come through as `—`. Mid and DTE stay (decision 2). `finalStatus` and `contractConfidence` are **not** blanked.
- **Unverified.** The card response carries `identity_unverified: true` (`backend/app/routers/scan_jobs.py` `_unverified`), but the phone parser (`frontend/lib/mobile/scanJobs.ts` `parseCard`) does not read it. So the card body shows the contract as normal. Only the "Paper order" box says why it cannot be ordered: the server's order check, `phone_order.IDENTITY_UNCHECKED_MESSAGE`, the same sentence as the desktop's `UNVERIFIED_REASON`.
- **Orders.** The phone opens orders only from the box (`components/mobile/Order/OrderCheckBox.tsx`). "Prepare paper order" renders only outside the `blocked` and `contract` states. `phone_order.select_contract` refuses bearish cards, puts and spreads, whatever their identity.

The producer writes `mid` as `round(premium, 2)` and `stockScore` as the scorer's `round(weighted_score)` integer (`backend/app/routers/scan.py`, `backend/app/scoring/stock_scorer.py`). So for data the current producer writes, both screens print the same numbers. Only the formatting differs.

## Number disagreements found in the code (to report, not to fix here)

**None on the six fields the ticket names (strike, side, expiry, DTE at scan, premium, score) for producer-written values.** The tests below pin that. Two things are close to a number difference. Both go in the difference list and to Kenneth, unchanged:

1. **Mid rounding (latent).** The desktop prints `mid.toFixed(2)` and the phone prints the stored number as is. They agree for every mid the producer writes (always 2 dp). They would differ only for a stored mid with more decimals, which no current writer produces. Listed as format, with this caveat.
2. **Days to earnings on a later day (outside the six fields, by design).** Desktop Step 7 ages `earningsDays` by the scan's age (Kenneth 2026-10-03, F4) and prints the aged number in its earnings sentence. The phone card prints the stored scan-day number under "Days to earnings". On any day after the scan, the two screens show different numbers. Step 7 is a page-level path, outside `TradeCard`, so the parity test does not render it. It is listed with a pointer to the code.

**Disagreements in verdict or state (not numbers, but not wording either). Listed and asked, not changed:**
- **Blocked card status.** The desktop Final Status says `BLOCKED`. The phone header and "Final status" show the scan's stored verdict (fixture: `PASS`) above a "Blocked" line (question 2).
- **Header badge field.** The desktop symbol header shows the status before gates (`status`). The phone header badge shows the final status (`finalStatus`). On a card where the two differ (fixture BRK.B: `PASS` vs `CAUTION`), the two top badges disagree.
- **Blocked contract identity.** The desktop shows the name, strike, call/put and expiry. The phone shows `—` (question 1).
- **Contract confidence on a blocked card.** The desktop hides it (Contract Qualification meta `—`). The phone still prints the stored "Contract confidence".
- **Unverified marker.** The desktop shows a banner and an `UNVERIFIED` line. The phone card body shows nothing, and only its order box carries the sentence (question 3).
- **Stored reward/risk.** The phone prints the stored `rrRatio` (gate U: 1.61). The desktop card renders no field for `data.rrRatio`; its R:R figures are computed client-side on other bases. This is an absence, not a disagreement on the same field.

## The identical synthetic fixture

One new file, **`backend/tests/fixtures/ups_display_parity.json`**. It is shared the same way `options_report_view.json` and `strike_format_golden.json` already are: pytest reads it with `Path(__file__).parent / "fixtures/..."` and Jest reads it with `path.resolve(__dirname, '../../backend/tests/fixtures/...')`. It is hand-written, never generated by running the code (CODING_STANDARDS §2: a golden is never regenerated to pass).

It reuses the shapes already in the repo: card fields as in `backend/tests/fixtures/phone_order_parity.json` `stored_card`, and the verdict block as in `frontend/test-utils/identityFixtures.ts`. No existing fixture fits as is. The producer fixtures (`test_producer_identity.ups_chain`) date their expiries from `date.today()`, so their DTE moves every day, and the frontend fakes (`__mocks__/mobileScanFakes.ts`) are wire shapes, not desktop cards.

Labelled at the top (`"_note"`): synthetic; not the private 14 December 2026 report; the historical 110 call, 185 DTE and 8.65 premium are **not** reproduced or reconstructed.

| Key | Content |
|---|---|
| `scan` | One desktop Options `ScanResult` as `/api/scan/last` returns it. `scan_id` `"REC-20261216-0A1B2C3D"` (the `new_rec_id` shape), `timestamp` `"2026-12-16T15:00:00+00:00"`, `schema_version` 3, `identity_checked: true`, three candidates (below), `rejected: []`. It must pass `ScanResult.model_validate`, and the Jest side assigns it to `ScanResult` / `TradeCardData` with no `as` cast, so a missing field fails typecheck instead of crashing a render. |
| `now` | `"2026-12-16T15:05:00+00:00"`. Every backend order-path call takes it explicitly, so a stale-run or expiry check never reads the real clock. |
| `phone` | The expected phone card JSON (`card` object) per symbol, for the `checked` scan and for the `unchecked` scan, plus the expected `identity_unverified` per scan. |
| `order` | The expected order-path outcome per symbol and scan: the contract label, or `{code, message}` of the refusal. |

The **unchecked** scan is not stored separately. Both test sides derive it from `scan` the same way `test_identity_restore.without_identity` does: drop `identity_checked` and every card's `contractIdentity`. So "identical input" holds by construction.

### The three candidates

| Symbol | Case | direction · status · finalStatus | stockScore · stockConfidence · confidence | contract · strike · right · expiry · dte · mid | contractScore · contractConfidence | contractIdentity |
|---|---|---|---|---|---|---|
| UPS | clear call (gate U inputs) | Bullish · CAUTION · CAUTION | 72 · CAUTION · 70; stockBreakdown trend 100, pullback 63, trigger 10, event 90, volatility 90 | `UPS\|110\|2027-06-18\|C` · 110 · C · 2027-06-18 · 184 · 8.4 | 59 · CAUTION | all clear |
| BRK.B | clear put, fractional strike, dotted symbol | Bearish · PASS · CAUTION | 68 · PASS · 70 | `BRK.B\|22.5\|2027-01-29\|P` · 22.5 · P · 2027-01-29 · 44 · 1.95 | 64 · PASS | all clear |
| MSFT | conflicting call | Bullish · PASS · PASS | 81 · PASS · 70 | `MSFT\|450\|2027-01-15\|C` · 450 · C · 2027-01-15 · 30 · 12.3 | 66 · PASS | `primary: "conflict"`, `primaryParts: ["expiry"]` |

All three: `rrRatio` (UPS 1.61), `earningsDays` 60 with `earningsVeto: false` (outside every window, so the desktop earnings zone is `none`), `spreadType: "single"`, no `legs`, `alternatives: []`, `alternativesCount: 0`, a full `entry` / `exit` / `contractBreakdown`, and `delta` / `theta` / `ivRank` values. Each DTE is the calendar distance from 2026-12-16 to its expiry (184, 44, 30), so the fixture is self-consistent. Every expiry is a Friday. UPS mid 8.4 is chosen so the desktop's trailing zero (`$8.40`) shows against the phone's `8.4`.

## Expected display, per case (known-answer tests)

D = desktop `TradeCard` with `identity={cardIdentityGate(scan.identity_checked, card)}`, default `earningsZone` and `contracts`. P = phone `TradeCardScreen` fed the `phone` golden through the mocked card route. `—` is U+2014.

### 1. UPS, checked scan (clear call)

| Field | Desktop | Phone |
|---|---|---|
| Strike | headline `$110 Call`; Details Strike `$110` | Strike `110` |
| Side | `Call` (headline and Details Right) | Right `C` |
| Expiry | headline `Expires 18 June 2027`; Details Expiry `2027-06-18` | Expiry `2027-06-18` |
| DTE at scan | `184 days to expiry`; Details DTE `184d` | Days to expiry `184` |
| Premium + units | `Option mid $8.40 / share`; Details Mid `$8.40`; Capital at risk `$840` | Mid `8.4` (no unit) |
| Score | Stock Qualification meta starts `72/100 · CAUTION`; Contract Qualification meta `59/100 · CAUTION` | Score `72`; Stock score `72`; Contract score `59`; Trend `100`, Pullback `63`, Trigger `10`, Event score `90`, Volatility `90` |
| Status | symbol-header badge `CAUTION`; Final Status `CAUTION` | badge `CAUTION`; Final status `CAUTION` |
| Block state | no `BLOCKED`, `UNVERIFIED` or "Contract blocked" text | no "Blocked" field |
| Order | not rendered by `TradeCard` (Step 7 page) | order box mocked `ready`; "Prepare paper order" present |

### 2. BRK.B, checked scan (clear put)

| Field | Desktop | Phone |
|---|---|---|
| Strike / side | `$22.5 Put`; Strike `$22.5`; Right `Put` | Strike `22.5`; Right `P` |
| Expiry | `Expires 29 January 2027`; `2027-01-29` | `2027-01-29` |
| DTE | `44 days to expiry`; `44d` | `44` |
| Premium | `Option mid $1.95 / share`; Mid `$1.95`; Capital at risk `$195` | Mid `1.95` |
| Score | `68/100 · PASS`; `64/100 · PASS` | Score `68`; Contract score `64` |
| Status | symbol-header badge `PASS` (status); Final Status `CAUTION` | badge `CAUTION`; Final status `CAUTION`; Status before gates `PASS` |
| Order | n/a | order box `blocked` with `phone_order`'s bearish message, "Bearish setups are not validated yet, so no opening order is placed for them."; no "Prepare paper order" |

### 3. MSFT, checked scan (conflicting call, the blocked-card view)

Reason sentence R = `This contract's expiry did not match its other saved details, so it cannot be quoted, tracked or ordered. Run a new scan.` (`linked_reads.blocked_reason(("expiry",))`, equal to `identityReason(['expiry'])`).

| Field | Desktop | Phone |
|---|---|---|
| Block state | Final Status badge `BLOCKED`; line `BLOCKED — ` + R; `Contract blocked` | field Blocked = R; no `BLOCKED` badge |
| Strike / side / expiry | kept: `$450 Call`, `Expires 15 January 2027`; Details `$450`, `2027-01-15`, `Call`; contract id `MSFT\|450\|2027-01-15\|C` in the panel header | Contract `—`, Strike `—`, Right `—`, Expiry `—` |
| DTE | `30 days to expiry`; `30d` | Days to expiry `30` |
| Premium | `Option mid $12.30 / share`; Mid `$12.30`; Capital at risk `—` | Mid `12.3` |
| Greeks | Delta `—`, Theta / day `—`, IV / IV rank `—` | Delta `—`, Theta `—`, IV rank `—`, IV `—`, IV percentile `—` |
| Score | Stock Qualification meta starts `81/100 · PASS`; Contract Qualification meta `—` | Score `81`; Stock score `81`; Contract score `—`; DTE fit … Spread score `—`; Contract confidence `PASS` (kept) |
| Status | symbol-header badge `PASS` | badge `PASS`; Final status `PASS` |
| Order | n/a | order box `blocked`, reason R; no "Prepare paper order" |

### 4. Unchecked scan (unverified), all three symbols

U = `This scan was saved before contracts were checked, so its contracts cannot be verified. Run a new scan to trade.` (`UNVERIFIED_REASON` = `phone_order.IDENTITY_UNCHECKED_MESSAGE`).

| Field | Desktop | Phone |
|---|---|---|
| Block state | line `UNVERIFIED — ` + U on every card; Final Status is the normal badge (UPS `CAUTION`, BRK.B `CAUTION`, MSFT `PASS`); no `BLOCKED`, no "Contract blocked". `UnverifiedScanNotice` on `/screener/step-7-trade-card` with options mode: `Unverified scan — saved before contracts were checked` and its second line | the card body carries no "Blocked" field and no word matching `/verif/i` outside the order box; the order box is `blocked` with reason U on every card |
| Strike / side / expiry / DTE / premium / score | exactly as cases 1-3 checked, **including MSFT, now fully shown** (no conflict is known without the check), with Delta / Theta / IV / Capital at risk shown | exactly as cases 1-2, and MSFT fully shown: Contract `MSFT\|450\|2027-01-15\|C`, Strike `450`, Right `C`, Expiry `2027-01-15`, Contract score `66` |

### 5. Scan-time figures

With the system clock moved to 2027-01-04 15:00 UTC (`jest.setSystemTime`), both screens still show DTE 184 / 44 / 30, not the distance to that day (165 / 25 / 11). The phone banner still reads `Scan-time figures from ${formatLocalTime(Date.parse(finished_at))} - not a live quote.`

## Tests

### T1: backend: fixture, the phone golden from the real readers, gate U

**`backend/tests/test_display_parity.py`** (new). It uses `env`, `persist`, `rows_snapshot` and `client` from `tests/test_producer_identity.py` / `tests/conftest.py` as `tests/test_identity_restore.py` does: temp SQLite, fake notifications, no network, no broker. It also uses the `_desktop` autouse pattern of `test_identity_restore.py` for `scan_module._last_result`.
1. `test_the_fixture_is_a_checked_options_result`: `ScanResult.model_validate(scan)`. `identity_checked` is true, the candidates are UPS, BRK.B and MSFT, and each `contractIdentity` is aligned with its card. Each DTE equals the calendar days from the scan date to its expiry (a hand check, written out in the test).
2. `test_the_manual_card_is_the_phone_golden[UPS|BRK.B|MSFT]`: set `scan_module._last_result` to the typed scan and GET `/api/scan-jobs/manual/options/<scan_id>/card/<SYM>`. The `card` equals `phone.checked[SYM]` key for key, and `identity_unverified` is absent.
3. `test_job_and_scheduled_cards_equal_the_manual_card[phone|schedule]`: `persist(env, monkeypatch, typed_scan, origin)` and GET `<url>/card/<SYM>` for each symbol. Each card equals `phone.checked[SYM]`, except for keys in a module constant `ORIGIN_ONLY`. That constant starts **empty**. A key may be added only with a line in the difference list saying why (for example, text the persisted projection blanks). It may never hold `contract`, `contractDetails`, `stockScore`, `contractScore`, `finalStatus`, `status` or `contractBlockedReason`; the test asserts that.
4. `test_an_unchecked_scan_reads_unverified_on_every_origin[manual|phone|schedule]`: the derived unchecked scan. Every card equals `phone.unchecked[SYM]` and `identity_unverified` is true.
5. `test_the_order_path_refuses_as_the_golden_says[manual|phone|schedule]`: `phone_order.load_card` then `select_contract(loaded, "auto", now=fixture now)`. Checked scan: UPS returns option symbol `UPS|110|2027-06-18|C`; BRK.B raises `bearish`; MSFT raises `no_contract` with message R. Unchecked scan: `load_card` raises `identity_unverified` with message U for every symbol. Expected values come from the `order` key.
6. `test_reading_the_cards_writes_nothing`: `rows_snapshot(env)` is byte-identical before and after every read above.

**`backend/tests/test_scan_report_lifecycle.py`**, one new test, the name acceptance.md gives:
7. `test_ups_classic_saved_score_round_trip`. The two steps can be written as one test or two; the name is fixed.
   - **(a) Score.** `stock_scorer.score_stock("UPS", "Bullish", "Position", bars=<the repo's mock candles>, scoring_mode="options")`, with `_rule_trend`, `_rule_pullback`, `_rule_trigger` (vol bonus 0), `_rule_event` and `_rule_vol` patched to return `RuleResult`s scoring 100, 63, 10, 90 and 90. It returns `score == 72`. The comment carries the hand calculation 100 × 0.30 + 63 × 0.20 + 10 × 0.20 + 90 × 0.20 + 90 × 0.10 = 71.6, so 72 (the Position weights in `config/scoring_rules.yaml`; SemiAnnual mapped to Position, per gate U).
   - **(b) Round trip.** The fixture's typed UPS candidate goes through `lifecycle.run_reported_scan` with a fake core (the `lifecycle` fixture). `scan_reports.get_run` gives back `stockScore` 72, the five components, `contractScore` 59, `rrRatio` 1.61, `finalStatus` CAUTION, and the exact identity: contract `UPS|110|2027-06-18|C`, strike 110, expiry 2027-06-18, right C, dte 184, mid 8.4. The docstring says: synthetic, arithmetic verification plus saved round trip, not historical replay; no Enhanced grade.

Run on Python 3.11 (check `python --version` first; AGENTS.md "Backend runtime"):

```sh
cd backend && python -m pytest -q tests/test_display_parity.py tests/test_scan_report_lifecycle.py tests/test_identity_restore.py tests/test_linked_reads.py tests/test_phone_trade_card.py
```

### T2: frontend: both screens on the same fixture, security negatives, the difference list

**`frontend/__tests__/upsDisplayParity.test.tsx`** (new). It reads the fixture with `fs`, as `SavedScanReportInspector.test.tsx` does. It renders the desktop `TradeCard` (mocking `@/lib/api` and `InlineChartPanel` as `TradeCard.identity.test.tsx` does) and the phone `TradeCardScreen` (fetch stub as in `components/mobile/__tests__/TradeCardScreen.test.tsx`, bodies built with `cardBody` and `orderCheckWire` from `__mocks__/mobileScanFakes.ts`). It renders `UnverifiedScanNotice` with `useScanStore.setState` and a mocked `usePathname`, as its own test does. It uses fake timers at 2026-12-16 15:05 UTC, except in test 7.
1. `a clear call (UPS): desktop and phone show the same strike, side, expiry, DTE, premium and score`: every row of case 1, exact text.
2. `a clear put (BRK.B): fractional strike and a put read the same on both screens`: case 2.
3. `a conflicting call (MSFT): both screens block it and keep its DTE and mid`: case 3, including R on both and the listed differences (identity kept vs `—`, `BLOCKED` vs stored `PASS`, contract confidence).
4. `an unchecked scan: both screens refuse every contract with the same sentence`: case 4 for all three symbols, plus the desktop notice. Phone: nothing matching `/verif/i` outside the "Paper order" box.
5. `the phone reads the same card from a job, a scheduled run and a manual run`: the UPS and MSFT goldens through `{kind:'job'}`, `{kind:'scheduled'}` and `{kind:'manual'}` sources render the same six fields and block state. MSFT has a blocked reason, so it shows no "Contract name not stored for background runs" note.
6. `a blocked or unverified phone card offers no paper order`: for MSFT checked and every unchecked card, `queryByRole('button', {name: 'Prepare paper order'})` is null and no link targets the order screen.
7. `DTE stays the scan's on a later day, on both screens`: case 5.

**`frontend/__tests__/mobileReadOnly.network.test.tsx`**, one new test in the file's existing style (real `/m` layout and page, `wire` / answers map, the press-every-control walk):
8. `a blocked and an unverified trade card: only GETs, and no paper-order control`: open `#/scan/manual/options/<scan_id>/MSFT` (checked golden, order check blocked with R) and the UPS card of the unchecked golden (order check blocked with U). Press every control found, including "Check again". Every request is a GET to that card path or its `/api/phone-orders/checks/...` path. There is no POST, PUT or DELETE. No "Prepare paper order" or "Choose another contract" control appears, and browser storage holds only `bamendjou:mobile*` keys.

**`frontend/__tests__/mobileReadOnly.static.test.ts`**, one new test under "the phone app is read-only":
9. `decides no contract block itself: no module of the phone tree reaches the desktop identity gate or trade card`: following the file's existing import walk from `TREE`, no reached module is `lib/contractIdentityGate.ts` or under `components/organisms/TradeCard/`. The phone's block comes from the server only (decision 6: the phone block is server-enforced).

The existing boundary pins stay green **unchanged**: "asks for exactly nine read suffixes, and writes to exactly two of them" (scan jobs), "reads the list, one status and the order check, and writes to exactly five paths" (phone orders), "sets a request method nowhere but in the four writer modules", and `__tests__/mobileReasonWording.static.test.ts`. No assertion in an existing test is edited, weakened or deleted.

```sh
cd frontend && npm run typecheck && npm run test -- --runInBand --testPathPattern='upsDisplayParity|mobileReadOnly|TradeCardScreen|TradeCard\.identity|UnverifiedScanNotice|contractIdentityGate'
```

### Red first, for tests of behaviour that already exists

This slice changes no application code, so every new test is expected to pass on its first run against the unchanged code. CODING_STANDARDS §6 "red before green" is met through the sabotage check instead. Each test counts only once the implementer has shown it red under a named, temporary mutation, reverted before commit and reported with its failing test names:

- `linked_reads.DETAIL_FIELDS` gains `mid` (or `dte`) → T1-2/3 red (phone loses Mid 12.3 / DTE 30). (Record correction: not T2; the Jest tests render the golden and never call the backend.)
- `blank_primary` stops setting `contractBlockedReason` → T1-2 red. (Record correction: not T2, for the same reason.)
- `scan_jobs._unverified` returns `{}` → T1-4 red.
- `select_contract` ignores `contractBlockedReason` → T1-5 red (generic message instead of R).
- The fixture UPS `mid` changed to 8.45 in a scratch copy only (golden left at 8.4) → T1-2/3, T1-7b and T2-1 red. This proves the goldens are compared, not echoed.
- `_rule_trigger` patched to 15 → T1-7a red (73). (Record correction: this said 11, which gives 71.8 and rounds to 72, so it stays green.)
- The desktop `rightLabel` returns `C` / `P` → T2-1/2 red. The phone `show()` applies `toFixed(2)` → T2-1 red (`8.40`).
- The desktop headline computes DTE from expiry and `Date.now()` → T2-7 red.
- `cardIdentityGate` ignores `identity_checked` → T2-4 red.
- `OrderCheckBox` renders `PrepareOrderButton` in its `blocked` branch → T2-6 and test 8 red.
- A file under `components/mobile/` imports `@/lib/contractIdentityGate` → test 9 red.

## The written difference list

Deliverable: **`docs/search-profiles/redesign/P01-937-parity-differences.md`** (T2). It must contain:

1. **Header.** Exact revision tested, fixture path and its git blob hash, both test commands and their pass counts, Python 3.11.x and Node versions, and the date. It also states: synthetic, isolated, no screen change, and no historical replay.
2. **Difference table.** Columns: #, what, desktop (exact text), phone (exact text), kind (`wording` / `format` / `state` / `number` / `absent`), same underlying value (yes/no), pinned by (test name), disposition. It holds at least these rows:
   - side `Call` / `Put` vs `C` / `P`;
   - premium `Option mid $8.40 / share` and Details `$8.40` vs bare `8.4`, including the 2-dp rounding caveat;
   - Capital at risk (desktop only);
   - strike `$110` vs `110`;
   - expiry `Expires 18 June 2027` + ISO vs ISO only;
   - DTE `184 days to expiry` / `184d` vs `184`;
   - score `72/100 · CAUTION` (in a collapsed section title) vs `72`;
   - symbol-header badge `status` vs `finalStatus`;
   - blocked: Final Status `BLOCKED` vs stored verdict;
   - blocked: identity kept vs `—`;
   - blocked: contract confidence hidden vs kept;
   - unverified: banner + line vs order box only;
   - the scan time (phone banner; desktop card none);
   - stored R/R (phone only);
   - alternatives (desktop table vs phone count only; not compared, fixture has none);
   - days to earnings aged on desktop Step 7 vs stored on the phone;
   - every `ORIGIN_ONLY` key, if any.

   Disposition is "listed, not changed (Kenneth 2026-12-22)" for wording and format, and "question N for Kenneth" for state differences.
3. **"Number disagreements" section.** Says plainly: none on the six fields for producer-written values, with the two near-number items above.
4. **"Not compared" section.** Spreads and legs, alternatives, the Step 7 page level (live quotes, Step 6 picks, earnings ageing, actions), compact run-list rows, real devices and browsers. Each with the gate it still leaves open (gate 12 old-client / real-device, gate 17 visual).
5. **"Questions for Kenneth".** Questions 1-3 below, with recommendations.

No screenshots are required: nothing on screen changes. If the implementer has a browser, screenshots of both screens on this fixture may be added under `docs/search-profiles/redesign/P01-937-parity-screens/`, made the way `P01-936-phone-screens/README.md` describes (synthetic data, local fake server). That is optional evidence, not a deliverable.

## Recording gate U in the evidence ledger

`acceptance.md` is the ledger ("Attach evidence by exact revision, fixture, environment and reviewer"). T2 appends to the end of section "U · Permanent UPS regression" only, with no other edit:

> **P01 evidence (#937, <date>, revision <sha>).** `test_ups_classic_saved_score_round_trip` (backend/tests/test_scan_report_lifecycle.py) and the parity tests in [P01-937-parity-differences.md](P01-937-parity-differences.md) on fixture `backend/tests/fixtures/ups_display_parity.json` (synthetic, Python 3.11.x). Covered: the arithmetic 71.6 → 72 through `score_stock`, the saved round trip of score, components and exact identity, and the same values on the desktop and phone screens (all three phone origins). Not covered: replay of the original report (not used), bullish/bearish engine comparison and the Enhanced checks (P02-P03). Reviewer: <auditor id, round>. Gate status: evidence attached; the release gate stays pending until owner acceptance (gate 20).

The reviewer and revision are filled in after the clean code-audit round. No other ledger row changes status. A plan or audit cannot clear a production gate (plan.md "Gate U").

## Tickets

Cut automatically under #937 (`docs/agents/issue-tracker.md`). Test-first, each ≤ ~500 lines:

| Ticket | Layer | Contents | Size (est.) | Blocked by |
|---|---|---|---|---|
| 937-T1 Backend parity golden and gate U test | backend tests only | `backend/tests/fixtures/ups_display_parity.json`, `backend/tests/test_display_parity.py` (tests 1-6), `test_ups_classic_saved_score_round_trip` (7) | ~230 JSON + ~220 Python | none |
| 937-T2 Desktop/phone parity tests, security negatives, difference list | frontend tests + docs | `frontend/__tests__/upsDisplayParity.test.tsx` (tests 1-7), one test each in `mobileReadOnly.network.test.tsx` (8) and `mobileReadOnly.static.test.ts` (9), `P01-937-parity-differences.md`, the gate U lines in `acceptance.md` | ~330 TS + ~150 docs | T1 (the golden) |

If a golden value turns out wrong while building, the implementer stops and reports which of two cases it is. A writing slip (fixture inconsistent with the stated rules) is fixed in the golden, with the reason. A real behaviour difference is reported as a finding, and application code is not changed; a row in the difference list or a question to Kenneth follows.

## Out of scope

- **Any screen, text, layout or label change** on either screen, including the wording differences listed above (Kenneth 2026-12-22: screenshots first, in a separate slice).
- **Any file under `backend/app/`, `frontend/app/`, `frontend/components/`, `frontend/lib/`**, the mobile auth modules, `.github/`, `.claude/` or `docs/superpowers/PROJECT_STATE.json`. No new route, no new phone write, no change to `scan_jobs`, `phone_orders`, `mobile_auth` or the phone parser.
- **No broadening of the mobile authorization boundary.** The phone keeps its four writer modules and existing paths. The phone still decides no block itself.
- Spreads, legs and alternatives parity; Step 6 picks; Step 7 page-level actions; real-device, old-client and visual gates (12, 17); the Enhanced engine and the rest of gate U (P02-P03); any production database, broker or recovery operation.
- Deciding questions 1-3.

## Questions for Kenneth (do not block this slice; numbered for `needs-kenneth`)

1. **Blocked contract name on the phone.** The desktop now shows a blocked contract's name, strike, call/put and expiry (your 2026-12-23 answer, desktop only, "until #937 decides"). The phone shows dashes. Should the phone show them too? **Recommendation: no, keep the phone as it is.** The phone's refusal is enforced on the server by removing strike, expiry and call/put from the blocked slot (`phone_order.select_contract` reads them directly). Showing them would need a server change on the order path (one-way door) plus phone screenshots. The phone still shows Mid, days to expiry and the reason.
2. **Blocked card verdict on the phone.** On a blocked card the phone header and "Final status" show the scan's verdict (for example PASS) above the "Blocked" line, while the desktop shows BLOCKED. Should the phone show BLOCKED there? **Recommendation: yes, in a small follow-up phone-only display slice, screenshots first.** It would use the server's existing `contractBlockedReason`, add no server change, and write no phone sentence of its own.
3. **Unverified scan on the phone.** The phone card looks normal for a run saved before the check; only the Paper order box says it cannot be traded. The desktop shows a banner. Should the phone card show a short banner? **Recommendation: yes, in the same follow-up as question 2, screenshots first.** The server already sends `identity_unverified: true`; the phone parser would read it.

## Acceptance checklist

- [ ] Plan audit clean (fresh `gate-auditor`, cap 3).
- [ ] T1 and T2 built test-first. Every sabotage mutation above shown red and reverted, with the failing test names in each implementer report.
- [ ] Python 3.11 backend command above green. Known base failures listed separately (`test_scan_job_runner::test_push_payload_for_a_failed_job_never_carries_exception_text` failed on the base before this slice, per #936).
- [ ] `npm run typecheck` clean; the Jest command above green; full `npm run test` with no new failure.
- [ ] `git diff --stat origin/integration/trend-validation-875...HEAD` touches only `backend/tests/`, `frontend/__tests__/` and `docs/search-profiles/redesign/`.
- [ ] `P01-937-parity-differences.md` written with every required row and section. Questions 1-3 posted on #937 with `needs-kenneth`.
- [ ] Gate U evidence lines appended to `acceptance.md` after the clean code audit.
- [ ] One `/pocock-code-review`, fixed once; a clean independent gate-audit round on `origin/integration/trend-validation-875..HEAD` with the sabotage check.
- [ ] PR into `integration/trend-validation-875`, `Door: two-way` (tests and docs only). Merged by the door rule (`docs/agents/board.md` step 7) only if every condition holds; otherwise it waits.

## Risks for the auditor

1. **Tests that pass on the first run.** With no app change, a test that asserts the wrong thing still passes. Check that every sabotage above was really run and turned the named tests red. Check that the goldens hold literal expected values (`"8.4"`, `"$8.40"`, `184`) and are not built by calling the code under test.
2. **Hand-written golden vs real readers.** T1 must compare the real route output to the golden key for key. A test that copies the route output into the golden proves nothing. Check the "UPS mid 8.45" sabotage: changing the fixture without the golden must turn T1-2/3 red as well as T1-7b and T2-1.
3. **Clock.** The scan date is in the past, so a run is stale for orders, and MSFT expires on 2027-01-15. Every backend order-path call must pass the fixture `now`, and every Jest test must use fake timers. Check that no assertion depends on the real date; for example, run T1 with the system clock faked to 2027-02-01.
4. **Cross-origin differences hidden in `ORIGIN_ONLY`.** It must stay empty, or list only keys that appear in the difference list, never an identity, score, status or block key.
5. **Typed fixture.** A TS `as` cast on the fixture could hide a field the desktop needs. The desktop render would then crash or show `undefined`, and the test might still match the phone side. The fixture must typecheck as `ScanResult` / `TradeCardData` without a cast.
6. **Partial desktop coverage.** The parity test renders `TradeCard` and `UnverifiedScanNotice`, not the Step 7 page. Earnings ageing, live quotes, Step 6 picks and the action refusals are covered by the #936 desktop-block tests, not here. The difference list must say so rather than claim page-level parity.
7. **Scope creep into screens.** Any edit under `frontend/components/`, `frontend/lib/` or `backend/app/` breaks Kenneth's "screenshots first" rule and the two-way door call.
8. **Gate U overclaim.** The ledger lines must not call gate U passed or historical replay done. Arithmetic plus a synthetic round trip is evidence attached; release acceptance is the owner's.
9. **Python 3.12.** Run on 3.11 only. Summation order matters to 71.6 → 72 only marginally, but the repo rule is absolute.
