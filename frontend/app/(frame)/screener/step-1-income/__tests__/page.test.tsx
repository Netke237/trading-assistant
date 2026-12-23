/**
 * INCOME-SCANNER-T1 (#919): the Income screen. Scan and display only: the screen shows the
 * Unvalidated label and the "nothing is sent anywhere" text, runs the (empty) scan, and
 * lists candidates, paused, waiting and dropped stocks with the gate that dropped each.
 */
import { act, render, screen, fireEvent, waitFor } from '@testing-library/react';
import Page from '../page';

const EMPTY = {
  mode: 'monthly_churn',
  label: 'Unvalidated',
  nothing_sent_text: 'Nothing is sent anywhere. Numbers only.',
  market_safety: { verdict: 'not_checked', reasons: [], cash_reserve_text: null },
  candidates: [], paused: [], waiting: [], dropped: [],
  unverified_ripster_clouds: ['cloud3', 'cloud4'],
  config_warnings: [],
};

// INCOME-SCAN-JOB (#971): the screen starts a background job (POST /api/income/scan-jobs) and
// polls it (GET /api/income/scan-jobs/{id}). The mock plays the backend: the job finishes on
// the first poll, and its result echoes the request's mode and beginner_only, as the scan does.
// A non-OK `ok`/`status` is returned for the start itself.
const JOB_ID = 'f'.repeat(32);

function mockFetch(body: unknown, ok = true, status = 200) {
  let req: { mode: string; beginner_only: boolean } = { mode: 'monthly_churn', beginner_only: false };
  const reply = (st: number, b: unknown) => ({
    ok: st >= 200 && st < 300, status: st, json: async () => b, text: async () => JSON.stringify(b),
  });
  const fn = jest.fn().mockImplementation(async (_url: string, init?: { method?: string; body?: string }) => {
    if (init?.method === 'POST') {
      if (!ok) return reply(status, body);
      req = JSON.parse(init.body ?? '{}');
      return reply(202, { id: JOB_ID, status: 'running', ...req, result: null });
    }
    return reply(200, { id: JOB_ID, status: 'succeeded', ...req,
      result: { ...(body as Record<string, unknown>), ...req } });
  });
  (global as unknown as { fetch: unknown }).fetch = fn;
  return fn;
}

beforeEach(() => { jest.useFakeTimers(); });

/** Click Run, then let one poll interval pass so the job's result arrives. */
async function runScan() {
  fireEvent.click(screen.getByRole('button', { name: 'Run Income Scan' }));
  await act(async () => { await jest.advanceTimersByTimeAsync(1600); });
}
afterEach(() => { jest.useRealTimers(); jest.restoreAllMocks(); });

test('before any scan it already says Unvalidated and that nothing is sent anywhere', () => {
  mockFetch(EMPTY);
  render(<Page />);
  expect(screen.getByText('Unvalidated')).toBeInTheDocument();
  expect(screen.getByText(/nothing is sent anywhere/i)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /send|place order|trade/i })).toBeNull();
});

test('Run scan posts the chosen mode to the Income endpoint and shows the empty state', async () => {
  const fetchMock = mockFetch(EMPTY);
  render(<Page />);
  fireEvent.change(screen.getByLabelText('Mode'), { target: { value: 'low_risk_weekly' } });
  await runScan();
  await waitFor(() => expect(screen.getByText(/no candidates/i)).toBeInTheDocument());
  const [url, init] = fetchMock.mock.calls[0];
  expect(String(url)).toMatch(/\/api\/income\/scan-jobs$/);
  expect(String(fetchMock.mock.calls[1][0])).toBe(`${String(url)}/${JOB_ID}`);
  expect(JSON.parse(init.body)).toEqual({ mode: 'low_risk_weekly', beginner_only: false });
  expect(init.method).toBe('POST');
});

test('unverified Ripster clouds are warned about on the screen', async () => {
  mockFetch(EMPTY);
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByText(/cloud3, cloud4/)).toBeInTheDocument());
});

