# Valuation bands (Charts)

Three price levels drawn over the candles from a company's **own trailing
earnings**, plus a pane with the trailing P/E. Turned on by the **Valuation**
button; single instrument only (like Bollinger, the polynomial channel and the
Range module — a ratio belongs to one series).

    Fair  = reference_multiple × EPS_ttm(t)
    Cheap = reference_multiple × exp(−k·σ) × EPS_ttm(t)
    Rich  = reference_multiple × exp(+k·σ) × EPS_ttm(t)

`reference_multiple` is the **median** (or mean) of the trailing P/E over the sample
described in §0, after `trim` is dropped from each tail; `σ` is a **robust scale of
ln(P/E)** — the interquartile range divided by 1.349, i.e. a standard deviation
estimated from the middle half of the sample — and `k` is the band half-width in
sigmas. The band is therefore **multiplicative**: `k·σ` is a *factor*, not a
multiple. The shape is the one used by the public *TrendSpider — Valuation Bands*
indicator; the settings are what we can defend, not a reproduction of theirs (their
model is not public, and the exact multiples in any given screenshot are not
reproducible).

### Why the band is a factor and not a ±multiple (the 2026-12-10 defect)

A trailing P/E is a ratio, and as earnings approach zero from above the ratio runs
away: AMZN's trailing diluted EPS was **$0.008** at the 2022-10-28 filing, which on
a $130 price is a **16,000×** P/E. Arithmetically right, no information.

The first implementation measured an ordinary standard deviation on the raw
multiple and drew `Fair ∓ k·σ`. On AMZN that produced **σ = 644×** — so the band
came out **0× / 92.5× / 736.5×**, i.e. a red "rich" line at **$9,110.66** on a $252
stock and a green "cheap" line at **zero** ($0.00, floored to avoid a negative
price). Reported by the user, reproduced exactly (`736.512572190343 × 12.37 =
9110.66`).

Two changes, both measured:

- **Log space.** The statistic is computed on `ln(P/E)`: the median is
  equivariant (so the printed median is still the median multiple), the `mean`
  becomes the geometric mean — the defensible centre for a ratio — and the band
  becomes `reference × exp(∓kσ)`. A multiple can then never go to zero and the
  rich line can never run to hundreds of times the reference.
- **A robust scale.** `σ` is the interquartile range of `ln(P/E)` over 1.349,
  which the middle half of the sample sets and a handful of near-zero-EPS bars
  cannot. (A trimmed standard deviation was the alternative; the IQR needs no
  trimming decision of its own and is the standard normal-consistent estimate.)

Where the naive form already worked, the robust form costs almost nothing — AAPL on
its full daily cache: additive `12.3 / 19.7 / 27.1`, log `12.3 / 19.7 / 31.7`;
JPM `9.9 / 12.3 / 14.7` vs `10.2 / 12.3 / 14.9`. The change is not a
reinterpretation of normal names, it is a repair of pathological ones.

Screenshots: `docs/valuation-bands-amzn-1y.png` (bands hugging the price),
`docs/valuation-bands-amzn-5y.png`.

### The second defect: a P/E is only a reading while the earnings are real

Reported next on **HIMS** (2026-12-10, same day): the bands sat far below the price
and plunged toward zero. HIMS' trailing diluted EPS went `+0.75` (to 2025-11) →
`+0.03` (2026-05) → `-0.54` (2026-08) → `-0.85` (2026-11) on a $14-38 price, i.e.
**62 of the 165 bars in its 1Y window carried a P/E of 484-1,276×** — the same
degeneracy as AMZN's $0.008, but this time more than a third of the sample. σ came
to 2.45 in ln(P/E), the reference to 43×, the band to **3.7× / 43× / 500×**, and
because the newest bars have a *negative* EPS the staircase stopped in August while
the price continued — with nothing on screen saying so.

The log-space band bounded the damage but could not remove it: a sample where a
third of the bars are non-readings has no meaningful centre. So the ratio gets a
**gate**, not a correction:

> A bar carries a valuation reading only if its trailing EPS is positive **and** its
> trailing P/E is at most `max_multiple_factor` × (the median multiple of the
> sample). Everything else is **absent** — no band, no P/E point — the same rule a
> loss year already followed. `excluded_bars`, `latest_reading_date` and `current`
> are published, `no_reading_reason` names the reason for the newest bar, and the
> legend prints `no reading since <date>` in warning colour when the staircase stops
> before the last candle.

**The cap is relative, not absolute, and that is the point.** A fixed threshold was
tried first (100×, the usual "n.m." screen cut) and it censors names that are simply
expensive: ServiceNow's 5Y daily sample lost **754 genuine readings** above 100×
(GAAP EPS is small against a $400-900 price), while HIMS' 484× slipped through
anyway on the way to 1,276×. Six times the company's own median resolves both:
HIMS' cap lands at ~211× (its exploded bars go), ServiceNow's at ~744× (nothing
goes). The median tolerates up to half the sample being contaminated, and the
resolution runs two passes because the first median includes the bars it is about
to exclude. Measured on the same windows: HIMS 1Y drops 62 bars and reads
`26.4 / 35.1 / 46.7×`, AMZN 5Y drops 198 and reads `30.1 / 48.7 / 78.7×`, ServiceNow,
NVIDIA and AAPL drop nothing.

