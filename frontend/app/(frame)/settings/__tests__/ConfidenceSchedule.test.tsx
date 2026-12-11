import '@testing-library/jest-dom';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import SettingsPage from '../page';
import {
  getConfidenceSchedule, saveConfidenceSchedule, triggerConfidenceRun, getConfidenceStatus,
} from '@/lib/api';

// OPTIONS-CONFIDENCE-NIGHTLY T3 (#856): Settings -> Data "Options confidence" schedule.

jest.mock('@/lib/api', () => ({
  api: {
    getSchedulingTimezone: jest.fn().mockResolvedValue({ timezone: 'America/New_York' }),
    putSchedulingTimezone: jest.fn().mockResolvedValue({ timezone: 'America/New_York' }),
    getScheduledScanRunRetention: jest.fn().mockResolvedValue({ scheduledScanRunRetentionDays: 90 }),
    saveScheduledScanRunRetention: jest.fn().mockResolvedValue({ scheduledScanRunRetentionDays: 90 }),
    getScanSchedule: jest.fn().mockResolvedValue([]),
    getScanScheduleEntryRuns: jest.fn().mockResolvedValue([]),
  },
  getRiskSettings: jest.fn().mockResolvedValue(undefined),
  saveRiskSettings: jest.fn().mockResolvedValue(undefined),
  getHistoryRetention: jest.fn().mockResolvedValue({ tradeRetentionDays: 365, scanRetentionDays: 30 }),
  saveHistoryRetention: jest.fn().mockResolvedValue({ tradeRetentionDays: 365, scanRetentionDays: 30 }),
  getIngestionSchedule: jest.fn().mockResolvedValue({ enabled: false, time: '01:00', next_run: null }),
  saveIngestionSchedule: jest.fn().mockResolvedValue({ enabled: false, time: '01:00', next_run: null }),
  triggerIngestionNow: jest.fn(),
  getIngestionStatus: jest.fn().mockResolvedValue({ status: 'idle' }),
  getEdgarSchedule: jest.fn().mockResolvedValue({ enabled: false, time: '04:00', next_run: null }),
  saveEdgarSchedule: jest.fn(),
  triggerEdgarPrefetch: jest.fn(),
  getSp500Schedule: jest.fn().mockResolvedValue({ enabled: false, time: '16:30', next_run: null }),
  saveSp500Schedule: jest.fn(),
  triggerSp500Update: jest.fn(),
  getTuningSchedule: jest.fn().mockResolvedValue({ enabled: false, time: '05:00', next_run: null, days_of_week: [5] }),
  saveTuningSchedule: jest.fn(),
  startTuningJob: jest.fn(),
  getTuningJob: jest.fn().mockResolvedValue(null),
  getTuningJobCount: jest.fn().mockResolvedValue({ count: 0 }),
  clearTuningJobs: jest.fn(),
  adoptStrategyParams: jest.fn(),
  getConfidenceSchedule: jest.fn(),
  saveConfidenceSchedule: jest.fn(),
  triggerConfidenceRun: jest.fn(),
  getConfidenceStatus: jest.fn(),
}));

const SCHEDULE = {
  enabled: true, time: '11:30', next_run: '2026-12-12T11:30:00+01:00', timezone: 'Europe/Berlin',
  next_run_et: '2026-12-12T05:30:00-05:00', time_et: '05:30',
};
const IDLE = { status: 'idle', total: 0, done: 0, failed: 0, no_data: 0, current_symbol: null, started_at: null, elapsed_secs: 0 };

beforeEach(() => {
  jest.clearAllMocks();
  (getConfidenceSchedule as jest.Mock).mockResolvedValue(SCHEDULE);
  (saveConfidenceSchedule as jest.Mock).mockResolvedValue({ ok: true, ...SCHEDULE });
  (triggerConfidenceRun as jest.Mock).mockResolvedValue({ status: 'started' });
  (getConfidenceStatus as jest.Mock).mockResolvedValue(IDLE);
});

function openData() {
  fireEvent.click(screen.getByText('Data', { selector: 'span, div, p' }));
}

test('renders the Options confidence section, daily, no day picker, with ET lines', async () => {
  render(<SettingsPage />);
  openData();
  expect(await screen.findByText('Options confidence')).toBeInTheDocument();
  await waitFor(() => expect(screen.getAllByText(/New York time \(ET\)/).length).toBeGreaterThan(0));
  expect(screen.getByText(/New York time \(ET\): 05:30/)).toBeInTheDocument();
  // next run in New York zone with a short zone name
  expect(screen.getByText(/EST/)).toBeInTheDocument();
  // daily only: no day picker inside this section
  expect(screen.getByTestId('confidence-schedule')).not.toHaveTextContent('Active days');
});

test('save posts enabled and time', async () => {
  render(<SettingsPage />);
  openData();
  await screen.findByText('Options confidence');
  await waitFor(() => expect(getConfidenceSchedule).toHaveBeenCalled());
  const section = screen.getByTestId('confidence-schedule');
  const saveBtn = section.querySelector('button')!;
  await waitFor(() => expect(saveBtn).toBeEnabled());
  fireEvent.click(Array.from(section.querySelectorAll('button')).find(b => /Save schedule/.test(b.textContent ?? ''))!);
  await waitFor(() => expect(saveConfidenceSchedule).toHaveBeenCalledWith({ enabled: true, time: '11:30' }));
});

test('Run now calls the run endpoint and shows the status', async () => {
  (getConfidenceStatus as jest.Mock).mockResolvedValue({ ...IDLE, status: 'running', total: 500, done: 120, current_symbol: 'AAPL' });
  render(<SettingsPage />);
  openData();
  await screen.findByText('Options confidence');
  const section = screen.getByTestId('confidence-schedule');
  fireEvent.click(Array.from(section.querySelectorAll('button')).find(b => /Run now/.test(b.textContent ?? ''))!);
  await waitFor(() => expect(triggerConfidenceRun).toHaveBeenCalledTimes(1));
  expect(await screen.findByText(/Running: 120 of 500/)).toBeInTheDocument();
});

test('a busy run (409) shows the failure and not "Started"', async () => {
  (triggerConfidenceRun as jest.Mock).mockRejectedValue(new Error('API → 409'));
  render(<SettingsPage />);
  openData();
  await screen.findByText('Options confidence');
  const section = screen.getByTestId('confidence-schedule');
  fireEvent.click(Array.from(section.querySelectorAll('button')).find(b => /Run now/.test(b.textContent ?? ''))!);
  await waitFor(() => expect(screen.getByText(/Failed/)).toBeInTheDocument());
  expect(screen.queryByText('Started')).toBeNull();
});
