/**
 * ANALYSIS-REDESIGN-P1 T7 — the Analysis page's verdict block, from a fixed
 * response. Pins: verdict wording by direction, the visible decision table,
 * the two never-faked "not available yet" rows, regime/backdrop shown once,
 * the full gate list one click away, and that nothing existing was removed.
 */
import '@testing-library/jest-dom';
import { render, screen, fireEvent, within, act } from '@testing-library/react';
import AnalysisPage from '../page';
import { useAnalysisStore } from '@/lib/analysisStore';
import type { StockAnalysis } from '@/lib/api';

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
jest.mock('@/components/atoms/WatchStar', () => ({ WatchStar: () => <span data-testid="watch-star" /> }));
jest.mock('@/components/organisms/CandlestickChart', () => ({ CandlestickChart: () => <div data-testid="chart" /> }));

const block = (state: string) => ({
  horizon: 'Swing', timeframe: '1D', state, p_stay: 0.8, stability: 'Stable', regime_age_days: 10,
  avg_regime_duration: 20, conviction_pct: 40, conviction_label: 'Moderate', hmm_state: null,
  alignment: 'Aligned', transition_row: [0.8, 0.1, 0.1], state_order: ['Bull', 'Neutral', 'Bear'],
  insufficient_data: false,
});

function response(over: Record<string, unknown> = {}, verdictOver: Record<string, unknown> = {}): StockAnalysis {
  return {
    symbol: 'AMD', company: 'Advanced Micro Devices', price: 123.45, direction: 'Bullish',
    stock_score: 77, stock_status: 'CAUTION', is_index: false,
    strategy: { strategy: 'pullback_ema', entry_price: 123, stop_price: 118, target_price: 133, rr_ratio: 2, atr: 3, detail: {} },
    backtest: null, confidence: null, confidence_text: null,
    sentiment: {
      horizon: 'Swing', timeframe: '1D', state: 'Bull', p_stay: 0.8, stability: 'Stable', regime_age_days: 10,
      avg_regime_duration: 20, conviction_pct: 40, conviction_label: 'Moderate', interpretation: '',
      hmm_state: null, alignment: 'Aligned', insufficient_data: false,
    },
    fundamentals: null, next_event_days: null, next_event_label: null,
    rules: [{ name: 'Trend', score: 70, status: 'PASS', detail: 'ok' }],
    gate_flags: [
      { gate: 'Earnings', status: 'CAUTION', detail: 'report in 6 days' },
      { gate: 'Liquidity', status: 'PASS', detail: 'volume fine' },
      { gate: 'Regime', status: 'REJECT', detail: 'headwind' },
    ],
    ema_trend: { state: 'Above', ema: 120, last: 123, status: 'PASS' },
    iv_rank: 42,
    regime_by_horizon: { Intraday: block('Bull'), Swing: block('Bull'), Position: block('Neutral') },
    sector: { name: 'Technology' }, sector_rs: null,
    market_backdrop: { overall: 'PASS', direction: 'Bullish', vix: 15 },
    reward_risk: { available: true, reason: null, target_distance_pct: 8.1, stop_distance_pct: 4.1, ratio: 2 },
    verdict: {
      outcome: 'Watch', direction: 'Bullish', horizon: 'Swing',
      setup: { lane: 'setup', state: 'CAUTION', outcome: 'Watch', lowers: false, stretched: null, reason: 'Scan status CAUTION' },
      valuation: { lane: 'valuation', state: 'not_assessed', outcome: null, lowers: false, stretched: null, reason: 'valuation not assessed' },
      timing: { lane: 'timing', state: 'inside_window', outcome: 'Watch', lowers: true, stretched: null, reason: 'earnings inside window' },
      reasons: ['Scan status CAUTION', 'valuation not assessed'],
      held_back: [{ gate: 'Earnings', status: 'CAUTION', detail: 'report in 6 days' }],
      entry_note: 'Wait for a close above 125.00 to confirm.',
      maturity: { state: 'not_available', reason: 'Needs the shared trend engine (Phase 2).' },
      reversal_risk: { state: 'not_available', reason: 'Needs the shared trend engine (Phase 2).' },
      scoring_version: '2026-12-17.1',
      ...verdictOver,
    },
    ...over,
  } as unknown as StockAnalysis;
}

async function show(r: StockAnalysis) {
  useAnalysisStore.setState({ symbol: r.symbol, result: r, basis: 'last-scan', loading: false, error: null });
  let out!: ReturnType<typeof render>;
  await act(async () => { out = render(<AnalysisPage />); });
  return out;
}