test('a dropped stock is listed with the gate that dropped it', async () => {
  mockFetch({
    ...EMPTY,
    dropped: [{ symbol: 'XYZ', gate: 'universe', reason: 'market cap under 200B' }],
    paused: [{ symbol: 'ABC', reason: 'weekly trend red' }],
    waiting: [{ symbol: 'DEF', reason: 'wait for a red day' }],
  });
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByText('XYZ')).toBeInTheDocument());
  expect(screen.getByText('universe')).toBeInTheDocument();
  expect(screen.getByText('market cap under 200B')).toBeInTheDocument();
  expect(screen.getByText('ABC')).toBeInTheDocument();
  expect(screen.getByText('DEF')).toBeInTheDocument();
});

test('an unsafe market is shown with its reasons and nothing is listed as a candidate', async () => {
  mockFetch({
    ...EMPTY,
    market_safety: {
      verdict: 'unsafe',
      reasons: ['QQQ weekly trend is red'],
      cash_reserve_text: 'Recommended cash reserve (text only, not enforced): under 20% healthy, about 40% risky.',
      qqq_weekly_green_clouds: 0,
      vix_latest: 22.4,
      vix_change_pct: 25.0,
    },
  });
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByText('QQQ weekly trend is red')).toBeInTheDocument());
  expect(screen.getByText(/market unsafe: scan stopped/i)).toBeInTheDocument();
  expect(screen.getByText(/under 20% healthy, about 40% risky/i)).toBeInTheDocument();
});

test('a safe market shows QQQ weekly summary, VIX change, and cash-reserve text', async () => {
  mockFetch({
    ...EMPTY,
    market_safety: {
      verdict: 'safe',
      reasons: [],
      cash_reserve_text: 'Recommended cash reserve (text only, not enforced): under 20% healthy, about 40% risky.',
      qqq_weekly_green_clouds: 3,
      qqq_weekly_clouds: {
        cloud2: { fast: 5, slow: 12, state: 'green', verified: true },
        cloud3: { fast: 34, slow: 50, state: 'green', verified: false },
        cloud4: { fast: 72, slow: 89, state: 'green', verified: false },
      },
      vix_latest: 15.5,
      vix_change_pct: 3.33,
    },
  });
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByText(/market safe/i)).toBeInTheDocument());
  expect(screen.getByText(/3\/3 green/i)).toBeInTheDocument();
  expect(screen.getByText(/15\.50/)).toBeInTheDocument();
  expect(screen.getByText(/\+3\.33%/)).toBeInTheDocument();
  expect(screen.getByText(/under 20% healthy, about 40% risky/i)).toBeInTheDocument();
});

test('beginner list checkbox sends beginner_only true and candidate rows render missing values as dashes', async () => {
  const fetchMock = mockFetch({
    ...EMPTY,
    beginner_only: true,
    candidates: [
      {
        symbol: 'NVDA',
        mapped_from: null,
        qualification: 'market_cap',
        market_cap_billion: 3000,
        fundamentals_score: null,
      },
      {
        symbol: 'TQQQ',
        mapped_from: null,
        qualification: 'leveraged_etf',
        market_cap_billion: null,
        fundamentals_score: null,
      },
    ],
  });
  render(<Page />);
  fireEvent.click(screen.getByLabelText('Beginner list (ETFs only)'));
  await runScan();
  await waitFor(() => expect(screen.getByText('NVDA')).toBeInTheDocument());
  const [, init] = fetchMock.mock.calls[0];
  expect(JSON.parse(init.body)).toEqual({ mode: 'monthly_churn', beginner_only: true });
  expect(screen.getByText('market_cap')).toBeInTheDocument();
  expect(screen.getByText(/Cap: \$3000\.00B · Fundamentals: —/)).toBeInTheDocument();
  expect(screen.getByText('leveraged_etf')).toBeInTheDocument();
  expect(screen.getByText(/Cap: — · Fundamentals: —/)).toBeInTheDocument();
  expect(screen.queryByText(/0\/100/)).toBeNull();
  expect(screen.queryByText(/\$0B/)).toBeNull();
});

test('a failed scan shows an error, not an empty result', async () => {
  mockFetch({ detail: 'Income rules file is unusable' }, false, 503);
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(/503/));
  expect(screen.queryByText(/no candidates/i)).toBeNull();
});

