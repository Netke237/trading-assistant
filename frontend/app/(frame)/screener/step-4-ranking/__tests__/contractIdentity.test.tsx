import '@testing-library/jest-dom';
import { render, screen, within, fireEvent } from '@testing-library/react';
import Step4Page from '../page';
import { useScanStore } from '@/lib/scanStore';
import type { TradeCardData } from '@/types/domain';
import { blockedCard, checkedCard } from '../../../../../test-utils/identityFixtures';

/* #936 — the STOP cell is priced off the scan's contract: a conflicting one
 * shows none and sorts as not computed. */

jest.mock('@/lib/api', () => ({ api: { getCandles: jest.fn().mockResolvedValue([]) } }));

function card(symbol: string, stopCostPct: number): TradeCardData {
  return {
    symbol, company: `${symbol} Inc`, price: 100, direction: 'Bullish',
    status: 'PASS', stockScore: 80, stockConfidence: 'PASS',
    stockBreakdown: { trend: 50, pullback: 50, trigger: 50, event: 50, volatility: 50 },
    contract: `${symbol}|100|2027-04-16|C`, contractScore: 70, contractConfidence: 'PASS',
    nextEventDays: null, nextEventLabel: null, stopCostPct, stopCostStatus: 'PASS',
  } as TradeCardData;
}

function show(candidates: TradeCardData[], checked: boolean) {
  useScanStore.setState({
    scanResult: { scan_id: 'x', timestamp: 't', rejected: [], candidates, identity_checked: checked },
    previousRun: undefined,
    context: { direction: 'Bullish', horizon: 'Swing (5–20d)' },
  } as never);
  render(<Step4Page />);
}

const table = () => screen.getByRole('table');
const order = () => within(table()).getAllByText(/^(BADCO|OKCO)$/).map((e) => e.textContent);

it('dashes a conflicting primary\'s STOP and sorts it last', () => {
  show([blockedCard(card('BADCO', 11)), checkedCard(card('OKCO', 44))], true);
  expect(table()).not.toHaveTextContent('11%');
  expect(table()).toHaveTextContent('44%');
  fireEvent.click(screen.getByRole('button', { name: /^stop/i }));
  expect(order()).toEqual(['OKCO', 'BADCO']);
});

it('an unverified scan keeps its STOP figures', () => {
  show([card('BADCO', 11), card('OKCO', 44)], false);
  expect(table()).toHaveTextContent('11%');
});
