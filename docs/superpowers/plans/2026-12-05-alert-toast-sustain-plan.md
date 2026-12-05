# ALERT-TOAST-SUSTAIN: desktop pop-up and sound wait for `positionSustainMinutes`

Stacked on ALERT-NOTIFY-SUSTAIN (PR #779) and ALERTS-GET-SUSTAIN (PR #777).
Kenneth approved in chat, 2026-12-05: the backend decides; show the pop-up only
once it accepts; if it cannot be reached or errors, show it anyway, labelled
"not confirmed by the server".

## Scope

`frontend/lib/alertStore.ts` only (plus tests). No backend, schema, persisted
shape or `alertEngine.ts` change.

## Rule

A call to `addToast` is **held** when all are true:

- `config.positionSustainMinutes > 0`;
- the type is `TP_HIT`, `STOP_REACHED`, `STRUCTURAL_STOP_BREACHED` or `PREMIUM_STOP`;
- the call would surface something: no un-acknowledged row for the key, or a new
  episode / daily reminder; and the key is not suppressed by an acknowledgement
  (a new episode / reminder lifts suppression, as today).

Everything else keeps today's path unchanged, including delay 0 and the silent
in-place refresh of a row already on screen.

A held call holds only the surfacing (new row, un-dismiss, `firedAt` restart,
lifting suppression, `lastSurfacedAt`, beep). At once, as today:

- an existing un-acknowledged row gets the new `kind` and `reason` (current price);
- an existing episode record **still inside the episode gap** gets
  `lastSeenAt = now`. A lapsed or missing record is not written, so it is still
  a new episode when accepted.

It POSTs `/api/alerts/notify` (no `dedupWindowMinutes` throttle, which would
otherwise hide an alert; at most one request in flight per key; 10 s timeout).
Only `{sent}` with no `reason` is an acceptance (`routers/alerts.py`).

| Outcome | Effect |
|---|---|
| `reason: "not_sustained"` | nothing more; the next scan asks again |
| accepted (ok reply, no `reason`) | surface now (episode, row, suppression, beep) from the state at reply time; stamp `firedAlerts` |
| anything else: other `reason` (e.g. `position_not_found`), non-ok, network error, timeout, unreadable body | surface the same way, reason suffixed " (not confirmed by the server)"; stamp `firedAlerts` |

In-place refreshes keep the suffix. The suffix is never sent to the backend.

## Known limits

- Backend reachable but its monitor has no clock (monitor not running, no quote,
  looser stale browser premium threshold): the server answers `not_sustained`
  and no pop-up appears. That is "the backend decides".
- The delay value is the browser's synced copy of the server setting. A browser
  that has never synced it treats it as 0 until the first sync.
- With a delay set, the pop-up's time is when it was accepted, not first touch.

## Tests (`frontend/lib/__tests__/alertStoreSustain.test.ts`)

Delay > 0: refused → no row, no sound, asks again; accepted → one row, one
sound; failure / non-ok / timeout / `position_not_found` → labelled row; a refused
reminder shows the new price; refusals longer than the episode gap keep `firedAt`; one request in flight;
acknowledged stays silent; daily reminder waits; delay 0 and `TIME_STOP`
immediate. The PR #779 tests keep passing at delay 0.
