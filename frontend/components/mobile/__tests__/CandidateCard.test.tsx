/**
 * The "Order: ..." line on a result-list card (MOBILE-ORDER-BLOCK-REASONS T4, #978).
 * The server sends `order_hint` from the stored scan; the card prints its text as
 * sent, and with no usable hint it says to open the card for the live check.
 */
import { cleanup, render } from '@testing-library/react';
import { CandidateCard } from '../ScanJobs/CandidateCard';
import type { OrderHint, ScanCandidate } from '@/lib/mobile/scanJobs';

afterEach(cleanup);

const base: ScanCandidate = {
  symbol: 'AAPL', price: 190.5, score: 81, status: 'CAUTION', regime_alignment: 'Aligned', iv_rank: 42,
  event_days: 30, event_label: 'earnings', event_veto: false, reward_risk: 2.4, order_hint: null,
};

const orderLines = () => Array.from(document.querySelectorAll('article *'))
  .filter((node) => node.children.length === 0 && /^Order:/.test(node.textContent ?? ''))
  .map((node) => node.textContent);

it.each<[string, OrderHint]>([
  ['blocked', { state: 'blocked', code: 'bearish', text: 'blocked: server words for bearish' }],
  ['confirm', { state: 'confirm', code: 'reject_unconfirmed', text: 'needs your OK: rated REJECT' }],
  ['open_card with a code', { state: 'open_card', code: 'put_contract', text: 'own contract: server words; open the card to check the other contracts' }],
  ['open_card', { state: 'open_card', code: null, text: 'open the card for the live check' }],
  ['not_phone', { state: 'not_phone', code: null, text: 'not from the phone' }],
])('a %s hint prints one line with the server text', (_name, hint) => {
  render(<CandidateCard card={{ ...base, order_hint: hint }} />);
  expect(orderLines()).toEqual([`Order: ${hint.text}`]);
});

it.each<[string, unknown]>([
  ['null', null],
  ['missing (an older server)', undefined],
  ['an unknown state', { state: 'ready', code: null, text: 'ready to go' }],
  ['a text that is not a string', { state: 'blocked', code: 'bearish', text: 7 }],
])('a %s hint prints the open-the-card fallback', (_name, hint) => {
  render(<CandidateCard card={{ ...base, order_hint: hint as OrderHint | null }} />);
  expect(orderLines()).toEqual(['Order: open the card for the live check']);
});

it('makes no request', () => {
  const fetchSpy = jest.fn();
  window.fetch = fetchSpy as unknown as typeof window.fetch;
  render(<CandidateCard card={{ ...base, order_hint: { state: 'blocked', code: 'stale_run', text: 'blocked: x' } }} />);
  expect(fetchSpy).not.toHaveBeenCalled();
});