### When it looks wrong — the five-minute check

Look at the legend first. It prints the sample (`sampled A → B (N readings)`), the
denominator (`EPS(TTM) x (date)`), and `no reading since …` in amber when the newest
bar is not a reading. Those three numbers explain every case seen so far:

| what you see | what it means |
|---|---|
| `EPS(TTM)` ≤ 0 | the company is losing money on a trailing basis: there is no P/E, and the bands are the history up to the last profitable quarter |
| `EPS(TTM)` a cent or two | the multiple is arithmetic, not valuation — the gate removes those bars, so the band will be much narrower than the raw P/E |
| `no reading since <date>` | the staircase is not today's valuation; the date is the last bar that was |
| `sampled` starts after the window start | the window was too thin to measure, or every earlier bar was a non-reading |

Then, in one command (it asks the running app for the exact payload the chart
draws and explains it):

```bash
cd /root/marketlab && ./.venv/bin/python scripts/valuation_check.py HIMS --eps --all-ranges
```

It prints the trailing-EPS step, the resolved cap, how many bars carry no reading,
the sample it measured and the band, and ends with `verdict: current` (exit 0) or
`NOT a current valuation` (exit 2) — so a watch can be `... || notify`. If the
numbers still look wrong, the honest answer is that the company has no meaningful
trailing P/E right now; the panel is designed to say that instead of drawing one.

## What it is, and what it is not

- It is a **reading of where the price sits against the company's own earnings
  history** — at what multiple of its trailing EPS the market is valuing it, versus
  the multiple it has usually paid.
- It is **not a price target** and **not intrinsic value**. If the market has
  valued a company generously for years, the model prints a high "Fair" whether
  or not that multiple returns. The panel says this on its face (footer + tooltip),
  the same way the Markets·Valuation panel says a low P/E on a bank is not a cheap
  bank.

## The conventions that decide the numbers

### 0. The sample is the window on screen; the line is drawn over the same window

`reference_multiple` and `σ` are measured over the **bars the chart is drawing**
(`sample_from` = the visible window's first bar), so a 5Y chart reports the
multiple of the last five years and a 1Y chart the last year. `priced_bars`,
`sample_start` and `sample_end` are published and printed in the legend, so the
reader can see which window produced the staircase.

**This was the second half of the same defect.** Until 2026-12-10 the reference was
measured over the *whole SQLite cache* — an invisible sample whose depth differs per
ticker and depends on when it was first fetched (AMZN 7,440 daily bars back to 1997,
AAPL 11,592). AMZN's tiny-earnings years carried 100-1,000× multiples, so a 5Y chart
of a period that traded at 20-40× printed a **92.6×** "fair" multiple. The doc had
gone on claiming "moving the window (5Y → 1Y) moves the reference" since 0.4.1, when
the `draw_from` fix (emit only the visible window) had quietly moved the statistic
onto the cache — the code and the sentence had disagreed for two months. Restoring
window sampling restores the documented behaviour.

**A thin window is extended backwards, and says so.** Twelve monthly bars cannot
carry a statistic, so when the window holds fewer than `min_bars` priced bars the
sample is walked back only as far as it needs (`sample_start` names the date it
reached) while the line is still drawn over the window alone. `draw_from` and
`sample_from` are separate arguments for exactly this case.


### 1. The reference is applied to every bar in the window too

One reference is computed and then applied to each bar of the window, so a bar in
2022 is drawn with a multiple measured partly on 2026 bars. That is what the
reference tool does and it is fine for a **display** — but it means the bands are
**not a backtest**, and no point-in-time signal may be read off them. This is why
the note and the tooltip say it on their face.

### 2. EPS is a step, keyed on the filing date, split-adjusted

- **A quarter is not a value, a trailing twelve months is.** `EPS_ttm(t)` is the
  sum of the four most recent single quarters, and `Q4` is usually *not* filed on
  its own (it is implied by the full year), so the TTM is rebuilt from the
  quarter chain — skipping any window whose four ends do not span about a year.
  When a filer reports only annually, the 10-K values carry the series.
- **Point-in-time, not as-restated.** An XBRL concept repeats a period as a
  *comparative* in every later filing (a 10-K carries the two prior years), so the
  **first** filing is when the number became knowable. Keying on the latest filing
  dates a 2023 quarter to a 2025 filing; measured on AMZN this resolved the
  trailing EPS for the bar at 2024-10 to the TTM ending **2023-06** (1.55) instead
  of 2024-06 — a series 15 months stale. Fixed by keying the dedupe on the reported
  **period** (`start`|`end`) and keeping the **earliest** filing. (A period is
  tagged twice — once with no `frame`, once as a comparative with one — so keying on
  `frame` also leaves both alive and the four-quarter chain counts a quarter
  twice.)
- **Split-adjusted.** EDGAR publishes EPS **as reported, in the share count of its
  own period**. A per-share figure reported before a split is divided by every
  split ratio whose ex-date is later — so an AMZN figure from 2015 is put on
  today's basis by dividing by the 20-for-1 of June 2022 (and the 1998/1999
  splits for older data). Skipping this is the classic way a long AMZN chart draws
  a band 20× too high on one side of the split. The split list used is in the
  payload (`splits`), so the assumption is visible rather than implicit.