describe('Analysis page verdict block', () => {
  it('words the verdict for a bullish scan', async () => {
    await show(response({}, { outcome: 'Buy now' }));
    expect(screen.getByTestId('verdict-outcome')).toHaveTextContent('Buy now');
  });

  it('words the verdict for a bearish scan', async () => {
    await show(response({ direction: 'Bearish' }, { outcome: 'Short now', direction: 'Bearish' }));
    expect(screen.getByTestId('verdict-outcome')).toHaveTextContent('Short now');
    expect(screen.queryByText('Buy now', { selector: '[data-testid="verdict-outcome"]' })).toBeNull();
  });

  it('shows Watch and Avoid as given', async () => {
    const { unmount } = await show(response());
    expect(screen.getByTestId('verdict-outcome')).toHaveTextContent('Watch');
    unmount();
    await show(response({ stock_status: 'REJECT' }, { outcome: 'Avoid' }));
    expect(screen.getByTestId('verdict-outcome')).toHaveTextContent('Avoid');
  });

  it('shows the fixed decision table, reason, entry line and reward/risk', async () => {
    await show(response());
    const table = screen.getByTestId('decision-table');
    expect(within(table).getByText(/Setup/)).toBeInTheDocument();
    expect(within(table).getByText(/Valuation/)).toBeInTheDocument();
    expect(within(table).getByText(/Timing/)).toBeInTheDocument();
    expect(screen.getByTestId('verdict-reason')).toHaveTextContent('Scan status CAUTION');
    expect(screen.getByText('Wait for a close above 125.00 to confirm.')).toBeInTheDocument();
    expect(screen.getByTestId('reward-risk')).toHaveTextContent('8.1%');
    expect(screen.getByTestId('reward-risk')).toHaveTextContent('4.1%');
    expect(screen.getByTestId('reward-risk')).toHaveTextContent('2.0');
  });

  it('shows setup maturity and reversal risk as not available, never a value', async () => {
    await show(response());
    for (const id of ['row-maturity', 'row-reversal-risk']) {
      const row = screen.getByTestId(id);
      expect(row).toHaveTextContent(/not available yet/i);
      expect(row).toHaveTextContent('Needs the shared trend engine (Phase 2).');
    }
  });

  it('says valuation is separate from the score', async () => {
    await show(response());
    expect(screen.getByText(/valuation is a separate lane and is not part of the 0-100 score/i)).toBeInTheDocument();
  });

  it('shows the regime badge and market backdrop once, inside the verdict block', async () => {
    await show(response());
    expect(screen.getAllByText(/^Market:/)).toHaveLength(1);
    expect(within(screen.getByTestId('verdict-block')).getByText(/^Market:/)).toBeInTheDocument();
    expect(within(screen.getByTestId('verdict-block')).getByTestId('scan-status')).toBeInTheDocument();
    expect(screen.getAllByTestId('scan-status')).toHaveLength(1);
  });

  it('lists what held it back and keeps the full gate list one click away', async () => {
    await show(response());
    const held = screen.getByTestId('held-back');
    expect(within(held).getByText(/Earnings/)).toBeInTheDocument();
    const details = screen.getByTestId('all-gates') as HTMLDetailsElement;
    expect(details.open).toBe(false);
    fireEvent.click(within(details).getByText(/all gates/i));
    fireEvent(details, new Event('toggle'));
    for (const t of [/Earnings: report in 6 days/, /Liquidity: volume fine/, /Regime: headwind/]) {
      expect(within(details).getByText(t)).toBeInTheDocument();
    }
  });

  it('keeps every existing section', async () => {
    await show(response());
    for (const t of [
      /Settings: the last stock scan/, 'Open in Chart ↗', 'EMA / IV', /IV rank: 42/, 'Stock regime',
      'Sector vs stock', 'Technology', 'Regime by Horizon', 'AMD · Score details', 'AMD news', 'Market news',
      'SYMBOL', 'Advanced Micro Devices',
    ]) {
      expect(screen.getAllByText(t).length).toBeGreaterThan(0);
    }
    expect(screen.getByLabelText('Symbol search')).toBeInTheDocument();
    expect(screen.getByTestId('watch-star')).toBeInTheDocument();
    expect(screen.getByTestId('chart')).toBeInTheDocument();
  });

  it('still shows status and backdrop when an older backend sends no verdict', async () => {
    await show(response({ verdict: undefined, reward_risk: undefined }));
    expect(screen.getByTestId('scan-status')).toBeInTheDocument();
    expect(screen.getAllByText(/^Market:/)).toHaveLength(1);
    expect(screen.getByTestId('all-gates')).toBeInTheDocument();
    expect(screen.queryByTestId('verdict-outcome')).toBeNull();
  });
});
