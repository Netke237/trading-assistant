# ALERTS-GET-SUSTAIN: `GET /api/alerts` honours `positionSustainMinutes`

## Defect

`routers/alerts.py` `get_alerts` calls `generate_alerts(db, current_prices, option_prices)`
with no `sustain_minutes` (so 0) and commits. The monitor
(`services/portfolio_alert_monitor.py`) passes `alert_delivery.positionSustainMinutes`.
With a sustain delay set, a read records a momentary touch the monitor ignores:

- a `position_alert_history` row (`source="backend"`), which feeds the episode start
  used by the Portfolio flags, the History view, notification texts and the daily summary;
- `portfolio_positions.target_first_hit_at` for `TP_HIT`: written once, never overwritten;
- an `alert_fired` audit-log line;
- the alert itself on the Dashboard "Latest Alert" rail (and the phone app of #719).

## Decision: the GET applies the configured sustain. It keeps writing.

Rejected: "the GET writes nothing, the monitor owns all writes". Evidence:

1. With `masterEnabled: false` the monitor returns before position checks
   (`_run_once`), so it writes no history and runs no sustain clocks. A read-only GET
   would then leave no backend audit trail (`position_alert_log.py` promises one
   regardless of `masterEnabled`) and, with sustain > 0, no clock would ever start, so
   the rail would never show a price or premium stop.
2. `add837d6` deliberately made the GET commit these rows, with a regression test.
3. The GET also clears the clock of a muted type; the monitor does that too, but not
   while master is off.

Dependants checked: Dashboard rail (`@contextRail/dashboard/page.tsx`, the only desktop
consumer of the GET), the PWA `alerts` part (#719, same endpoint), premium stop (the GET
is why it reaches the rail: unchanged, now after the delay), mute handling (`_muted` is
independent of sustain: unchanged), sustain clocks (see 3 and 4 below),
`/alerts/episodes` and `/alerts/history` (read-only).

## Changes

1. `services/alert_generator.py`: `sustain_settings(delivery_cfg) -> (sustain_minutes,
   max_gap_minutes)`. `sustain_minutes` is the monitor's expression
   `int(delivery_cfg.get('positionSustainMinutes', 0))`;
   `max_gap_minutes = max(sustain_minutes, 3 * check interval in minutes)`, the check
   interval read as the monitor reads it (`max(15, checkIntervalSeconds)`, default 60).
2. Monitor and `get_alerts` both call it and pass both values to `generate_alerts`. The
   GET reads the block with `alert_episodes.load_delivery_config()` (same
   `settings.yaml` block). A GET is then one more "check" of the same clock.
3. **Bounded clocks** (plan audit round 1, F1/F2). Next to each pending-since entry
   `alert_state[TYPE]`, store `alert_state['TYPE:seen']`, the last check that saw the
   condition true. A check that finds the condition true restarts the clock when
   `now - seen > max_gap_minutes`. So a clock left by an old read, a quote outage, a
   restart or an earlier sustain setting cannot turn one later touch into a fire.
   Recovery and muting drop both keys. A clock with no `:seen` entry (written before
   this change) is trusted as today; only the monitor ever wrote those. JSON column, no
   migration, no other reader.
4. `PREMIUM_STOP`: no usable option quote (`None` or `<= 0`) leaves the clock untouched
   (today it is popped), like the three price branches. Needed because the GET now
   shares the clock: a failed quote on a read must not erase the monitor's clock. The
   monitor changes the same way; change 3 bounds it (an outage longer than
   `max_gap_minutes` restarts the clock). No effect at sustain 0.
5. `generate_alerts`: the position query uses `populate_existing=True`. Both callers
   load the same rows into the same session *before* a slow quote fetch, so without it
   `alert_state` is computed from the pre-fetch copy and can overwrite a clock the other
   writer set or cleared in the meantime. This narrows the window to the generation
   loop; it is not a lock.
6. **Master off.** Reads must not be the only checks: with bounded clocks, a desktop
   that reads once per page load would never see a sustained stop. When
   `masterEnabled` is false **and** sustain > 0, the monitor still samples the clocks:
   `generate_alerts(..., record=False)` (no history row, no target stamp, no audit-log
   line), commit, discard the alerts; nothing is dispatched or broadcast. With sustain
   0 the early return is unchanged and no quote is fetched.

Not changed: schema, settings, `AlertItem`, frontend, history dedup, notification path.
No stored data is rewritten.

## Behaviour after the change

- sustain 0 (the default and the live setting): identical to today.
- sustain > 0: the GET returns, records and stamps price/premium alerts only once the
  condition has been seen true across checks spanning the delay. `TIME_STOP` is
  unaffected.
- sustain > 0, monitor too: a condition must be re-seen within `max_gap_minutes`, so
  after a longer gap (outage, restart) the delay starts again.
- sustain > 0, master off: the monitor fetches quotes for open positions each interval
  to keep the clocks; reads show and record sustained alerts as before.

## Out of scope (follow-up)

The browser engine (`frontend/lib/alertEngine.ts`) has no sustain delay and POSTs
`/api/alerts/notify`, which records history, stamps the target and notifies. With the
desktop open, a momentary touch can still be recorded through that path.

## Tests (non-zero sustain, through the real endpoint with a temporary settings file)

- first touch: no alert, no history row, no `target_first_hit_at`, clock started;
- elapsed clock: alert, history row, stamp;
- observed recovery clears the clock;
- premium clock survives a missing and a zero option quote, then fires;
- a clock changed by another session after the rows were loaded is respected;
- stale clock (a start long ago, long unseen): one touch restarts it, no fire; a gap
  within the bound keeps it; a clock from a long quote outage does not fire;
- master off with sustain > 0: the monitor writes clocks and nothing else; with
  sustain 0 it fetches nothing;
- monitor and GET pass the same configured value;
- existing GET tests isolated from the developer's `settings.yaml`.

Each change is mutation-checked.
