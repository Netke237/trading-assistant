# Valuation lines — how they are made and how they are drawn

One page, from the **Valuation** button to the three stepped levels and the trailing-P/E
pane on the chart. The formulas, the rejected designs and the two defects that shaped
them are in [`VALUATION-BANDS.md`](VALUATION-BANDS.md); this file is only the pipeline.

```
Toolbar Valuation ─► App flag ─► GET /api/chart?valuation_bands=true
                                        │
                     SEC EDGAR EPS + yfinance splits
                                        │
                     analytics/valuation_bands.compute()   (pure)
                                        │
                     ValuationBandsSeries  ──►  PriceChart
                                        │
                    3 × LineSeries (WithSteps, price pane) + P/E pane
```

## 1. The switch

- `App.tsx:78` — persisted state `marketlab.valuationBands`.
- `App.tsx:183` — `valuationAvailable` is false on intraday (`5m 15m 30m 60m`): a trailing
  P/E over a day of bars is not a reading, so the toggle is inert there and takes effect
  again on daily or coarser. The effective flag is `showValuationBands && valuationAvailable`.
- The flag travels as `valuationBands` (`api/client.ts:107`) and becomes the query parameter
  `valuation_bands=true` (`api/routes_chart.py:45`). **Single instrument only** — compare mode
  goes through `/api/compare`, which carries no bands.

## 2. What the server assembles

`ChartService.build(include_valuation_bands=…)` calls
`chart_service.py::_valuation_bands_payload(ticker, full, visible)` when both frames exist.
It collects four things and hands them to the pure engine:

| Input | Source | Note |
|---|---|---|
| EPS history | `data/edgar.eps_history` — XBRL `companyconcept`, `EarningsPerShareDiluted` then `…Basic` | no API key; disk-cached `ttl_hours: 168` (EPS moves once a quarter); a ticker EDGAR does not serve has no CIK → payload with a `note`, nothing drawn |
| Splits | `data/edgar.split_history` (yfinance) | a failure returns `[]`: the bands then run on the as-reported basis, which is wrong across a split but never breaks the chart |
| Prices | **every** close of the full cached series | the whole history travels so the sample can be extended backwards |
| Window | `full` + `visible` | `draw_from = sample_from =` the visible window's first bar |

## 3. The EPS step

`analytics/valuation_bands.build_step`:

1. each reported **quarter** is restated onto today's share basis (divided by every split
   whose ex-date is later than its own `period_end`) **before** four are summed — summing
   first and adjusting the total is ~5× wrong across a split;
2. the four most recent quarters are summed; a window whose ends span more than 370 days is
   skipped (a quarter went missing);
3. the step's timestamp is the **first filing** that made the period knowable — XBRL repeats
   a period as a comparative, so the latest filing would date an old quarter to a new 10-K;
4. a filer that reports only annually falls back to the 10-K figures.

A bar reads `value_at(step, bar_date)` — a forward fill, never a look-ahead.

## 4. The reference and the band

`analytics/valuation_bands.compute`, per bar `t`:

- `P/E(t) = close(t) / EPS_ttm(t)`; the bar is a **reading** only if `EPS_ttm > 0` **and**
  `P/E ≤ multiple_cap`. Everything else emits nothing — a gap, never a zero.
- `multiple_cap = max_multiple_factor (6) × median multiple of the same window`, resolved in
  two passes (the first median includes the bars it is about to exclude). `0` switches the
  cap off.
- The sample is the window's readings, walked backwards only as far as `min_bars` (40) when
  the window is too thin to carry a statistic (a 1Y monthly view is twelve bars).
- In log space: `reference = exp(median ln(P/E))`, after `trim` (5 %) is dropped from each
  tail — exactly the median multiple — and `σ = IQR(ln P/E) ÷ 1.349`.
- `fair = reference × EPS_ttm(t)`, `cheap/rich = reference × exp(∓ k·σ) × EPS_ttm(t)`,
  `k = 1`, and `pe = P/E(t)`.

Only bars at or after `draw_from` are emitted, so a deep cache does not drag the axis back
years. The payload also carries `sigma`, `sample_start/end`, `priced_bars`, `drawn_bars`,
`multiple_cap`, `excluded_bars`, `latest_reading_date`, `current`, `no_reading_reason`,
`splits` and `note`; a newest report older than `max_eps_stale_days` prefixes the note. The
model is `ValuationBandsSeries` (`models.py:562`, points are `{t, v}` epoch/price), mirrored
in `frontend/src/types.ts`.

## 5. How it reaches the pixels

`frontend/src/components/PriceChart.tsx`:

- **The P/E pane is created with the chart** (`:649`): `chart.addPane()` then a neutral
  `LineSeries` (`palette.valPe`) in it, added after the oscillators. Because
  `paneSignature` (`:307`) includes `showValuationBands`, toggling the button rebuilds the
  chart — that is how a pane appears and disappears.
- **The three levels are created on render** (`:1514`, helper `valuationBandLine` at
  `:2299`): `LineSeries` on **pane 0** with `lineType: WithSteps`, `lineWidth: 2`,
  `lastValueVisible: true`, no price line, no crosshair marker. The stepped line type is
  load-bearing: `multiple × EPS` is a staircase, and without it the library ramps the level
  diagonally across one bar, which reads as a drifting band instead of a level that moved
  when earnings landed.
- `setData` runs on every render, `applyOptions({color})` follows a theme change, and a
  `null`/empty payload **removes** the series — an instrument with no EPS history simply
  drops its lines instead of drawing at zero.
- Colours come from `lib/theme.ts` (`valCheap/valFair/valRich/valPe`): green below the cheap
  level, blue at Fair, red above Rich, with darker equivalents in the light theme. The P/E
  pane is a neutral ink that reads on both.
- `lastValueVisible` prints each level on the price axis, so the three values are readable
  without a hover (the reference tool's behaviour). The footer row starting **VAL** prints
  reference / Cheap / Rich multiples, the band factor per `kσ`, the sample and `EPS(TTM)`,
  or `no reading since <date>` in warning colour when the staircase stops before the newest
  candle (`:1083`).

## 6. What the lines never claim

They are a **display convention**: one reference multiple measured over the window on screen
and then applied to every bar, so a 2022 level carries information from 2026 multiples. Not
a backtest, not intrinsic value, not a price target — and a bar without a meaningful
trailing P/E is absent rather than drawn at zero.