## Data (both free)

| Piece | Source | Notes |
|---|---|---|
| EPS history | SEC EDGAR XBRL `companyconcept` (`EarningsPerShareDiluted`, falling back to `EarningsPerShareBasic`) | no key; ~40 KB per concept; CIK from EDGAR's published `company_tickers.json`. Cached on disk (`data/feeds/edgar_eps_<TICKER>.json`), TTL `ttl_hours` (a week — EPS changes once a quarter). SEC requires a descriptive `User-Agent`. |
| Splits | yfinance `Ticker.splits` | imported lazily inside `split_history`; a failure returns `[]` (the bands then run on the as-reported basis, which is wrong across a split but never crashes the chart). |

A ticker EDGAR does not serve (a foreign private issuer filing 20-F, an ETF) has no
CIK: the payload then says so in `note` and draws nothing, rather than inventing a
series.

## File map

- `marketlab/data/edgar.py` — CIK lookup, XBRL parse (`parse_reports`), TTM rebuild,
  split fetch, disk cache. Pure parsing is separated from network.
- `marketlab/analytics/valuation_bands.py` — the maths: `split_factor`,
  `adjust_reports`, `value_at`, `compute`. Pure functions over lists of tuples.
- `marketlab/services/chart_service.py::_valuation_bands_payload` — orchestration:
  fetch the history, split-adjust, compute, apply the staleness gate, build the
  model. Every failure degrades to a payload with the reason in `note`.
- `marketlab/models.py` — `ValuationBandsSeries`, `ValuationBandPoint`, `SplitRatio`;
  field on `ChartResponse`.
- `marketlab/api/routes_chart.py` — `?valuation_bands=true`.
- `frontend/src/components/PriceChart.tsx` — three stepped overlays on the price
  pane (`valuationBandLine`) + the trailing-P/E pane; `SingleContext` carries the
  refs and the flag.
- `frontend/src/components/Toolbar.tsx` — the **Valuation** toggle (its tooltip is
  the plain-language explanation of the calculation).
- `tests/test_valuation_bands.py` — offline: split adjustment, the TTM rebuild
  (including the comparative-not-restatement case and a gap), the band maths —
  the multiplicative band in log space, the IQR scale against a near-zero-EPS
  outlier, the sample window and its backwards extension, the relative cap against
  an always-expensive name, the loss-year gap and the `NOT CURRENT` payload.
- `scripts/valuation_check.py` — `TICKER [--range] [--all-ranges] [--eps]`: asks the
  running app for the payload and explains it; exit 2 when the band is not current.

## Parameters (`valuation_bands:` in `config/settings.yaml`)

`multiple` (`median`|`mean`) · `trim` · `k` · `min_bars` · `max_multiple_factor` ·
`ttl_hours` · `cache_dir` · `user_agent` · `max_eps_stale_days` · `sources`.

`max_multiple_factor` is the one to reach for when a band looks wrong for a name
that is genuinely expensive: raise it (or set `0` to switch the gate off and keep
the log-space maths alone). `k` widens or narrows the band; `trim` only matters for
`multiple: mean`.

## Edge cases handled

- **A loss year** (a negative trailing EPS, e.g. AMZN 2022, HIMS 2026): not a
  valuation reading, so those bars carry **no** band — absent, never a zero.
- **A vanished denominator** (trailing EPS a cent or two, so the P/E is above
  `max_multiple_factor` × the median multiple, e.g. HIMS' 484-1,276×): same
  treatment — no band, no P/E point, a gap. `excluded_bars` counts them and
  `multiple_cap` publishes the threshold that was applied.
- **A newest bar with no reading**: the bands still draw (the history is real) but
  the payload sets `current: false`, `latest_reading_date`, `no_reading_reason`, the
  note ends in `NOT CURRENT: …`, and the legend prints `no reading since <date>` in
  warning colour. The staircase is never presented as today's valuation.
- **A wide σ** can no longer push the lower multiple negative: the band is
  `reference × exp(∓kσ)`, so a multiple is always positive. `Cheap` is no longer
  floored — a floor was the symptom that the arithmetic was on the wrong scale.
- **A thin window** (fewer than `min_bars` priced bars, e.g. 1Y monthly) extends
  the *sample* backwards to reach `min_bars` and still draws only the window; the
  note names the dates the sample reached.
- **Too little history**: fewer than `min_bars` priced bars, or no EPS history at
  all → no bands, with the reason in `note`.
- **A stale series**: the newest report older than `max_eps_stale_days` → the bands
  are still drawn (the history is real) but the note says the reading may not
  reflect current earnings.
- **`min_bars` in tests**: the config parser floors it at 4; the engine trusts
  whatever it is given (so the unit tests can exercise the maths on a handful of
  bars).