test('renders IV statuses, boundary-safe display, config thresholds, and never shows 0% for missing IV', async () => {
  mockFetch({
    ...EMPTY,
    iv_thresholds: {
      min_iv_pct: 50,
      iv_sweet_spot_low_pct: 40,
      iv_sweet_spot_high_pct: 70,
      iv_flag_above_pct: 70,
    },
    candidates: [
      { symbol: 'NVDA', mapped_from: null, qualification: 'market_cap', market_cap_billion: 3000, fundamentals_score: null, iv_status: 'below_min', atm_iv_pct: 49.99, atm_iv_display: '49.99%', iv_in_sweet_spot: true, quote_live: true },
      { symbol: 'NVDL', mapped_from: null, qualification: 'leveraged_etf', market_cap_billion: null, fundamentals_score: null, iv_status: 'pass', atm_iv_pct: 62, atm_iv_display: '62.00%', iv_in_sweet_spot: true, quote_live: false, iv_flags: ['not live'] },
      { symbol: 'TSLL', mapped_from: null, qualification: 'leveraged_etf', market_cap_billion: null, fundamentals_score: null, iv_status: 'pass', atm_iv_pct: 75, atm_iv_display: '75.00%', iv_in_sweet_spot: false, quote_live: true, iv_flags: ['iv_above_70'] },
      { symbol: 'AAPL', mapped_from: null, qualification: 'market_cap', market_cap_billion: 3200, fundamentals_score: null, iv_status: 'no_iv', atm_iv_pct: null },
      { symbol: 'QQQ', mapped_from: null, qualification: 'beginner_etf', market_cap_billion: null, fundamentals_score: null, iv_status: 'no_chain', atm_iv_pct: null },
      { symbol: 'IWM', mapped_from: null, qualification: 'beginner_etf', market_cap_billion: null, fundamentals_score: null, iv_status: 'no_expiry_in_window', atm_iv_pct: null },
      { symbol: 'SMH', mapped_from: null, qualification: 'beginner_etf', market_cap_billion: null, fundamentals_score: null, iv_status: 'not_checked', atm_iv_pct: null },
    ],
  });
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByText('NVDA')).toBeInTheDocument());
  expect(screen.getByText(/IV: 49\.99% \(below 50%, sweet spot\)/)).toBeInTheDocument();
  expect(screen.queryByText(/IV: 50\.0%/)).toBeNull();
  expect(screen.getByText(/IV: 62\.00% \(sweet spot, not live\)/)).toBeInTheDocument();
  expect(screen.getByText(/IV: 75\.00% \(quality check >70%\)/)).toBeInTheDocument();
  expect(screen.getByText(/IV: no IV/)).toBeInTheDocument();
  expect(screen.getByText(/IV: no chain/)).toBeInTheDocument();
  expect(screen.getByText(/IV: no expiry in window/)).toBeInTheDocument();
  expect(screen.getByText(/SMH/).closest('div')).toHaveTextContent(/IV: —/);
  expect(screen.queryByText(/IV: 0%/)).toBeNull();
});

test('uses custom iv_thresholds from backend without hardcoding 50% or 70%', async () => {
  mockFetch({
    ...EMPTY,
    iv_thresholds: {
      min_iv_pct: 45,
      iv_sweet_spot_low_pct: 40,
      iv_sweet_spot_high_pct: 65,
      iv_flag_above_pct: 65,
    },
    candidates: [
      { symbol: 'NVDA', mapped_from: null, qualification: 'market_cap', market_cap_billion: 3000, fundamentals_score: null, iv_status: 'below_min', atm_iv_pct: 42, atm_iv_display: '42.00%', iv_in_sweet_spot: true, quote_live: true },
      { symbol: 'NVDL', mapped_from: null, qualification: 'leveraged_etf', market_cap_billion: null, fundamentals_score: null, iv_status: 'pass', atm_iv_pct: 68, atm_iv_display: '68.00%', iv_in_sweet_spot: false, quote_live: true, iv_flags: ['iv_above_65'] },
    ],
  });
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByText('NVDA')).toBeInTheDocument());
  expect(screen.getByText(/IV: 42\.00% \(below 45%, sweet spot\)/)).toBeInTheDocument();
  expect(screen.getByText(/IV: 68\.00% \(quality check >65%\)/)).toBeInTheDocument();
  expect(screen.queryByText(/50%/)).toBeNull();
  expect(screen.queryByText(/70%/)).toBeNull();
});

