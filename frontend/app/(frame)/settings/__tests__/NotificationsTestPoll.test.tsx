import '@testing-library/jest-dom';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { useConfigHealthStore } from '@/lib/configHealthStore';
import { api } from '@/lib/api';
import SettingsPage from '../page';

jest.mock('@/lib/api', () => ({
  api: {
    postCredentials: jest.fn().mockResolvedValue(undefined),
    getLastScan: jest.fn().mockResolvedValue(null),
    getLastStockScan: jest.fn().mockResolvedValue(null),
    getConfigHealth: jest.fn().mockResolvedValue({ ok: true, pid: 1, errors: [], stale: [], warnings: [], delivery: [], checked: [], not_checked: [] }),
  },
  getRiskSettings: jest.fn().mockResolvedValue(null),
  saveRiskSettings: jest.fn().mockResolvedValue(undefined),
  getHistoryRetention: jest.fn().mockResolvedValue({ historyRetentionYears: 10 }),
  saveHistoryRetention: jest.fn().mockResolvedValue(undefined),
}));

const getConfigHealth = api.getConfigHealth as jest.Mock;
const INITIAL_STATE = { ...useConfigHealthStore.getState() };

describe('Settings > Notifications test button re-polls config health (#1017)', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    getConfigHealth.mockClear();
    useConfigHealthStore.setState(INITIAL_STATE, true);
  });

  afterEach(() => {
    global.fetch = originalFetch;
    jest.restoreAllMocks();
    useConfigHealthStore.setState(INITIAL_STATE, true);
  });

  function mockFetchWithTestResult(testOk: boolean, detail?: string) {
    global.fetch = jest.fn().mockImplementation((url: string) => {
      if (url.endsWith('/settings/notifications')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            gmail: { enabled: true, to: 'a@b.com', smtp_user: 'a@b.com' },
            telegram: { enabled: true, chat_id: '123' },
          }),
        });
      }
      if (url.endsWith('/alerts/notifications/test')) {
        return Promise.resolve({
          ok: testOk,
          status: testOk ? 200 : 500,
          json: async () => (testOk ? { status: 'sent' } : { detail: detail ?? 'boom' }),
        });
      }
      return Promise.resolve({ ok: true, json: async () => ({}) });
    }) as unknown as typeof fetch;
  }

  it('calls configHealthStore.poll() immediately after a successful test POST', async () => {
    mockFetchWithTestResult(true);
    const pollSpy = jest.spyOn(useConfigHealthStore.getState(), 'poll');

    render(<SettingsPage />);
    fireEvent.click(screen.getByRole('button', { name: /notifications/i }));
    const btn = await screen.findByRole('button', { name: 'Send test email' });
    fireEvent.click(btn);

    await waitFor(() => expect(screen.getAllByText('Test sent successfully').length).toBeGreaterThan(0));
    expect(pollSpy).toHaveBeenCalledTimes(1);
    expect(getConfigHealth).toHaveBeenCalledTimes(1);
  });

  it('does NOT call configHealthStore.poll() when the test POST fails', async () => {
    mockFetchWithTestResult(false, 'auth failed');
    const pollSpy = jest.spyOn(useConfigHealthStore.getState(), 'poll');

    render(<SettingsPage />);
    fireEvent.click(screen.getByRole('button', { name: /notifications/i }));
    const btn = await screen.findByRole('button', { name: 'Send test message' });
    fireEvent.click(btn);

    await waitFor(() => expect(screen.getAllByText('Failed: auth failed').length).toBeGreaterThan(0));
    expect(pollSpy).not.toHaveBeenCalled();
    expect(getConfigHealth).not.toHaveBeenCalled();
  });
});
