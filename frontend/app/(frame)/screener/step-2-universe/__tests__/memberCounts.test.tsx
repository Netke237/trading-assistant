/**
 * INDEX-LISTS-AUTO-UPDATE T5 (plan 3.9): the Step 2 universe cards show the member counts the
 * backend reports, not numbers typed into the page. Until they arrive (or if they cannot be read)
 * the card says so with a dash; it never shows a made-up count.
 */
import '@testing-library/jest-dom';
import { act, render, screen, within } from '@testing-library/react';
import Step2Page from '../page';
import { api, getIndexListStatus } from '@/lib/api';

jest.mock('@/lib/api', () => ({
  api: {
    getRegime: jest.fn(),
    getSectors: jest.fn().mockResolvedValue([]),
    getIndexChanges: jest.fn().mockResolvedValue([]),
    getHistoryPrefetchStatus: jest.fn().mockResolvedValue({
      status: 'idle', total: 0, done: 0, failed: 0, current_symbol: null, elapsed_secs: 0,
    }),
    startHistoryPrefetch: jest.fn(),
  },
  getLastDataRefresh: jest.fn().mockResolvedValue({ last_refresh: null }),
  getIndexListStatus: jest.fn(),
}));

const status = getIndexListStatus as jest.Mock;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const card = (label: string) => screen.getByText(label, { exact: true }).closest('button')!;

const OK = (sp: number | null, ndx: number | null, dow: number | null) => ({
  lists: {
    sp500: { count: sp, source: 'runtime', error: null },
    ndx100: { count: ndx, source: 'runtime', error: null },
    dow30: { count: dow, source: 'seed', error: null },
  },
});

describe('Step 2 universe cards: member counts come from the backend', () => {
  beforeEach(() => {
    status.mockReset();
    (api.getSectors as jest.Mock).mockResolvedValue([]);
  });

  it('shows the counts the backend reports (not 503 / 100 / 30)', async () => {
    status.mockResolvedValue(OK(498, 101, 28));
    render(<Step2Page />);
    await flush();
    expect(within(card('S&P 500')).getByText('498 symbols')).toBeInTheDocument();
    expect(within(card('Nasdaq-100')).getByText('101 symbols')).toBeInTheDocument();
    expect(within(card('Dow 30')).getByText('28 symbols')).toBeInTheDocument();
    expect(screen.queryByText('503 symbols')).not.toBeInTheDocument();
  });

  it('shows a dash, not a typed number, until the counts arrive', async () => {
    status.mockReturnValue(new Promise(() => {}));
    render(<Step2Page />);
    await flush();
    for (const label of ['S&P 500', 'Nasdaq-100', 'Dow 30']) {
      expect(within(card(label)).getByText('—')).toBeInTheDocument();
    }
    expect(screen.queryByText(/503|100 symbols|30 symbols/)).not.toBeInTheDocument();
  });

  it('shows a dash for a list the backend cannot read and keeps the others', async () => {
    status.mockResolvedValue(OK(498, null, 30));
    render(<Step2Page />);
    await flush();
    expect(within(card('S&P 500')).getByText('498 symbols')).toBeInTheDocument();
    expect(within(card('Nasdaq-100')).getByText('—')).toBeInTheDocument();
  });

  it('shows dashes when the request fails', async () => {
    status.mockRejectedValue(new Error('backend down'));
    render(<Step2Page />);
    await flush();
    expect(within(card('S&P 500')).getByText('—')).toBeInTheDocument();
  });
});