test('candidate with complete fundamentals renders score, quality, and risk', async () => {
  mockFetch({
    ...EMPTY,
    candidates: [
      {
        symbol: 'NVDA',
        mapped_from: null,
        qualification: 'market_cap',
        market_cap_billion: 3000,
        fundamentals_score: 82,
        fundamentals_quality: 'Strong',
        fundamentals_risk: 'Low',
        fundamentals_flags: [],
      },
    ],
  });
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByText('NVDA')).toBeInTheDocument());
  expect(screen.getByText(/Fundamentals: 82\/100 · Strong · Risk: Low/)).toBeInTheDocument();
});

test('candidate with withheld score renders dash, quality, and caution flag pills', async () => {
  mockFetch({
    ...EMPTY,
    candidates: [
      {
        symbol: 'BA',
        mapped_from: null,
        qualification: 'market_cap',
        market_cap_billion: 210,
        fundamentals_score: null,
        fundamentals_quality: 'Strong',
        fundamentals_risk: null,
        fundamentals_flags: ['negative_equity', 'incomplete_fundamentals'],
      },
    ],
  });
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByText('BA')).toBeInTheDocument());
  expect(screen.getByText(/Fundamentals: — · Strong/)).toBeInTheDocument();
  expect(screen.getByText('negative equity')).toBeInTheDocument();
  expect(screen.getByText('incomplete fundamentals')).toBeInTheDocument();
  expect(screen.queryByText(/0\/100/)).toBeNull();
});

test('a swapped candidate shows the partner numbers and "mapped from" the original, never the original numbers', async () => {
  mockFetch({
    ...EMPTY,
    iv_thresholds: {
      min_iv_pct: 50,
      iv_sweet_spot_low_pct: 40,
      iv_sweet_spot_high_pct: 70,
      iv_flag_above_pct: 70,
    },
    candidates: [
      { symbol: 'NVDL', mapped_from: 'NVDA', qualification: 'leveraged_etf', market_cap_billion: null, fundamentals_score: null, iv_status: 'pass', atm_iv_pct: 62, atm_iv_display: '62.00%', iv_in_sweet_spot: true, quote_live: true },
    ],
  });
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByText('NVDL')).toBeInTheDocument());
  expect(screen.getByText(/mapped from NVDA/)).toBeInTheDocument();
  expect(screen.getByText(/IV: 62\.00% \(sweet spot\)/)).toBeInTheDocument();
  expect(screen.queryByText('NVDA')).toBeNull();
});

test('trend gate (T7): a paused partner and a held-off stock show their full reasons', async () => {
  mockFetch({
    ...EMPTY,
    paused: [{ symbol: 'NVDL', reason: 'Weekly trend red: 0 of 3 Ripster clouds green (need at least 2); mapped from NVDA' }],
    waiting: [{ symbol: 'QQQ', reason: 'Daily trend red: 1 of 3 Ripster clouds green (need at least 2); hold off today' }],
  });
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByText('NVDL')).toBeInTheDocument());
  expect(screen.getByText('Paused')).toBeInTheDocument();
  expect(screen.getByText(/Weekly trend red: 0 of 3 Ripster clouds green \(need at least 2\); mapped from NVDA/)).toBeInTheDocument();
  expect(screen.getByText('Waiting')).toBeInTheDocument();
  expect(screen.getByText(/Daily trend red: 1 of 3 .*; hold off today/)).toBeInTheDocument();
  expect(screen.queryByText('Candidates')).toBeNull();
});

