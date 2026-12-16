import { render, screen } from '@testing-library/react';
import { EarningsFlag } from '.';
import { useScanStore } from '@/lib/scanStore';
import type { TradeCardData } from '@/types/domain';

beforeEach(() => {
  useScanStore.setState({
    context: null,
    scanResult: {
      timestamp: new Date().toISOString(),
      event_window: { reject_days: 30, caution_days: 60, veto_days: 30, hold_caution_days: 105 },
    } as never,
  });
});

const card = (nextEventLabel: string) =>
  ({ earningsDays: 34, earningsHold: true, nextEventLabel }) as unknown as TradeCardData;

it('states the earnings distance when a nearer dividend is the date shown beside it', () => {
  render(<EarningsFlag card={card('Dividend')} />);
  expect(screen.getByRole('img')).toHaveTextContent('ERN 34d');
});

it('stays "ERN" when the date beside it already is the earnings date', () => {
  render(<EarningsFlag card={card('Earnings')} />);
  expect(screen.getByRole('img').textContent).toBe('ERN');
});
