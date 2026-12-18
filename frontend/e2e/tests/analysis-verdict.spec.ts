/**
 * @smoke
 * The redesigned Analysis page (ANALYSIS-REDESIGN-P1, #900), rendered in a real
 * browser from a MOCKED backend. Jest covers each block in isolation with the
 * chart stubbed; this is the one run where the verdict block, the earnings and
 * quarterly-trend cards and the real chart's Valuation overlay sit on the same
 * page, and it leaves a full-page screenshot behind as evidence.
 *
 * Nothing here reaches a backend: `/api/analyze-stock` is fulfilled below and
 * candles / news come from the shared fixtures.
 */

import * as fs from 'fs';
import * as path from 'path';
import { test, expect } from '../fixtures';
import type { StockAnalysis, ValuationPoint } from '../../lib/api';

// Valuation readings are dated on real AAPL fixture bars, so the overlay has
// something to draw against the candles the chart shows.
const candles = JSON.parse(
  fs.readFileSync(path.join(process.cwd(), '..', 'backend', 'tests', 'fixtures', 'AAPL_candles.json'), 'utf-8'),
) as { time: string; close: number }[];

const points: ValuationPoint[] = candles.map((c) => ({
  day: c.time,
  cheap: +(c.close * 0.85).toFixed(2),
  fair: +(c.close * 0.97).toFixed(2),
  rich: +(c.close * 1.12).toFixed(2),
  pe: +(c.close / 6.4).toFixed(2),
}));
const firstDay = candles[0].time;
const lastDay = candles[candles.length - 1].time;

const quarter = (end: string | null, over: Record<string, unknown> = {}) => ({
  end, revenue: 90_000, revenue_growth_pct: 4.2, eps: 1.53, operating_margin_pct: 30.1,
  gross_margin_pct: 46.2, implied: false, ...over,
});

const ANALYSIS = {
  symbol: 'AAPL', company: 'Apple Inc.', price: 211.59, direction: 'Bullish', stock_score: 68,
  stock_status: 'CAUTION', is_index: false, strategy: null, backtest: null, confidence: null,
  confidence_text: null, sentiment: null, fundamentals: null, next_event_days: 13,
  next_event_label: 'Earnings', ema_trend: null, iv_rank: null, regime_by_horizon: {},
  sector: null, sector_rs: null, market_backdrop: { overall: 'PASS', direction: 'Bullish', vix: 14.2 },
  rules: [],
  gate_flags: [
    { gate: 'Earnings window', status: 'CAUTION', detail: 'Earnings fall inside the holding window.' },
    { gate: 'Trend', status: 'PASS', detail: 'Price is above its 200-day average.' },
  ],
  reward_risk: { available: true, reason: null, target_distance_pct: 8.4, stop_distance_pct: 3.1, ratio: 2.7 },
  earnings_detail: {
    date: '2025-05-15', days_away: 13, inside_window: true, confirmed: 'estimated',
    past_moves: { available: false, reason: 'Earnings-day moves are not collected yet.' },
  },
  quarterly_trend: {
    available: true, reason: null, note: 'EPS from EDGAR is GAAP and can mislead with one-off items.', eps_note: null,
    quarters: [
      quarter('2025-03-31'), quarter('2024-12-31'), quarter('2024-09-30', { implied: true }),
      quarter('2024-06-30', { eps: null }), // the gap: shown as a dash, never zero
      quarter('2024-03-31'), quarter('2023-12-31'), quarter('2023-09-30'), quarter('2023-06-30'),
    ],
  },
  valuation: {
    available: true, reason: null, reason_text: null, note: '', price_as_of: lastDay, eps_as_of: '2025-03-31',
    stale_eps: false, latest_ttm_eps: 6.4, non_raw_bars: 0, splits: [],
    percentile: { richer_than: 0.834, cheaper_than: 0.166, years: 14.6, first: '2010-10-01', last: lastDay, readings: 3500 },
    windows: [{
      years: 3, available: true, reason: null, window_start: firstDay, sample_start: firstDay, sample_end: lastDay,
      readings: points.length, excluded_bars: 0, multiple_cap: null, reference: 31.2, sigma: 4.1, k: 1,
      latest_reading_date: lastDay, current: true, no_reading_reason: null, points,
    }],
  },
  verdict: {
    outcome: 'Watch', direction: 'Bullish', horizon: 'Swing',
    setup: { lane: 'Setup', state: 'caution', outcome: 'Watch', lowers: false, stretched: null, reason: 'Scan status is CAUTION.' },
    valuation: { lane: 'Valuation', state: 'not_stretched', outcome: null, lowers: false, stretched: false, reason: null },
    timing: { lane: 'Timing', state: 'inside_window', outcome: 'Watch', lowers: true, stretched: null, reason: 'Earnings fall inside the holding window.' },
    reasons: ['Scan status is CAUTION', 'Earnings fall inside the holding window'],
    held_back: [{ gate: 'Earnings window', status: 'CAUTION', detail: 'Earnings fall inside the holding window.' }],
    entry_note: 'Wait for earnings, then re-check the setup.',
    maturity: { state: 'not_available', reason: 'Not measured by this backend yet.' },
    reversal_risk: { state: 'not_available', reason: 'Not measured by this backend yet.' },
    scoring_version: 'e2e',
  },
} as unknown as StockAnalysis;

