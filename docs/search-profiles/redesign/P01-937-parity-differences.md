# P01 · #937 parity: what differs between the desktop and the phone

The same synthetic scan on the desktop trade card and the phone trade card. Plan: [P01-937-parity-plan.md](P01-937-parity-plan.md). Ticket: #1093 (golden: #1092).

**Synthetic and isolated:** one hand-written fixture, no network, no broker, no production data. **No screen changed.** **No historical replay:** the private 14 December 2026 report is not reproduced.

## Revision and environment

| | |
|---|---|
| Date | 2026-12-24 |
| Revision tested | tested at the commit that adds this list's last edit (see git log for this file), branch `board/trend-validation-p01-937-966fb677`; fixture blob `80fdb6d11ee8d84e97c15b9094be5369216cc47e`; no file under `backend/app/` or `frontend/app`, `components`, `lib` differs |
| Fixture | `backend/tests/fixtures/ups_display_parity.json`, git blob `80fdb6d11ee8d84e97c15b9094be5369216cc47e` |
| Python | 3.11.18 |
| Node | v22.24.0 |

Commands and pass counts:

- `cd backend && python -m pytest -q tests/test_display_parity.py tests/test_scan_report_lifecycle.py tests/test_identity_restore.py tests/test_linked_reads.py tests/test_phone_trade_card.py`: **167 passed**.
- `cd frontend && npm run typecheck && npm run test -- --runInBand --testPathPattern='upsDisplayParity|mobileReadOnly|TradeCardScreen|TradeCard\.identity|UnverifiedScanNotice|contractIdentityGate'`: typecheck clean, **8 suites, 121 tests passed**.
- `cd frontend && npm run test` (everything): **521 suites, 9007 tests passed**.

## Difference table

Desktop = `components/organisms/TradeCard` (and `UnverifiedScanNotice`). Phone = `components/mobile/ScanJobs/TradeCardScreen`. UPS unless another symbol is named. Test names are short for:

- **call**: "a clear call (UPS): desktop and phone show the same strike, side, expiry, DTE, premium and score"
- **put**: "a clear put (BRK.B): fractional strike and a put read the same on both screens"
- **conflict**: "a conflicting call (MSFT): both screens block it and keep its DTE and mid"
- **unchecked**: "an unchecked scan (…): both screens refuse the contract with the same sentence"
- **origins**: "the phone reads the same card from a job, a scheduled run and a manual run"
- **later day**: "DTE stays the scan's on a later day, on both screens"

All are in `frontend/__tests__/upsDisplayParity.test.tsx`.

"L" in the disposition column = listed, not changed (Kenneth 2026-12-22).

