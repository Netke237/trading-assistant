# P01 #936 phone slice: blocked trade card screenshots

Evidence for PR #969 (the phone slice merged into the integration branch as PR #1058).

- `blocked-card-top.jpg`: the phone trade card with a blocked contract slot. The Paper order box shows the server's refusal sentence. The Contract section shows the "Blocked" line.
- `blocked-card-contract.jpg`: the same card scrolled. Days to expiry and Mid keep their scan-time values. Strike, call/put, expiry, the Greeks and the entry figures are blank.

How they were made (2026-12-23, synthetic data only, no real account or scan):

- Frontend: `integration/trend-validation-875` at `cd307a1a`, `next dev` on port 3007, 375x812 phone viewport, route `#/scan/manual/options/20261202-ab12cd34/AAPL`.
- Backend: a throwaway local server that answered three requests: session ok, the card and the order check. The card is a synthetic AAPL 195C single call blanked by the real `backend/app/services/linked_reads.blank_primary(card, ("expiry",))`. The order check is `state: blocked` with that sentence.

Known defect visible in the two shots above: the "Blocked" label wraps one or two letters per line beside the long sentence on a 375 px screen.

Fixed by PHONE-BLOCKED-LABEL (display only; the server's sentence, the order path and saved data are unchanged):

- `blocked-label-before.jpg`: the Contract section at 375x812 before the fix, label squeezed to "Bl / oc / ke / d".
- `blocked-label-after.jpg`: the same card after the fix. "Blocked" stays on one line; the sentence wraps beside it. The short rows (Strike, Days to expiry, Mid and the rest) look as before.
- Made the same way as above (synthetic AAPL card blanked by `blank_primary(card, ("expiry",))`, local fake server, `MOBILE_API_BASE_URL` set on the `next dev` process).
