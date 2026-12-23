/**
 * MOBILE-INCOME T3 (#1073): Income entries in Settings → Scheduled scans.
 */
import '@testing-library/jest-dom';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import SettingsPage from '../page';
import { api, type ScanScheduleEntry } from '@/lib/api';
import { useSearchProfilesStore } from '@/lib/searchProfilesStore';
import type { SearchProfile } from '@/types/searchProfile';
import { DEFAULT_CONFIDENCE_GATE, DEFAULT_FUNDAMENTALS_GATE, DEFAULT_SPREADS } from '@/lib/settingsStore';

jest.mock('@/lib/api', () => ({
  api: {
    getSchedulingTimezone: jest.fn(),
    getScheduledScanRunRetention: jest.fn(),
    getScanSchedule: jest.fn(),
    getScanScheduleEntryRuns: jest.fn(),
    updateScanScheduleEntry: jest.fn(),
    deleteScanScheduleEntry: jest.fn(),
    createScanScheduleEntry: jest.fn(),
    runScanScheduleEntryNow: jest.fn(),
    replaceSearchProfile: jest.fn(),
  },
  getRiskSettings: jest.fn().mockResolvedValue(undefined),
  saveRiskSettings: jest.fn().mockResolvedValue(undefined),
}));

const mockApi = api as jest.Mocked<typeof api>;

function incomeEntry(overrides?: Partial<ScanScheduleEntry>): ScanScheduleEntry {
  return {
    id: 'entry-income',
    label: 'Income · Monthly churn',
    mode: 'income',
    profile_id: 'income:monthly_churn',
    profile_name: 'Monthly churn',
    profile_synced_at: '2026-12-23T00:00:00Z',
    resolved_request: { mode: 'monthly_churn', beginner_only: false },
    pattern: 'fixed_time',
    enabled: true,
    days_of_week: [0, 1, 2, 3, 4],
    fire_time: '09:00',
    ...overrides,
  };
}

async function openScanSection(entries: ScanScheduleEntry[]) {
  mockApi.getScanSchedule.mockResolvedValue(entries);
  render(<SettingsPage />);
  fireEvent.click(screen.getByText('Scan'));
  if (entries.length) await screen.findByDisplayValue(entries[0].label);
  else await screen.findByText('No scheduled scans yet');
}

const lastUpdate = () => mockApi.updateScanScheduleEntry.mock.calls.at(-1)![1];

beforeEach(() => {
  jest.clearAllMocks();
  mockApi.getSchedulingTimezone.mockResolvedValue({ timezone: 'Europe/Berlin' } as never);
  mockApi.getScheduledScanRunRetention.mockResolvedValue({ scheduledScanRunRetentionDays: 90 } as never);
  mockApi.getScanScheduleEntryRuns.mockResolvedValue([]);
  mockApi.updateScanScheduleEntry.mockResolvedValue({} as never);
  mockApi.createScanScheduleEntry.mockResolvedValue({} as never);
  mockApi.replaceSearchProfile.mockResolvedValue({} as never);
  useSearchProfilesStore.setState({ profiles: [], staleScheduleEntryIds: [] });
});

