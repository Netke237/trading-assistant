import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { WatchStar } from '@/components/atoms/WatchStar';
import { useWatchlistStore } from '@/lib/watchlistStore';
import { api } from '@/lib/api';

jest.mock('@/lib/api', () => ({
  api: {
    getWatchlist: jest.fn(),
    addWatchlist: jest.fn(),
    removeWatchlist: jest.fn(),
  },
}));

const mocked = api as unknown as {
  addWatchlist: jest.Mock;
  removeWatchlist: jest.Mock;
};

describe('WatchStar', () => {
  beforeEach(() => {
    mocked.addWatchlist.mockReset().mockResolvedValue({ symbol: 'AAPL' });
    mocked.removeWatchlist.mockReset().mockResolvedValue(undefined);
    useWatchlistStore.setState({ added: [], loaded: true, error: false });
  });

  it('renders not-watched before any load without crashing', () => {
    useWatchlistStore.setState({ added: [], loaded: false });
    render(<WatchStar symbol="AAPL" />);
    expect(screen.getByRole('button', { name: /add aapl to watchlist/i })).toHaveAttribute('aria-pressed', 'false');
  });

  it('add calls the backend and stays on', async () => {
    render(<WatchStar symbol="AAPL" />);
    fireEvent.click(screen.getByRole('button'));
    expect(mocked.addWatchlist).toHaveBeenCalledWith('AAPL');
    await waitFor(() => expect(screen.getByRole('button')).toHaveAttribute('aria-pressed', 'true'));
  });

  it('add reverts when the backend fails', async () => {
    mocked.addWatchlist.mockRejectedValue(new Error('down'));
    render(<WatchStar symbol="AAPL" />);
    fireEvent.click(screen.getByRole('button'));
    await waitFor(() => expect(useWatchlistStore.getState().error).toBe(true));
    expect(screen.getByRole('button')).toHaveAttribute('aria-pressed', 'false');
    expect(useWatchlistStore.getState().added).toEqual([]);
  });

  it('remove calls the backend and reverts when it fails', async () => {
    useWatchlistStore.setState({ added: ['AAPL'] });
    mocked.removeWatchlist.mockRejectedValue(new Error('down'));
    render(<WatchStar symbol="AAPL" />);
    fireEvent.click(screen.getByRole('button'));
    expect(mocked.removeWatchlist).toHaveBeenCalledWith('AAPL');
    await waitFor(() => expect(useWatchlistStore.getState().error).toBe(true));
    expect(screen.getByRole('button')).toHaveAttribute('aria-pressed', 'true');
  });
});
