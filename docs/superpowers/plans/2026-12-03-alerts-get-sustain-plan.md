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

## Decision

**The GET applies the configured sustain delay, using the monitor's clocks, and never
starts or resets a clock.** The monitor stays the only clock owner. The GET keeps
recording what it returns.

Rejected, with the reason:

- *The GET writes nothing at all.* `add837d6` made the GET commit its history rows on
  purpose (regression test), and with `masterEnabled: false` the monitor returns before
  position checks, so no backend audit trail would be left
  (`position_alert_log.py` promises one regardless of `masterEnabled`).
- *The GET shares the clocks (starts and resets them).* Plan rounds 1 and 2: a clock a
  read started, or kept alive, can later make the monitor notify on a single touch;
  bounding clock age to stop that changes the monitor and can drop a breached stop from
  the daily summary. A read must not be able to change what the monitor sends.

Dependants checked: Dashboard rail (the only desktop consumer of the GET), the PWA
`alerts` part (#719, same endpoint), premium stop (still reaches the rail, now after the
delay), mute handling (below), sustain clocks (below), `/alerts/episodes` and
`/alerts/history` (read-only).

## Changes

1. `services/alert_generator.py`: `position_sustain_minutes(delivery_cfg) -> int`
   (`int(delivery_cfg.get('positionSustainMinutes', 0))`, the monitor's expression),
   used by the monitor and by `get_alerts`. The GET reads the block with
   `alert_episodes.load_delivery_config()` (same `settings.yaml` block).
2. `generate_alerts(..., advance_clocks=True)`. The GET passes `False`: with a delay set,
   a price or premium condition fires only if it is true now **and** a stored clock for
   it is at least the delay old. A missing, younger or unreadable clock does not fire.
   Nothing is started, reset or removed by that evaluation. With delay 0 the flag has no
   effect. Muting still drops the muted type's clock in both modes, as today.
3. With `advance_clocks=False` the position query uses `populate_existing=True`:
   `get_alerts` loads the rows before the slow quote fetch, and a clock the monitor
   cleared during that fetch must not be read from the stale copy. The monitor's call is
   unchanged.
4. **Delivery off with a delay set.** Without this, nothing maintains clocks while
   `masterEnabled` is false and the GET would never show a price or premium stop. In
   that case only (`masterEnabled` false and delay > 0), before its early return the
   monitor runs `generate_alerts(..., record=False)` and commits: clocks advance and
   reset as with delivery on; no history row, no target stamp, no audit-log line; the
   alerts are discarded, nothing is dispatched or broadcast. With delay 0 the early
   return is unchanged and no quote is fetched. A failure is logged and swallowed.

Not changed: schema, settings, `AlertItem`, frontend, history dedup, notification path,
the monitor with delivery on. No stored data is rewritten.

## Behaviour after the change

- Delay 0 (the default and the live setting): identical to today.
- Delay > 0: the GET returns, records and stamps price/premium alerts only for
  conditions the monitor has been tracking for the delay. `TIME_STOP` is unaffected.
  A read cannot change when or whether the monitor notifies.
- Delay > 0, delivery off: the monitor fetches quotes for open positions each interval.
- A GET and the monitor read quotes at different moments, so for a condition at the
  threshold one may report it and the other not.

## Out of scope (follow-ups)

- The browser engine (`frontend/lib/alertEngine.ts`) has no sustain delay and POSTs
  `/api/alerts/notify`, which records history, stamps the target and notifies.
- The monitor's stock-price clocks survive restarts and quote outages, so one later
  touch can fire. Existing behaviour, unchanged here.

## Tests (non-zero delay, through the real endpoint with a temporary settings file)

- momentary touch, no clock: no alert, no history row, no stamp, `alert_state` unchanged;
- young clock: nothing; elapsed clock: alert, history row, stamp, clock unchanged;
- price recovered with an old clock: nothing, clock left for the monitor;
- missing option quote leaves the premium clock;
- muted type drops its clock; delay 0 fires at once;
- a clock changed by another session after the rows were loaded is respected;
- monitor and GET pass the same configured value;
- delivery off with delay > 0: the monitor writes clocks and nothing else, notifies
  nothing, and a following GET reports the sustained alert; with delay 0 no quote is
  fetched;
- existing GET tests isolated from the developer's `settings.yaml`.

Each change is mutation-checked.
