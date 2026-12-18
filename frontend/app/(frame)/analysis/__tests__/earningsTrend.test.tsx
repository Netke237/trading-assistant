/**
 * ANALYSIS-REDESIGN-P1 T8 — earnings card, quarterly trend card and the
 * data-freshness line, from fixed responses. Pins: unknown date shown as
 * unknown (never "no earnings"), confirmed/estimated/"not stated" as sent,
 * past moves "not available" with the backend's reason, gaps never zero,
 * the GAAP note, implied-Q4 flag, eps_note, stale warning, and graceful
 * absence of every section on an older backend.
 */
import '@testing-library/jest-dom';
import { render, screen, within, act } from '@testing-library/react';
import AnalysisPage from '../page';
import { useAnalysisStore } from '@/lib/analysisStore';
import type { StockAnalysis, QuarterRow } from '@/lib/api';

jest.mock('next/navigation', () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => '/analysis',
}));
jest.mock('@/lib/api', () => ({
  api: {
    analyzeStock: jest.fn(),
    getCandles: jest.fn().mockResolvedValue([]),
    getNews: jest.fn().mockResolvedValue([]),
  },
  API_BASE_URL: 'http://localhost:8000',
}));
jest.mock('@/components/atoms/WatchStar', () => ({ WatchStar: () => <span /> }));
jest.mock('@/components/organisms/CandlestickChart', () => ({ CandlestickChart: () => <div /> }));

const q = (end: string | null, over: Partial<QuarterRow> = {}): QuarterRow => ({
  end, revenue: 1000, revenue_growth_pct: 5.5, eps: 1.25, operating_margin_pct: 20.1, gross_margin_pct: 45.2,
  implied: false, ...over,
});

function response(over: Record<string, unknown> = {}): StockAnalysis {
  return {
    symbol: 'AMD', company: 'Advanced Micro Devices', price: 123.45, direction: 'Bullish',
    stock_score: 77, stock_status: 'CAUTION', is_index: false, strategy: null, backtest: null,
    confidence: null, confidence_text: null, sentiment: null, fundamentals: null,
    next_event_days: null, next_event_label: null, rules: [], gate_flags: [], ema_trend: null, iv_rank: null,
    regime_by_horizon: {}, sector: null, sector_rs: null, market_backdrop: null,
    earnings_detail: {
      date: '2026-12-30', days_away: 13, inside_window: true, confirmed: 'estimated',
      past_moves: { available: false, reason: 'Earnings-day moves are not collected yet.' },
    },
    quarterly_trend: {
      available: true, reason: null, note: 'EPS from EDGAR is GAAP and can mislead with one-off items.',
      eps_note: null,
      quarters: [q('2026-09-30'), q('2026-06-30', { eps: null, revenue_growth_pct: null, operating_margin_pct: null }),
        q('2026-03-31', { implied: true })],
    },
    valuation: {
      available: true, reason: null, reason_text: null, note: '', price_as_of: '2026-12-16', eps_as_of: '2026-11-05',
      stale_eps: false, latest_ttm_eps: 4, non_raw_bars: 0, splits: [], percentile: null, windows: [],
    },
    ...over,
  } as unknown as StockAnalysis;
}

async function show(r: StockAnalysis) {
  useAnalysisStore.setState({ symbol: r.symbol, result: r, basis: 'last-scan', loading: false, error: null });
  await act(async () => { render(<AnalysisPage />); });
}

describe('earnings card', () => {
  it('shows date, days away, inside window and the confirmation as sent', async () => {
    await show(response());
    const c = screen.getByTestId('earnings-card');
    expect(c).toHaveTextContent('2026-12-30');
    expect(c).toHaveTextContent('13 days away');
    expect(c).toHaveTextContent(/inside the holding window/i);
    expect(c).toHaveTextContent(/estimated/i);
  });

  it('shows outside the window and confirmed', async () => {
    await show(response({ earnings_detail: { date: '2027-02-01', days_away: 46, inside_window: false, confirmed: 'confirmed',
      past_moves: { available: false, reason: 'r' } } }));
    const c = screen.getByTestId('earnings-card');
    expect(c).toHaveTextContent(/outside the holding window/i);
    expect(c).toHaveTextContent(/confirmed/i);
  });

  it('shows "not stated" for the confirmation the backend did not state', async () => {
    await show(response({ earnings_detail: { date: '2027-02-01', days_away: 46, inside_window: false, confirmed: 'not stated',
      past_moves: { available: false, reason: 'r' } } }));
    expect(screen.getByTestId('earnings-card')).toHaveTextContent(/not stated/i);
  });

  it('shows an unknown date as unknown, never as no earnings', async () => {
    await show(response({ earnings_detail: { date: null, days_away: null, inside_window: null, confirmed: 'not stated',
      past_moves: { available: false, reason: 'r' } } }));
    const c = screen.getByTestId('earnings-card');
    expect(c).toHaveTextContent(/date unknown/i);
    expect(c).not.toHaveTextContent(/no earnings/i);
    expect(c).not.toHaveTextContent(/inside the holding window|outside the holding window/i);
  });

  it('shows past moves as not available with the backend reason', async () => {
    await show(response());
    const c = screen.getByTestId('earnings-card');
    expect(c).toHaveTextContent(/past earnings-day moves: not available/i);
    expect(c).toHaveTextContent('Earnings-day moves are not collected yet.');
  });

  it('is absent on an older backend', async () => {
    await show(response({ earnings_detail: undefined }));
    expect(screen.queryByTestId('earnings-card')).toBeNull();
  });
});