describe('Settings → Scan — Income schedule entries', () => {
  it('"+ Add Income entry" creates an Income entry without any saved profile', async () => {
    await openScanSection([]);

    fireEvent.click(screen.getByRole('button', { name: '+ Add Income entry' }));

    await waitFor(() => expect(mockApi.createScanScheduleEntry).toHaveBeenCalledTimes(1));
    expect(mockApi.createScanScheduleEntry).toHaveBeenCalledWith({
      label: 'Income · Monthly churn',
      mode: 'income',
      profile_id: 'income:monthly_churn',
      profile_name: 'Monthly churn',
      profile_synced_at: expect.any(String),
      resolved_request: { mode: 'monthly_churn', beginner_only: false },
      pattern: 'fixed_time',
      enabled: true,
      days_of_week: [0, 1, 2, 3, 4],
      fire_time: '09:00',
    });
    expect(screen.queryByText(/No saved .* profile yet/)).not.toBeInTheDocument();
  });

  it('shows the Income tag, mode select and beginner checkbox, and no profile warning', async () => {
    useSearchProfilesStore.setState({ staleScheduleEntryIds: ['entry-income'] });
    await openScanSection([incomeEntry()]);

    expect(screen.getByText('Income')).toBeInTheDocument();
    const select = screen.getByLabelText('Income mode') as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => o.textContent)).toEqual(
      ['Monthly churn', 'Low-risk weekly', 'Set-and-forget', 'Aggressive assignment'],
    );
    expect(select.value).toBe('monthly_churn');
    expect(screen.getByLabelText('Beginner ETFs only')).not.toBeChecked();
    expect(screen.queryByText(/profile missing or deleted/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/may be out of date/i)).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue(/\(missing\)/)).not.toBeInTheDocument();
  });

  it('sends the new mode and beginner flag, and the default label follows them', async () => {
    await openScanSection([incomeEntry()]);

    fireEvent.change(screen.getByLabelText('Income mode'), { target: { value: 'set_and_forget' } });
    await waitFor(() => expect(mockApi.updateScanScheduleEntry).toHaveBeenCalledTimes(1));
    expect(lastUpdate()).toEqual(expect.objectContaining({
      label: 'Income · Set-and-forget',
      mode: 'income',
      profile_id: 'income:set_and_forget',
      profile_name: 'Set-and-forget',
      resolved_request: { mode: 'set_and_forget', beginner_only: false },
    }));
    expect(lastUpdate().profile_synced_at).not.toBe('2026-12-23T00:00:00Z');

    // Before the list is re-read: the second change keeps the first one.
    fireEvent.click(screen.getByLabelText('Beginner ETFs only'));
    await waitFor(() => expect(mockApi.updateScanScheduleEntry).toHaveBeenCalledTimes(2));
    expect(lastUpdate()).toEqual(expect.objectContaining({
      label: 'Income · Set-and-forget (beginner)',
      profile_id: 'income:set_and_forget',
      profile_name: 'Set-and-forget (beginner)',
      resolved_request: { mode: 'set_and_forget', beginner_only: true },
    }));
  });

  it('keeps a label the user typed when the mode changes', async () => {
    await openScanSection([incomeEntry({ label: 'My wheel' })]);

    fireEvent.change(screen.getByLabelText('Income mode'), { target: { value: 'low_risk_weekly' } });

    await waitFor(() => expect(mockApi.updateScanScheduleEntry).toHaveBeenCalledTimes(1));
    expect(lastUpdate()).toEqual(expect.objectContaining({
      label: 'My wheel', profile_name: 'Low-risk weekly',
    }));
    expect(screen.getByDisplayValue('My wheel')).toBeInTheDocument();
  });
});

describe('profile re-sync', () => {
  it('never pushes a profile into an Income entry', async () => {
    const profile: SearchProfile = {
      id: 'prof-1',
      name: 'Options profile',
      mode: 'options',
      createdAt: '2026-10-20T00:00:00Z',
      updatedAt: '2026-10-20T00:00:00Z',
      universe: { pick: 'SP500', customRaw: '', minPriceRaw: '', maxPriceRaw: '', minCapRaw: '', maxCapRaw: '', capUnit: 'B' },
      direction: 'Bullish',
      horizonPreset: 'Intraday',
      holdMin: 0,
      holdMax: 2,
      scanOverrides: {},
      scanSettings: {
        confidenceGate: DEFAULT_CONFIDENCE_GATE,
        fundamentalsGate: DEFAULT_FUNDAMENTALS_GATE,
        shortlistMaxCandidates: 10,
        spreads: DEFAULT_SPREADS,
      },
    };
    useSearchProfilesStore.setState({ profiles: [profile] });
    // The Income entry is listed first and names the same id: only the options one may be written.
    mockApi.getScanSchedule.mockResolvedValue([
      incomeEntry({ profile_id: 'prof-1' }),
      incomeEntry({ id: 'entry-options', mode: 'options', profile_id: 'prof-1' }),
    ]);

    await useSearchProfilesStore.getState().updateProfile('prof-1', profile);

    await waitFor(() => expect(mockApi.updateScanScheduleEntry).toHaveBeenCalled());
    expect(mockApi.updateScanScheduleEntry.mock.calls.map((c) => c[0])).toEqual(['entry-options']);
  });
});