test.describe('Analysis page, redesigned (mocked) @smoke', () => {
  test('verdict, earnings, quarterly trend and the valuation overlay render together', async ({ page }) => {
    await page.route('**/api/analyze-stock', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(ANALYSIS) });
    });

    // The request is sized from Settings -> Risk, and Analysis refuses to run
    // without the backend's limits ("Risk limits unavailable"), so answer them.
    await page.route('**/settings/risk', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          premiumStopPct: 0.5, portfolioValue: 100_000, maxSinglePositionPct: 0.05, maxLossPerTradePct: 0.0375,
          maxTotalExposurePct: 0.25, maxSingleStockPositionPct: 0.2, maxTotalStockExposurePct: 1,
          maxConcurrentPositions: 10, maxDailyRecommendations: 5,
        }),
      });
    });

    // The app scrolls inside its own frame, so a tall window is what lets the
    // screenshot hold the whole page instead of one scrolled slice.
    await page.setViewportSize({ width: 1440, height: 1900 });
    await page.goto('/analysis');
    await page.getByLabel('Symbol search').fill('AAPL');
    await page.getByRole('button', { name: 'Analyse', exact: true }).click();

    // Verdict block: the word, the fixed decision table, the two honest gaps.
    await expect(page.getByTestId('verdict-outcome')).toHaveText('Watch');
    await expect(page.getByTestId('decision-table')).toBeVisible();
    await expect(page.getByTestId('row-maturity')).toContainText('not available yet');
    await expect(page.getByTestId('row-reversal-risk')).toContainText('not available yet');
    await expect(page.getByTestId('scan-status')).toBeVisible();
    await expect(page.getByTestId('held-back')).toContainText('Earnings window');
    await expect(page.getByTestId('reward-risk')).toContainText('ratio 2.7');
    await expect(page.getByTestId('watch-action')).toHaveText('Add to watchlist');

    // Earnings card.
    const earnings = page.getByTestId('earnings-card');
    await expect(earnings).toBeVisible();
    await expect(earnings).toContainText('2025-05-15');
    await expect(earnings).toContainText('Inside the holding window');

    // Quarterly trend: 8 rows, and the missing EPS is a dash, not 0.00.
    const trend = page.getByTestId('trend-card');
    await expect(trend).toBeVisible();
    const rows = trend.getByTestId('trend-row');
    await expect(rows).toHaveCount(8);
    const gapRow = rows.filter({ hasText: '2024-06-30' });
    await expect(gapRow.locator('td').nth(2)).toHaveText('—');
    await expect(gapRow).not.toContainText('0.00');

    // Valuation overlay: off until asked, then on with its legend.
    const valuationBtn = page.getByRole('button', { name: 'Valuation', exact: true });
    await expect(valuationBtn).toBeVisible();
    await expect(valuationBtn).toHaveAttribute('aria-pressed', 'false');
    await expect(page.getByTestId('valuation-legend')).toHaveCount(0);
    await valuationBtn.click();
    await expect(valuationBtn).toHaveAttribute('aria-pressed', 'true');
    const legend = page.getByTestId('valuation-legend');
    await expect(legend).toBeVisible();
    await expect(legend).toContainText('Trailing P/E');
    await expect(legend).toContainText('Cheap');
    await expect(legend).toContainText('Rich');
    await expect(page.getByRole('button', { name: '3Y', exact: true })).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('valuation-rank')).toContainText('Richer than 83%');

    await page.screenshot({ path: path.join('e2e', 'screenshots', 'analysis-verdict.png'), fullPage: true });
  });
});