test('entry timing and RSI tier (T8): a candidate shows its entry and weekly/daily RSI with the tier', async () => {
  mockFetch({
    ...EMPTY,
    candidates: [
      { symbol: 'TSLA', mapped_from: null, qualification: 'market_cap', iv_status: 'pass', atm_iv_pct: 60, atm_iv_display: '60.00%',
        day_change_pct: -6, pullback_pct: 12.5, recent_high: 300, entry_triggers: ['day_drop', 'pullback'],
        weekly_rsi: 53.52, daily_rsi: 18.09, rsi_tier: 'atm_put' },
      { symbol: 'NVDL', mapped_from: 'NVDA', qualification: 'leveraged_etf', iv_status: 'pass', atm_iv_pct: 62, atm_iv_display: '62.00%',
        day_change_pct: -7, pullback_pct: 7, recent_high: 50, entry_triggers: ['day_drop'],
        weekly_rsi: 64.1, daily_rsi: null, rsi_tier: 'otm_put' },
    ],
  });
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByText('TSLA')).toBeInTheDocument());
  expect(screen.getByText(/Entry: last session -6\.00% and 12\.50% below the recent high/)).toBeInTheDocument();
  expect(screen.getByText(/RSI: weekly 53\.52 \(ATM put\) · daily 18\.09/)).toBeInTheDocument();
  expect(screen.getByText(/Entry: last session -7\.00% · RSI: weekly 64\.10 \(OTM put\) · daily —/)).toBeInTheDocument();
});

test('entry timing and RSI tier (T8): a candidate the gates did not check shows no Entry or RSI text', async () => {
  mockFetch({
    ...EMPTY,
    candidates: [{ symbol: 'QQQ', mapped_from: null, qualification: 'beginner_etf', iv_status: 'not_checked' }],
  });
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByText('QQQ')).toBeInTheDocument());
  expect(screen.queryByText(/Entry:/)).toBeNull();
  expect(screen.queryByText(/RSI:/)).toBeNull();
});

// -- T9 (#927): the put to sell --------------------------------------------------------

const PUT = {
  option_symbol: 'TSLA270122P00090000', strike: 90, expiry: '2027-01-22', dte: 32,
  bid: 4.8, ask: 5.1, credit: 4.8, credit_fill_pct: 0, yield_pct: 5.33, delta: -0.3,
  chance_of_profit_pct: 70, assigned_price: 85.2, breakeven_distance_pct: 14.8,
  collateral: 9000, contracts: 1, buy_back_price: 2.4, profit_take_pct: 50,
  open_interest: 500, spread_pct: 6.06, iv_pct: 61.5, quote_state: 'live', quote_live: true,
  bid_age_s: 20, labels: [],
};

function putCandidate(extra: Record<string, unknown> = {}) {
  return {
    symbol: 'TSLA', mapped_from: null, qualification: 'market_cap', iv_status: 'pass',
    atm_iv_display: '60.00%', rsi_tier: 'atm_put', weekly_rsi: 55.1, entry_triggers: [],
    put: PUT, put_rank: 1, put_note: null, earnings_status: 'not_checked', ...extra,
  };
}

test('a ranked put shows its card numbers, earnings not yet checked and that nothing is sent', async () => {
  mockFetch({ ...EMPTY, nothing_sent_text: 'Nothing is sent anywhere. Numbers only.', candidates: [putCandidate()] });
  render(<Page />);
  await runScan();
  const card = await screen.findByTestId('income-put-TSLA');
  const text = card.textContent ?? '';
  expect(text).toContain('#1');
  expect(text).toContain('Sell the 90 put, 2027-01-22 (32 days)');
  expect(text).toContain('Credit 4.80 (bid)');
  expect(text).toContain('Yield 5.33%');
  expect(text).toContain('Chance of profit 70.00% (approximation: 1 − |delta|)');
  expect(text).toContain('If assigned 85.20');
  expect(text).toContain('Breakeven 14.80% below the price');
  expect(text).toContain('Collateral $9,000.00 (1 contract)');
  expect(text).toContain('Buy back at 2.40 for 50% profit');
  expect(text).toContain('Open interest 500');
  expect(text).toContain('Spread 6.06%');
  expect(text).toContain('IV 60.00% (at the money) · Put IV 61.50%');
  expect(text).toContain('Earnings: not yet checked');
  expect(text).toMatch(/nothing is sent anywhere/i);
  expect(text).not.toMatch(/not live/);
});

test('a not-live put carries the tag, a fill above the bid is named, two contracts are plural', async () => {
  const put = { ...PUT, quote_live: false, quote_state: 'stale', labels: ['not live'],
    credit_fill_pct: 50, credit: 4.95, contracts: 2, collateral: 18000, spread_pct: null, iv_pct: null };
  mockFetch({ ...EMPTY, candidates: [putCandidate({ put })] });
  render(<Page />);
  await runScan();
  const text = (await screen.findByTestId('income-put-TSLA')).textContent ?? '';
  expect(text).toContain('not live');
  expect(text).toContain('Credit 4.95 (50% from bid to ask)');
  expect(text).toContain('Collateral $18,000.00 (2 contracts)');
  expect(text).toContain('Spread —');
  expect(text).toContain('Put IV —');
});