describe('quarterly trend card', () => {
  it('shows the quarters, the GAAP note and flags the implied quarter', async () => {
    await show(response());
    const c = screen.getByTestId('trend-card');
    expect(within(c).getAllByTestId('trend-row')).toHaveLength(3);
    expect(c).toHaveTextContent('EPS from EDGAR is GAAP and can mislead with one-off items.');
    const rows = within(c).getAllByTestId('trend-row');
    expect(rows[0]).toHaveTextContent('2026-09-30');
    expect(rows[0]).toHaveTextContent('+5.5%');
    expect(rows[0]).toHaveTextContent('1.25');
    expect(rows[0]).toHaveTextContent('20.1%');
    expect(rows[0]).not.toHaveTextContent(/implied/i);
    expect(rows[2]).toHaveTextContent(/implied/i);
  });

  it('shows a missing value as a gap, never zero', async () => {
    await show(response());
    const row = screen.getAllByTestId('trend-row')[1];
    expect(row).toHaveTextContent('—');
    expect(row).not.toHaveTextContent(/\b0(\.0+)?%?(?!\d)/);
    expect(within(row).getAllByText('—').length).toBeGreaterThanOrEqual(3);
  });

  it('shows a quarter missing from every concept as a gap row', async () => {
    const r = response();
    r.quarterly_trend!.quarters = [q(null, { revenue: null, revenue_growth_pct: null, eps: null, operating_margin_pct: null, gross_margin_pct: null })];
    await show(r);
    expect(screen.getByTestId('trend-row')).toHaveTextContent(/missing quarter/i);
  });

  it('shows the eps_note when split history is unknown', async () => {
    const r = response();
    r.quarterly_trend!.eps_note = 'EPS not shown: split history could not be confirmed, so the share basis is unknown.';
    await show(r);
    expect(screen.getByTestId('trend-card')).toHaveTextContent(/EPS not shown: split history could not be confirmed/);
  });

  it('shows the reason when the trend is unavailable', async () => {
    await show(response({ quarterly_trend: { available: false, reason: 'Funds and indexes have no quarterly filings.', note: '', eps_note: null, quarters: [] } }));
    const c = screen.getByTestId('trend-card');
    expect(c).toHaveTextContent('Funds and indexes have no quarterly filings.');
    expect(screen.queryAllByTestId('trend-row')).toHaveLength(0);
  });

  it('is absent on an older backend', async () => {
    await show(response({ quarterly_trend: undefined }));
    expect(screen.queryByTestId('trend-card')).toBeNull();
  });
});

describe('data-freshness line', () => {
  it('shows prices-as-of and EPS-as-of without a warning when fresh', async () => {
    await show(response());
    const f = screen.getByTestId('freshness');
    expect(f).toHaveTextContent('Prices as of 2026-12-16');
    expect(f).toHaveTextContent('EPS as of 2026-11-05');
    expect(screen.queryByTestId('stale-warning')).toBeNull();
  });

  it('warns when the earnings figure is stale', async () => {
    const r = response();
    r.valuation!.stale_eps = true;
    await show(r);
    expect(screen.getByTestId('stale-warning')).toHaveTextContent(/stale/i);
  });

  it('gives the plain reason when valuation is unavailable', async () => {
    await show(response({ valuation: {
      available: false, reason: 'losing_money', reason_text: 'The company is losing money, so no valuation applies.', note: '',
      price_as_of: '2026-12-16', eps_as_of: null, stale_eps: false, latest_ttm_eps: null, non_raw_bars: 0, splits: [],
      percentile: null, windows: [],
    } }));
    const f = screen.getByTestId('freshness');
    expect(f).toHaveTextContent('Prices as of 2026-12-16');
    expect(f).toHaveTextContent('The company is losing money, so no valuation applies.');
    expect(f).not.toHaveTextContent(/EPS as of/);
  });

  it('is absent on an older backend', async () => {
    await show(response({ valuation: undefined }));
    expect(screen.queryByTestId('freshness')).toBeNull();
  });
});