| # | What | Desktop (exact text) | Phone (exact text) | Kind | Same underlying value | Pinned by | Disposition |
|---|---|---|---|---|---|---|---|
| 1 | Side | `$110 Call`, Right `Call`; BRK.B `$22.5 Put`, `Put` | Right `C`; BRK.B `P` | wording | yes | call, put | L |
| 2 | Premium and unit | `184 days to expiry · Option mid $8.40 / share`; Details Mid `$8.40` | Mid `8.4`, no unit, no currency sign | format (both agree at 2 decimals, the only precision the producer writes; the desktop rounds to 2 decimals and the phone prints the stored number, so a stored mid with more decimals would read differently) | yes | call, put, conflict | L |
| 3 | Capital at risk | `Capital at risk` `$840` | not shown | absent | n/a | call | L |
| 4 | Strike | `$110`, `$110 Call` | Strike `110` | format | yes | call, put | L |
| 5 | Expiry | `Expires 18 June 2027` and Details Expiry `2027-06-18` | Expiry `2027-06-18` only | format | yes | call, put | L |
| 6 | DTE at scan | `184 days to expiry`, DTE `184d` | Days to expiry `184` | format | yes | call, later day | L |
| 7 | Score | section title `Stock Qualification` `72/100 · CAUTION · backtested confidence 70%` (the section starts closed); `Contract Qualification` `59/100 · CAUTION` | Score `72`, Stock score `72`, Contract score `59` | format | yes | call, put | L |
| 8 | Top status badge (BRK.B) | symbol header `PASS` (status before gates); Final Status `CAUTION` | header badge `CAUTION` (final status); "Status before gates" `PASS` | state (the two top badges show different fields) | yes, both stored values are on both screens | put | L — #1105 Option A (Kenneth 2026-12-25): phone header badge stays `finalStatus` (`CAUTION` on BRK.B, `BLOCKED` on MSFT) |
| 9 | Blocked card verdict (MSFT) | Final Status `BLOCKED`; `BLOCKED — This contract's expiry did not match its other saved details, so it cannot be quoted, tracked or ordered. Run a new scan.`; `Contract blocked` | header badge `BLOCKED`, Final status `BLOCKED`, above Blocked `This contract's expiry did not match …` (same sentence) | fixed (#1105) | yes (`BLOCKED` on both; desktop also keeps its header badge `PASS`) | conflict | resolved by #1105 (Kenneth 2026-12-24 / 2026-12-25) |
| 10 | Blocked contract identity (MSFT) | `$450 Call`, `Expires 15 January 2027`, `$450`, `2027-01-15`, `Call`, `MSFT\|450\|2027-01-15\|C` | Contract `—`, Strike `—`, Right `—`, Expiry `—` | state | no: the server removes them from the phone card | conflict, origins | L (Kenneth 2026-12-24: stay hidden on phone) |
| 11 | Blocked card contract confidence (MSFT) | `Contract Qualification` `—` | "Contract confidence" `—` | fixed (#1105) | yes | conflict | resolved by #1105 (Kenneth 2026-12-24 / 2026-12-25) |
| 12 | Unverified marker | banner `Unverified scan — saved before contracts were checked` (steps 4-7) and on the card `UNVERIFIED — This scan was saved before contracts were checked, so its contracts cannot be verified. Run a new scan to trade.` | banner `Unverified scan — saved before contracts were checked` above the "Paper order" box; the same server sentence inside the box | fixed (#1105) | yes | unchecked, "an unchecked scan: the desktop banner says so on step 7" | resolved by #1105 (Kenneth 2026-12-24 / 2026-12-25) |
| 13 | Scan time | no scan time on the card | `Scan-time figures from <local time> - not a live quote.` | absent (desktop) | n/a | later day | L |
| 14 | Stored reward/risk | no field prints the stored `rrRatio` (the card's R:R figures are computed in the browser on other bases) | Reward/risk `1.61` | absent (desktop) | n/a | call (phone side; the desktop absence is from reading the code, no test) | L |
| 15 | Company name on job and scheduled cards | `United Parcel Service` (the desktop card is the desktop's own result) | manual card shows `United Parcel Service`; job and scheduled cards show no company line (`company` is null) | absent | no: the saved copy that job and scheduled runs write keeps no free text | origins; backend `test_job_and_scheduled_cards_equal_the_manual_card` (`ORIGIN_ONLY = ("company",)`) (phone side; the desktop value is from reading the code, no test) | L; found while building #1092 |
| 16 | Alternative contracts | a table, `Alternative contracts (N)` | a count only, "Alternatives" `N` | absent (phone detail) | not compared: the fixture has none | none | see "Not compared" |
| 17 | Days to earnings on a later day | Step 7 ages the number by the days since the scan and prints it in its earnings sentence (`lib/earningsGate.ts` `earningsGateFor`; a sentence appears only inside an earnings window) | "Days to earnings" prints the stored scan-day number | number (outside the six fields) | no, on any day after the scan | none here: read from the code, Step 7 is not rendered | L (Kenneth 2026-10-03, F4) |

`ORIGIN_ONLY` holds one key, `company` (row 15).

## Number disagreements

**None on strike, side, expiry, DTE at scan, premium or score for values the producer writes.** Two things are close to one:

1. **Mid rounding (latent, row 2).** `mid.toFixed(2)` on the desktop, the stored number on the phone. No current writer produces a mid with more than 2 decimals.
2. **Days to earnings on a later day (row 17).** Outside the six fields, and by design on the desktop.

Blocked-card dashes and contract score (row 10) are differences of state, not two different numbers for one field. Rows 9, 11 and 12 were resolved in `#1105`.

## Not compared

| Left out | Gate still open |
|---|---|
| Spreads and legs | 12 (mobile parity) |
| Alternative contracts (the fixture has none) | 12 |
| The Step 7 page: live quotes, Step 6 picks, earnings ageing, order and arm actions. The parity test renders `TradeCard` and `UnverifiedScanNotice` only, so this is **not** page-level parity (the desktop refusals are covered by the #936 desktop-block tests) | 12 |
| Compact rows of the phone's run lists | 12 |
| Stock (not options) cards | 12 |
| Real devices, browsers, old clients | 12 |
| Layout, visual and accessibility checks | 17 (visual) |

No screenshots: nothing on screen changed.

## Plan corrections found while building

- The plan's sabotage "`_rule_trigger` patched to 11 → T1-7a red (73)" is wrong arithmetic: 11 gives 71.8, which rounds to 72 and stays green. 15 gives 72.6, so 73, and turns `test_ups_classic_saved_score_round_trip` red.
- The plan expects `DETAIL_FIELDS` gaining `mid` (and `blank_primary` losing its reason) to turn T2-3 red. It cannot: the Jest tests render the golden and never call the backend. Those mutations turn the backend tests (`test_display_parity.py`) red.

## Questions for Kenneth

1. **Blocked contract name on the phone.** **Answered (Kenneth, 2026-12-24):** **no**, stay hidden on the phone (the server removes strike, expiry and call/put from the blocked slot).
2. **Blocked card verdict on the phone.** **Answered (Kenneth, 2026-12-24) and implemented in `#1105`:** phone header badge and `Final status` show `BLOCKED` (reject tone) and `Contract confidence` shows `—`.
3. **Unverified scan on the phone.** **Answered (Kenneth, 2026-12-24) and implemented in `#1105`:** `parseCard` reads `identity_unverified: true` and `TradeCardScreen` renders `Unverified scan — saved before contracts were checked` above the `Paper order` box.
4. **Top status badge on the two screens.** **Answered (Kenneth, 2026-12-25, `#1105` Option A):** phone header badge stays `finalStatus` (`CAUTION` on BRK.B, `BLOCKED` on MSFT) so it always agrees with `Final status` and never hides a block.
