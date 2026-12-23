import { render, screen } from '@testing-library/react';
import { PositionEvidence } from '../PositionEvidence';
import type { PositionCardData } from '@/types/stockDomain';

const card = (score: number | null): PositionCardData => ({
  symbol: 'AAPL', company: 'AAPL', price: 150, direction: 'Bullish',
  strategy: { strategy: 'pullback_ema', entry_price: 150, stop_price: 145, target_price: 160, rr_ratio: 2, atr: 3, detail: {} },
  backtest: { n_trades: 20, win_rate: .6, total_return_pct: 12, max_drawdown_pct: 5, expectancy: .4, sharpe: 1.2, confidence: 60, passes_gate: true, summary_text: 'ok' },
  stock_score: 80, stock_status: 'CAUTION', shares: 30, dollar_risk: 150, dollar_size: 4500, confidence: 70, confidence_text: 'High',
  fundamentals: { score, quality_label: null, risk_label: null, growth_score: null, quality_score: null, risk_score: null, safety_flags: [], detail: {} },
} as unknown as PositionCardData);

const view = (score: number | null) => render(
  <PositionEvidence card={card(score)} pickMissing={false} earningsVeto={false} earningsHold={false} checklistOnly />,
);

test('a withheld score reads as not enough data in the checklist', () => {
  view(null);
  expect(screen.getByText('Fundamentals: not enough data')).toBeInTheDocument();
});

test('a measured score, including zero, is still printed', () => {
  view(0);
  expect(screen.getByText('Fundamentals: score 0')).toBeInTheDocument();
});
