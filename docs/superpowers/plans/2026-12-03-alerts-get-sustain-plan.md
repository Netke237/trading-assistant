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

1. `services/alert_generator.py`: `position_sustain_minutes(delivery_cfg) -> int`
   (`int(delivery_cfg.get('positionSustainMinutes', 0))`, the monitor's expression).
2. Monitor and `get_alerts` both call it. The GET reads the block with
   `alert_episodes.load_delivery_config()` (same `settings.yaml` block) and passes the
   value to `generate_alerts`. A GET is then one more "check" of the same clock: it may
   start it, reset it on an observed recovery, or fire once it has elapsed.
3. `generate_alerts`, `PREMIUM_STOP`: no usable option quote (`None` or `<= 0`) leaves
   the clock untouched. Today it is popped. The three price branches already leave their
   clock alone without a quote. Needed because the GET now shares the clock: without
   this, a failed quote on a read (the phone polls every 30 s) would erase the monitor's
   premium-stop clock and postpone the stop alert. No effect at sustain 0.
4. `generate_alerts`: the position query uses `populate_existing=True`. Both callers
   load the same rows into the same session *before* a slow quote fetch, so without it
   `alert_state` is computed from the pre-fetch copy and can overwrite a clock the other
   writer set or cleared in the meantime. This narrows the window to the generation loop;
   it is not a lock.

Not changed: schema, settings, `AlertItem`, frontend, history dedup, notification path.
No stored data is rewritten.

## Behaviour after the change

- sustain 0 (the default and the live setting): identical to today.
- sustain > 0: the GET returns, records and stamps price/premium alerts only once the
  condition has been seen true across checks spanning the delay. `TIME_STOP` is
  unaffected.
- sustain > 0 with master off: reads are the only checks, so the clock is sampled only
  when something reads. Two touches further apart than the delay, with no read between,
  count as sustained. Today every touch fires immediately, so this is not worse. Such a
  clock can also let the monitor fire on its first true check after master is switched
  back on (it already can with a clock the monitor itself left behind).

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
- monitor and GET pass the same configured value;
- existing GET tests isolated from the developer's `settings.yaml`.

Each change is mutation-checked.
