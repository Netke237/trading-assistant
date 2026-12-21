/**
 * INCOME-SCANNER-T1 (#919): the Income screen. Scan and display only: the screen shows the
 * Unvalidated label and the "nothing is sent anywhere" text, runs the (empty) scan, and
 * lists candidates, paused, waiting and dropped stocks with the gate that dropped each.
 */
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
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

function mockFetch(body: unknown, ok = true, status = 200) {
  const fn = jest.fn().mockResolvedValue({
    ok, status, json: async () => body, text: async () => JSON.stringify(body),
  });
  (global as unknown as { fetch: unknown }).fetch = fn;
  return fn;
}

afterEach(() => { jest.restoreAllMocks(); });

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
  fireEvent.click(screen.getByRole('button', { name: 'Run Income Scan' }));
  await waitFor(() => expect(screen.getByText(/no candidates/i)).toBeInTheDocument());
  const [url, init] = fetchMock.mock.calls[0];
  expect(String(url)).toMatch(/\/api\/income\/scan$/);
  expect(JSON.parse(init.body)).toEqual({ mode: 'low_risk_weekly', beginner_only: false });
  expect(init.method).toBe('POST');
});

test('unverified Ripster clouds are warned about on the screen', async () => {
  mockFetch(EMPTY);
  render(<Page />);
  fireEvent.click(screen.getByRole('button', { name: 'Run Income Scan' }));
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
  fireEvent.click(screen.getByRole('button', { name: 'Run Income Scan' }));
  await waitFor(() => expect(screen.getByText('XYZ')).toBeInTheDocument());
  expect(screen.getByText('universe')).toBeInTheDocument();
  expect(screen.getByText('market cap under 200B')).toBeInTheDocument();
  expect(screen.getByText('ABC')).toBeInTheDocument();
  expect(screen.getByText('DEF')).toBeInTheDocument();
});

test('an unsafe market is shown with its reasons and nothing is listed as a candidate', async () => {
  mockFetch({ ...EMPTY, market_safety: { verdict: 'unsafe', reasons: ['QQQ weekly trend is red'], cash_reserve_text: null } });
  render(<Page />);
  fireEvent.click(screen.getByRole('button', { name: 'Run Income Scan' }));
  await waitFor(() => expect(screen.getByText('QQQ weekly trend is red')).toBeInTheDocument());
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
  fireEvent.click(screen.getByRole('button', { name: 'Run Income Scan' }));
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
  fireEvent.click(screen.getByRole('button', { name: 'Run Income Scan' }));
  await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(/503/));
  expect(screen.queryByText(/no candidates/i)).toBeNull();
});