test('an unranked candidate shows its note and no put card', async () => {
  mockFetch({ ...EMPTY, candidates: [putCandidate({ symbol: 'QQQ', put: null, put_rank: null,
    put_note: 'not ranked: no chain', iv_status: 'no_chain' })] });
  render(<Page />);
  await runScan();
  await waitFor(() => expect(screen.getByText(/not ranked: no chain/)).toBeInTheDocument());
  expect(screen.queryByTestId('income-put-QQQ')).toBeNull();
});

// -- T10 (#928): the other three modes -------------------------------------------------

async function scanCard(put: Record<string, unknown>) {
  mockFetch({ ...EMPTY, candidates: [putCandidate({ put: { ...PUT, ...put } })] });
  render(<Page />);
  await runScan();
  return (await screen.findByTestId('income-put-TSLA')).textContent ?? '';
}

test('a per-week put shows the yield per week beside the period yield', async () => {
  const text = await scanCard({ yield_pct: 1.2, yield_per_week_pct: 0.6, yield_basis: 'per_week' });
  expect(text).toContain('Yield 1.20% (0.60% per week)');
});

test('a period put shows no per-week text', async () => {
  const text = await scanCard({ yield_per_week_pct: 1.17, yield_basis: 'period' });
  expect(text).toContain('Yield 5.33% ·');
  expect(text).not.toMatch(/per week/);
});

test('a missing per-week value is a dash, never zero', async () => {
  const text = await scanCard({ yield_pct: 1.2, yield_per_week_pct: null, yield_basis: 'per_week' });
  expect(text).toContain('Yield 1.20% (— per week)');
});

test('a label other than "not live" is shown on the card, and "not live" only once', async () => {
  const text = await scanCard({ quote_live: false,
    labels: ['not live', 'beyond the 90-day band (max 120)'] });
  expect(text).toContain('beyond the 90-day band (max 120)');
  expect(text.match(/not live/g)).toHaveLength(1);
});

test.each(['low_risk_weekly', 'set_and_forget', 'aggressive_assignment'])(
  'choosing %s sends it to the scan', async (mode) => {
    const fetchMock = mockFetch(EMPTY);
    render(<Page />);
    fireEvent.change(screen.getByLabelText('Mode'), { target: { value: mode } });
    await runScan();
    await waitFor(() => expect(screen.getByText(/no candidates/i)).toBeInTheDocument());
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).mode).toBe(mode);
  });

// -- T11 (#929): earnings ---------------------------------------------------------------

async function earningsCard(extra: Record<string, unknown>) {
  mockFetch({ ...EMPTY, candidates: [putCandidate(extra)] });
  render(<Page />);
  await runScan();
  return (await screen.findByTestId('income-put-TSLA')).textContent ?? '';
}

test('a report inside the put\'s life shows the backend text and a caution pill', async () => {
  const text = await earningsCard({ earnings_status: 'inside', earnings_symbol: 'TSLA', earnings_date: '2027-01-15',
    earnings_text: "TSLA reports 2027-01-15, inside the put's life (expires 2027-01-22)" });
  expect(text).toContain("Earnings: TSLA reports 2027-01-15, inside the put's life (expires 2027-01-22)");
  expect(text).toContain('earnings before expiry');
});

test.each([
  ['clear', 'next report 2027-02-25 (TSLA), after the 2027-01-22 expiry'],
  ['not_applicable', 'none (ETF)'],
  ['unknown', 'unknown: lookup failed for TSLA'],
])('earnings %s shows the backend text and no pill', async (status, earningsText) => {
  const text = await earningsCard({ earnings_status: status, earnings_text: earningsText });
  expect(text).toContain(`Earnings: ${earningsText}`);
  expect(text).not.toContain('earnings before expiry');
});

test('a payload with no earnings status still says not yet checked', async () => {
  const text = await earningsCard({ earnings_status: undefined });
  expect(text).toContain('Earnings: not yet checked');
});
