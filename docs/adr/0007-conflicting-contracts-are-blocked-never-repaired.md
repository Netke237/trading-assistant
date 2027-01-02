---
status: accepted
---

# Conflicting option contracts are blocked and explained, never repaired

The scan producer used to smooth an option-chain row into a clean-looking contract before anything checked it: the right came from the scan direction instead of the row, the strike was rounded, a missing expiry became a placeholder. A row that contradicted itself or the scan (for example a put row on a bullish scan) therefore reached the desktop and the phone as a normal, orderable contract whose figures belonged to a different contract. Kenneth decided (2026-12-18, refined 2026-12-22 on #936) that such a **conflicting contract**, and an **unverified contract** that can no longer be checked, stays visible with its price, days to expiry and a plain reason, but is refused for quote, tracking, ordering, Step 7 / basket and auto-trader arming, on the desktop and the phone alike. The app never guesses which part is wrong.

## Considered Options

- **Repair the contract** (trust the scan direction, round the strike, infer a missing expiry from DTE) — rejected: the app cannot know which field is wrong, and a guess turns bad provider data into a confident order with mismatched figures.
- **Block on the phone only, leave the desktop as it was** — considered and rejected by Kenneth once the conflict was explained: both screens handle it the same way.
- **Hide the blocked contract completely** — rejected: the slot, its figures and its reason stay as evidence; only the disputed name and expiry are hidden, and the rejected value is never shown.
- **A delete button, or a "rescan this stock" shortcut on a blocked card** — not now: blocked contracts age out as newer scans replace saved reports, and the fix is a fresh scan (or the user's own manual entry, which is unchanged). Revisit the shortcut only if blocked contracts prove frequent.

## Consequences

- Exits, closing, cancelling, emergency controls and the risk monitor are never blocked; existing positions and already-armed strategies are left alone (armed ones are listed for review).
- Runs saved before the check read as unverified; new runs carry a "checked" stamp inside the saved result. No table change, no rewrite of old data.
- The conflict message names which part disagreed (strike, expiry, call/put or symbol), never the bad value.
- On the phone the block is enforced by the server. On the desktop it is enforced in the screens until a separate desktop login and per-order authorization redesign (on hold) lets the server prove which scan an order came from.

## Amendment 2026-12-23 (desktop)

On the desktop screens a blocked contract keeps showing its name, strike, call/put and expiry as the scan saved them, next to the BLOCKED reason (Kenneth on #936: "even is blocked still show its name and strike etc."). It stays refused exactly as above. The phone still hides them; whether the two screens should match is #937's question.
