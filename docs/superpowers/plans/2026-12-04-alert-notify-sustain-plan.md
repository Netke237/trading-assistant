# ALERT-NOTIFY-SUSTAIN: `POST /api/alerts/notify` honours `positionSustainMinutes`

Stacked on ALERTS-GET-SUSTAIN (PR #777, not merged): same rule, the monitor owns
the sustain clocks and no other path starts or resets one.

## Defect (confirmed by test)

`scanPortfolio` (`frontend/lib/alertEngine.ts`) fires on the first touch.
`alertStore.addToast` POSTs it to `/api/alerts/notify`, which writes a
`position_alert_history` row (`source="frontend"`), stamps the write-once
`target_first_hit_at` for `TP_HIT` and calls `notify_alert`. With a delay set,
none of this waits. `backend/tests/test_alert_notify_sustain.py`: 14 tests fail
on the unfixed code.

## Decision

**The server gates the POST on the monitor's stored clock.** With delay > 0, a
`TP_HIT` / `STOP_REACHED` / `STRUCTURAL_STOP_BREACHED` / `PREMIUM_STOP` POST is
accepted only if `alert_state[<type>]` is readable and at least the delay old.
Otherwise the reply is `{sent: false, reason: "not_sustained"}` and nothing is
written, stamped, notified or recorded in the notifier's episode state. The POST
never starts, resets or removes a clock. "True now" is the browser's own
observation (the reason it posts).

Rejected: a second sustain clock in the browser (resets on reload, differs per
tab, does not cover stale bundles, contradicts "the monitor owns the clocks").

## Changes

1. `services/alert_generator.py`: `SUSTAINED_ALERT_TYPES`, and
   `sustain_elapsed(pending_since, now, minutes) -> bool | None` (None = no
   readable clock), used by `_sustained` (behaviour unchanged) and the router.
2. `routers/alerts.py` `post_alert_notify`: after the open-position check and
   before any write, apply the gate, reading the delay as the GET does.
3. `frontend/lib/alertStore.ts`: on a `not_sustained` reply,
   - release this POST's `firedAlerts` throttle stamp (only if it is still the
     one this POST set), so the next 30 s scan asks again instead of after
     `dedupWindowMinutes`;
   - remember the key (in memory) so that acknowledging the toast during the
     delay does not stop the retries. Any other reply forgets it.

Not changed: `alertEngine.ts` (it answers "is the condition true now", which the
Portfolio badge, exit reason and action list also read), schema, settings,
persisted browser shape, the monitor, the GET.

## What depends on the POST

| Dependant | Effect with delay > 0 |
|---|---|
| notifier dedup / episode records | a dropped POST never reaches `notify_alert`; an accepted one is deduped with the monitor's send as before |
| history episode start, History view, daily summary | no row from a momentary touch |
| `target_first_hit_at` | stamped only by an accepted POST (or the monitor / GET) |
| mute | the browser never posts a muted type; for a position-muted type the monitor drops the clock, so a stale tab's POST is dropped too. A globally disabled type keeps its clock, so its row is still written |
| premium stop | judged on the server's threshold. If the browser's global `premiumStopPct` is looser than `risk_rules.yaml` (stale local setting), no clock exists and the browser-only breach is no longer recorded or notified. Per-position percentages are server data and agree |
| short-stock `:short` key | unchanged; the clock key is `PREMIUM_STOP` |
| `TIME_STOP`, `EVENT_RISK`, `REGIME_CHANGE` | no sustain clock, unchanged |
| delivery off | PR #777 keeps the clocks running, so the POST can still be accepted |

## Behaviour after the change

- Delay 0 (default and live setting): identical to today.
- Delay > 0: record and notification arrive after the delay plus up to one
  monitor interval (the clock starts at the monitor's first sighting).
- The in-app toast and its sound still appear on the first touch. They are
  browser-only; changing that is a separate product decision.
- If the monitor cannot evaluate (no running tick, no quote), the browser path
  records nothing either.
- Inherited, not changed: the monitor's stock-price clocks survive restarts and
  quote outages, and a clock lives until the next tick after a recovery.

## Tests

Backend (real endpoint, temporary settings file, delay 5): each gated type with
no clock / young clock / elapsed clock; another type's clock; unreadable clock;
delay 0; ungated types; unknown position; short stock; a monitor-started clock.
Existing notify-router tests are isolated from the developer's `settings.yaml`.
Frontend: released throttle and retry; acknowledged-during-delay retry; accepted
reply keeps the throttle; failed request keeps the throttle; a newer stamp is
not removed. Each change is mutation-checked.
