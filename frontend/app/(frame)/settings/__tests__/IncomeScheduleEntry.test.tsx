import '@testing-library/jest-dom';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import SettingsPage from '../page';
import { api, type ScanScheduleEntry } from '@/lib/api';
import { useSearchProfilesStore } from '@/lib/searchProfilesStore';
import type { SearchProfile } from '@/types/searchProfile';

// MOBILE-INCOME S1 (#1073): Income entries in Settings → Scheduled scans.

jest.mock('@/lib/scanScheduleResolve', () => ({
  resolveProfileToScanRequest: jest.fn(() => ({ resolved: true })),
  scheduleRiskIgnored: jest.fn(() => false),
}));

jest.mock('@/lib/api', () => ({
  api: {
    getSchedulingTimezone: jest.fn(),
    getScheduledScanRunRetention: jest.fn(),
    getScanSchedule: jest.fn(),
    getScanScheduleEntryRuns: jest.fn(),
    updateScanScheduleEntry: jest.fn(),
    createScanScheduleEntry: jest.fn(),
    replaceSearchProfile: jest.fn(),
  },
  getRiskSettings: jest.fn().mockResolvedValue(undefined),
  saveRiskSettings: jest.fn().mockResolvedValue(undefined),
}));

const mockApi = api as jest.Mocked<typeof api>;

function incomeEntry(over: Partial<ScanScheduleEntry> = {}): ScanScheduleEntry {
  return {
    id: 'inc-1',
    label: 'Income · Monthly churn',
    mode: 'income',
    profile_id: 'income:monthly_churn',
    profile_name: 'Monthly churn',
    profile_synced_at: '2026-12-01T00:00:00Z',
    resolved_request: { mode: 'monthly_churn', beginner_only: false },
    pattern: 'fixed_time',
    enabled: true,
    days_of_week: [0, 1, 2, 3, 4],
    fire_time: '09:00',
    ...over,
  };
}

async function renderScanSection(entries: ScanScheduleEntry[]) {
  mockApi.getScanSchedule.mockResolvedValue(entries);
  render(<SettingsPage />);
  fireEvent.click(screen.getByText('Scan'));
  if (entries.length) await screen.findByDisplayValue(entries[0].label);
}

beforeEach(() => {
  jest.clearAllMocks();
  mockApi.getSchedulingTimezone.mockResolvedValue({ timezone: 'Europe/Berlin' } as never);
  mockApi.getScheduledScanRunRetention.mockResolvedValue({ scheduledScanRunRetentionDays: 90 } as never);
  mockApi.getScanSchedule.mockResolvedValue([]);
  mockApi.getScanScheduleEntryRuns.mockResolvedValue([]);
  mockApi.updateScanScheduleEntry.mockResolvedValue({} as never);
  mockApi.createScanScheduleEntry.mockResolvedValue({} as never);
  mockApi.replaceSearchProfile.mockResolvedValue({} as never);
  useSearchProfilesStore.setState({ profiles: [], staleScheduleEntryIds: [] });
});

describe('Settings → Scheduled scans — Income entries (#1073)', () => {
  it('"+ Add Income entry" creates a monthly churn entry with no saved profile', async () => {
    await renderScanSection([]);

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
    expect(screen.queryByText(/profile yet/i)).not.toBeInTheDocument();
  });

  it('shows the Income controls and no profile picker or profile warnings', async () => {
    useSearchProfilesStore.setState({ staleScheduleEntryIds: ['inc-1'] });
    await renderScanSection([incomeEntry()]);

    expect(screen.getByText('Income')).toBeInTheDocument();
    expect(screen.getByLabelText('Income mode')).toHaveValue('monthly_churn');
    expect(screen.getByLabelText('Beginner ETFs only')).not.toBeChecked();
    expect(screen.queryByRole('option', { name: /\(missing\)/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/profile missing or deleted/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/may be out of date/i)).not.toBeInTheDocument();
  });

  it('changing the mode sends the new request and the label follows it', async () => {
    await renderScanSection([incomeEntry()]);

    fireEvent.change(screen.getByLabelText('Income mode'), { target: { value: 'set_and_forget' } });

    await waitFor(() => expect(mockApi.updateScanScheduleEntry).toHaveBeenCalledWith('inc-1', expect.objectContaining({
      label: 'Income · Set-and-forget',
      profile_id: 'income:set_and_forget',
      profile_name: 'Set-and-forget',
      resolved_request: { mode: 'set_and_forget', beginner_only: false },
    })));
  });

  it('changing the mode keeps a label the user typed', async () => {
    await renderScanSection([incomeEntry({ label: 'My wheel' })]);

    fireEvent.change(screen.getByLabelText('Income mode'), { target: { value: 'set_and_forget' } });

    await waitFor(() => expect(mockApi.updateScanScheduleEntry).toHaveBeenCalledWith('inc-1', expect.objectContaining({
      label: 'My wheel', profile_name: 'Set-and-forget',
    })));
  });

  it('ticking "Beginner ETFs only" sends beginner_only and names it', async () => {
    await renderScanSection([incomeEntry({
      label: 'Income · Set-and-forget',
      profile_id: 'income:set_and_forget',
      profile_name: 'Set-and-forget',
      resolved_request: { mode: 'set_and_forget', beginner_only: false },
    })]);

    fireEvent.click(screen.getByLabelText('Beginner ETFs only'));

    await waitFor(() => expect(mockApi.updateScanScheduleEntry).toHaveBeenCalledWith('inc-1', expect.objectContaining({
      label: 'Income · Set-and-forget',
      profile_id: 'income:set_and_forget',
      profile_name: 'Set-and-forget (beginner)',
      resolved_request: { mode: 'set_and_forget', beginner_only: true },
    })));
  });

  it('a profile re-sync never writes an Income entry', async () => {
    const profile = { id: 'p1', name: 'P', mode: 'options' } as unknown as SearchProfile;
    useSearchProfilesStore.setState({ profiles: [profile] });
    // The Income entry carries the profile's id on purpose: only the mode keeps it out.
    mockApi.getScanSchedule.mockResolvedValue([
      incomeEntry({ profile_id: 'p1' }),
      incomeEntry({ id: 'opt-1', mode: 'options', profile_id: 'p1' }),
    ]);

    await useSearchProfilesStore.getState().updateProfile('p1', {
      ...profile, scanOverrides: {},
    } as never);

    await waitFor(() => expect(mockApi.updateScanScheduleEntry).toHaveBeenCalledWith('opt-1', expect.anything()));
    expect(mockApi.updateScanScheduleEntry).not.toHaveBeenCalledWith('inc-1', expect.anything());
  });
});
