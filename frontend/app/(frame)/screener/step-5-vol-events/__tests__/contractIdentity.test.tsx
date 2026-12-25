import '@testing-library/jest-dom';
import { render, screen, fireEvent } from '@testing-library/react';
import Step5Page from '../page';
import { useScanStore } from '@/lib/scanStore';
import { useIvThresholdsStore } from '@/lib/ivThresholdsStore';
import { useEventThresholdsStore } from '@/lib/eventThresholdsStore';
import type { TradeCardData } from '@/types/domain';
import { api } from '@/lib/api';
import { EVENT_SHIPPED, IV_SHIPPED, echoStoredThresholds } from '@/lib/testFixtures/thresholds';
import { blockedCard, checkedCard } from '../../../../../test-utils/identityFixtures';

/* #936 — a conflicting primary has no IV reading anywhere on the row. */

jest.mock('@/lib/api', () => ({ api: { getIvThresholds: jest.fn(), getEventThresholds: jest.fn() } }));
beforeEach(() => echoStoredThresholds(api as unknown as Parameters<typeof echoStoredThresholds>[0]));

const card = {
  symbol: 'TST', company: 'Test Co', price: 100, direction: 'Bullish',
  status: 'PASS', stockScore: 70, stockConfidence: 'PASS', stockBreakdown: {},
  nextEventDays: 60, nextEventLabel: 'Earnings',
  contract: 'TST|100|2026-12-01|C', contractScore: 70, contractConfidence: 'PASS',
  contractDetails: {
    strike: 100, expiry: '2026-12-01', right: 'C', mid: 1, delta: 0.45, theta: -0.05,
    ivRank: 67, iv: 41, ivPercentile: 88, dte: 90,
  },
} as unknown as TradeCardData;

function show(candidate: TradeCardData, checked: boolean) {
  useScanStore.setState({
    scanResult: { candidates: [candidate], rejected: [], scan_id: 'x', timestamp: '', identity_checked: checked },
    context: { direction: 'Bullish', horizon: 'Swing (21-45d)' },
  } as never);
  useIvThresholdsStore.setState({ thresholds: IV_SHIPPED, status: 'ready', error: null, overrides: {} });
  useEventThresholdsStore.setState({ thresholds: EVENT_SHIPPED, status: 'ready', error: null });
  const view = render(<Step5Page />);
  fireEvent.click(screen.getByRole('button', { name: /explain gate details/i }));
  return view;
}

const cellOf = (c: HTMLElement, name: string) => c.querySelector(`[data-cell="${name}"]`) as HTMLElement;
/** Every string a reader can get: text and hover titles. */
const readable = (c: HTMLElement) =>
  `${c.textContent} ${[...c.querySelectorAll('[title]')].map((e) => e.getAttribute('title')).join(' ')}`;

it('control: the clear row prints both readings', () => {
  const { container } = show(checkedCard(card), true);
  expect(cellOf(container, 'iv')).toHaveAttribute('data-iv-value', '67');
  expect(cellOf(container, 'pctl')).toHaveTextContent('88');
});

it('nulls IV and percentile everywhere for a conflicting primary', () => {
  const { container } = show(blockedCard(card), true);
  expect(cellOf(container, 'iv')).toHaveAttribute('data-iv-basis', 'none');
  expect(cellOf(container, 'iv')).toHaveAttribute('data-iv-value', '');
  expect(cellOf(container, 'pctl')).toHaveAttribute('data-value', '');
  expect(cellOf(container, 'pctl')).toHaveTextContent('—');
  expect(readable(container)).not.toMatch(/\b(67|88|41)(\.0)?\b/);
});

it('an unverified scan keeps its readings', () => {
  const { container } = show(card, false);
  expect(cellOf(container, 'iv')).toHaveAttribute('data-iv-value', '67');
  expect(cellOf(container, 'pctl')).toHaveTextContent('88');
});
