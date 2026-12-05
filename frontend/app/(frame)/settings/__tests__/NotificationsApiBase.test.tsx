import '@testing-library/jest-dom';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import SettingsPage from '../page';

// Mock API calls so SettingsPage can mount without network calls
jest.mock('@/lib/api', () => ({
  api: {
    postCredentials: jest.fn().mockResolvedValue(undefined),
    getLastScan: jest.fn().mockResolvedValue(null),
    getLastStockScan: jest.fn().mockResolvedValue(null),
  },
  getRiskSettings: jest.fn().mockResolvedValue(null),
  saveRiskSettings: jest.fn().mockResolvedValue(undefined),
  getHistoryRetention: jest.fn().mockResolvedValue({ historyRetentionYears: 10 }),
  saveHistoryRetention: jest.fn().mockResolvedValue(undefined),
}));

describe('Settings page — Notifications reads the backend address at use time (#759)', () => {
  const originalFetch = global.fetch;
  const originalEnv = process.env.NEXT_PUBLIC_API_URL;

  beforeEach(() => {
    delete process.env.NEXT_PUBLIC_API_URL;
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({}),
    } as unknown as Response);
  });

  afterEach(() => {
    setApiBase(null);
    global.fetch = originalFetch;
    if (originalEnv !== undefined) process.env.NEXT_PUBLIC_API_URL = originalEnv;
  });

  async function openNotifications() {
    render(<SettingsPage />);
    fireEvent.click(screen.getByRole('button', { name: /notifications/i }));
  }

  test('loads from the default address', async () => {
    await openNotifications();
    await waitFor(() =>
      expect(global.fetch).toHaveBeenCalledWith('http://localhost:8000/settings/notifications'));
  });

  test('loads from an address set after import', async () => {
    setApiBase('https://api.example.test');
    await openNotifications();
    await waitFor(() =>
      expect(global.fetch).toHaveBeenCalledWith('https://api.example.test/settings/notifications'));
  });
});
