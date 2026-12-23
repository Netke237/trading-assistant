import '@testing-library/jest-dom';
import { render, screen } from '@testing-library/react';
import { TradeCard } from '..';
import { cardIdentityGate } from '@/lib/contractIdentityGate';
import { blockedCard, checkedCard } from '../../../../test-utils/identityFixtures';
import type { TradeCardData } from '@/types/domain';

// #936 — `identity` is the card's only source of what is refused: the reason on
// the pricing and Track controls cannot disagree with the BLOCKED display.

jest.mock('@/lib/api', () => ({ api: {
  getStructuralStop: jest.fn(), getStockQuote: jest.fn(), getContractQuote: jest.fn(),
  getFirstPassageEstimate: jest.fn(), getExitPlan: jest.fn(),
} }));
jest.mock('@/components/organisms/InlineChartPanel', () => ({ InlineChartPanel: () => null }));

const base = {
  symbol: 'AAPL', company: 'Apple Inc.', price: 185.2, direction: 'Bullish', status: 'PASS',
  stockScore: 82, stockConfidence: 'PASS',
  stockBreakdown: { trend: 85, pullback: 78, trigger: 72, event: 90, volatility: 65 },
  contract: 'AAPL 190C 05/15', contractScore: 70, contractConfidence: 'PASS',
  contractBreakdown: { dteFit: 80, delta: 65, ivAttractiveness: 55, liquidity: 75, spread: 60 },
  contractDetails: { strike: 190, expiry: '2026-05-15', right: 'C', mid: 2.5,
    delta: 0.45, theta: -0.09, ivRank: 45, dte: 24 },
  entry: { limit: 2.5, maxFill: 2.63, orderType: 'Limit' },
  exit: { invalidation: 179.64, premiumStop: 1.5, timeStopDays: 10, target: 200.02, targets: [] },
  rrRatio: 2.5, rrModel: 'Heston repriced', finalStatus: 'PASS',
} as TradeCardData;

const mount = (data: TradeCardData) => render(
  <TradeCard data={data} identity={cardIdentityGate(true, data)} onSendToBroker={() => {}} sendLabel="Track basket" />,
);

it('refuses pricing and Track with the identity reason, from `identity` alone', () => {
  const data = blockedCard(base);
  const reason = cardIdentityGate(true, data).blockReason!;
  mount(data);
  const estimate = screen.getByRole('button', { name: /run monte carlo estimate/i });
  expect(estimate).toBeDisabled();
  expect(estimate).toHaveAttribute('title', reason);
  expect(screen.getByRole('button', { name: 'Track basket' })).toHaveAttribute('title', reason);
});

it('control: a clear card carries no refusal', () => {
  mount(checkedCard(base));
  const estimate = screen.getByRole('button', { name: /run monte carlo estimate/i });
  expect(estimate).toBeEnabled();
  expect(estimate).not.toHaveAttribute('title');
  expect(screen.getByRole('button', { name: 'Track basket' })).not.toHaveAttribute('title');
});
