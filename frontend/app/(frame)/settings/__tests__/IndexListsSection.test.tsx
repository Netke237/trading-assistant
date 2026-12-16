import '@testing-library/jest-dom';
import { act, render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import SettingsPage from '../page';
import {
  getSp500Schedule, saveSp500Schedule, triggerSp500Update, previewIndexLists, applyIndexLists, getIndexListReport,
  type IndexListPreview, type IndexListReport,
} from '@/lib/api';

// INDEX-LISTS-AUTO-UPDATE T5 (plan 3.6-3.8): the "Index lists and volume" section of Settings > Data:
// zone choice, days, membership switch, next run in Berlin AND New York time, the last report incl. held
// changes, Preview and Apply (behind a confirm dialog), and the corrected blurb.

jest.mock('@/lib/api', () => ({
  api: {
    getSchedulingTimezone: jest.fn().mockResolvedValue({ timezone: 'Asia/Tokyo' }),
    putSchedulingTimezone: jest.fn(),
    getScheduledScanRunRetention: jest.fn().mockResolvedValue({ scheduledScanRunRetentionDays: 90 }),
    saveScheduledScanRunRetention: jest.fn(),
    getScanSchedule: jest.fn().mockResolvedValue([]),
    getScanScheduleEntryRuns: jest.fn().mockResolvedValue([]),
  },
  getRiskSettings: jest.fn().mockResolvedValue(undefined),
  saveRiskSettings: jest.fn(),
  getHistoryRetention: jest.fn().mockResolvedValue({ tradeRetentionDays: 365, scanRetentionDays: 30 }),
  saveHistoryRetention: jest.fn(),
  getConfidenceSchedule: jest.fn().mockResolvedValue({ enabled: false, time: '05:30', next_run: null, timezone: 'America/New_York', next_run_et: null, time_et: '05:30' }),
  saveConfidenceSchedule: jest.fn(),
  triggerConfidenceRun: jest.fn(),
  getConfidenceStatus: jest.fn().mockResolvedValue({ status: 'idle', total: 0, done: 0, failed: 0, no_data: 0, current_symbol: null, started_at: null, elapsed_secs: 0 }),
  getIngestionSchedule: jest.fn().mockResolvedValue({ enabled: false, time: '01:00', next_run: null }),
  saveIngestionSchedule: jest.fn(),
  triggerIngestionNow: jest.fn(),
  getIngestionStatus: jest.fn().mockRejectedValue(new Error('n/a')),
  getEdgarSchedule: jest.fn().mockResolvedValue({ enabled: false, time: '04:00', next_run: null }),
  saveEdgarSchedule: jest.fn(),
  triggerEdgarPrefetch: jest.fn(),
  getSp500Schedule: jest.fn(),
  saveSp500Schedule: jest.fn(),
  triggerSp500Update: jest.fn(),
  getIndexListReport: jest.fn(),
  previewIndexLists: jest.fn(),
  applyIndexLists: jest.fn(),
  getTuningSchedule: jest.fn().mockResolvedValue({ enabled: false, time: '05:00', next_run: null, days_of_week: [5] }),
  saveTuningSchedule: jest.fn(),
  startTuningJob: jest.fn(),
  getTuningJob: jest.fn().mockResolvedValue(null),
  getTuningJobCount: jest.fn().mockResolvedValue({ count: 0 }),
  clearTuningJobs: jest.fn(),
  adoptStrategyParams: jest.fn(),
}));

const getSchedule = getSp500Schedule as jest.Mock;
const saveSchedule = saveSp500Schedule as jest.Mock;
const trigger = triggerSp500Update as jest.Mock;
const preview = previewIndexLists as jest.Mock;
const apply = applyIndexLists as jest.Mock;
const report = getIndexListReport as jest.Mock;

const SCHEDULE = {
  enabled: true, time: '04:00', days_of_week: [0, 1, 2, 3, 4, 5, 6], timezone: null, membership_enabled: true,
  next_run: '2026-12-17T03:00:00+00:00',     // 04:00 in Berlin, 22:00 the evening before in New York
};

const REPORT: IndexListReport = {
  last_run: {
    mode: 'scheduled', started_at: '2026-12-16T03:00:00+00:00', finished_at: '2026-12-16T03:04:00+00:00',
    ok: true, error: null,
    membership: {
      ran: true, error: null, lists: {
        sp500: { status: 'held', added: ['NVDA', 'SHW'], removed: ['WBA'], reason: '3 changes, over the limit of 2; needs manual approval', sector_changes: 0 },
        ndx100: { status: 'applied', added: ['PLTR'], removed: [], reason: '', sector_changes: 0 },
        dow30: { status: 'unchanged', added: [], removed: [], reason: '', sector_changes: 0 },
      },
    },
    volume: { status: 'done', updated: 498, error: null },
    follow_up: { symbols: ['PLTR'], ingestion: 'started', fundamentals: 'started' },
    notification: 'sent',
  },
  last_skip: null,
};

const PREVIEW: IndexListPreview = {
  id: 'abc123', created_at: '2026-12-16T10:00:00+00:00', expires_at: '2026-12-17T10:00:00+00:00',
  lists: {
    sp500: { status: 'preview', added: ['NVDA', 'SHW'], removed: ['WBA'], reason: '', current_count: 503, fetched_count: 504, limit: 20, over_limit: false },
    ndx100: { status: 'preview', added: [], removed: [], reason: '', current_count: 101, fetched_count: 101, limit: 12, over_limit: false },
    dow30: { status: 'rejected', added: [], removed: [], reason: 'FetchRejected: dow30: 29 rows, expected exactly 30', current_count: 30, fetched_count: null, limit: 4, over_limit: false },
  },
};

async function openSection() {
  render(<SettingsPage />);
  fireEvent.click(screen.getByText('Data', { selector: 'span, div, p' }));
  await screen.findByText('Index lists and volume');
  await waitFor(() => expect(getSchedule).toHaveBeenCalled());
}

const sectionRow = (label: string) => screen.getByText(label, { exact: true }).closest('div')!.parentElement!;

beforeEach(() => {
  jest.clearAllMocks();
  getSchedule.mockResolvedValue({ ...SCHEDULE });
  saveSchedule.mockImplementation(async (s) => ({ ...SCHEDULE, ...s }));
  report.mockResolvedValue(REPORT);
  trigger.mockResolvedValue({ status: 'started' });
});

// Other sections (e.g. Confidence) have their own Save/Run buttons: take the first one that follows this section's heading.
function firstButtonAfterHeading(name: string): HTMLElement {
  const heading = screen.getByText('Index lists and volume');
  const after = screen.getAllByRole('button', { name }).filter((b) => heading.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
  return after[0];
}

test('the section is "Index lists and volume" and no longer says to run after market close', async () => {
  await openSection();
  expect(screen.queryByText(/Run after market close/)).not.toBeInTheDocument();
  expect(screen.queryByText(/S&P 500 list update/)).not.toBeInTheDocument();
});

test('the next run is shown in Berlin and in New York time', async () => {
  await openSection();
  const berlin = await screen.findByTestId('next-run-berlin');
  await waitFor(() => expect(berlin).toHaveTextContent('04:00'));
  expect(berlin).toHaveTextContent(/Berlin/);
  expect(screen.getByTestId('next-run-new-york')).toHaveTextContent('22:00');
  expect(screen.getByTestId('next-run-new-york')).toHaveTextContent(/New York/);
});

test('with no next run both clocks show a dash', async () => {
  getSchedule.mockResolvedValue({ ...SCHEDULE, enabled: false, next_run: null });
  await openSection();
  await waitFor(() => expect(screen.getByTestId('next-run-berlin')).toHaveTextContent('—'));
  expect(screen.getByTestId('next-run-new-york')).toHaveTextContent('—');
});

test('zone, days and the membership switch are saved with the schedule', async () => {
  await openSection();
  const zone = await screen.findByLabelText('Time zone of the run time');
  expect(zone).toHaveValue('');                                  // operator setting
  expect(within(zone).getAllByRole('option').map((o) => o.textContent)).toEqual([
    'Operator setting (Scan → Operator timezone)', 'Berlin (Europe/Berlin)', 'New York (America/New_York)',
  ]);
  fireEvent.change(zone, { target: { value: 'America/New_York' } });
  fireEvent.click(screen.getByLabelText('Sat'));                 // untick Saturday
  fireEvent.click(screen.getByLabelText('Sun'));
  fireEvent.click(screen.getByRole('switch', { name: 'Update list membership' }));
  await act(async () => { fireEvent.click(firstButtonAfterHeading('Save schedule')); });
  await waitFor(() => expect(saveSchedule).toHaveBeenCalledTimes(1));
  expect(saveSchedule).toHaveBeenCalledWith({
    enabled: true, time: '04:00', days_of_week: [0, 1, 2, 3, 4], timezone: 'America/New_York', membership_enabled: false,
  });
});

test('a schedule from an older backend without the new fields still loads with the defaults', async () => {
  getSchedule.mockResolvedValue({ enabled: true, time: '16:30', next_run: null });
  await openSection();
  expect(await screen.findByLabelText('Time zone of the run time')).toHaveValue('');
  expect(screen.getByRole('switch', { name: 'Update list membership' })).toHaveAttribute('aria-checked', 'true');
  expect(screen.getByLabelText('Sun')).toBeChecked();
});

test('the last report shows each list, the held change and the volume result', async () => {
  await openSection();
  const box = await screen.findByRole('region', { name: 'Last index list run' });
  expect(within(box).getByText(/S&P 500/)).toBeInTheDocument();
  expect(within(box).getByText(/held/i)).toBeInTheDocument();
  expect(within(box).getByText(/NVDA, SHW/)).toBeInTheDocument();          // would add
  expect(within(box).getByText(/WBA/)).toBeInTheDocument();                // would remove
  expect(within(box).getByText(/over the limit of 2/)).toBeInTheDocument();
  expect(within(box).getByText(/PLTR/)).toBeInTheDocument();
  expect(within(box).getByText(/498/)).toBeInTheDocument();
});

test('a skipped run is shown next to the report', async () => {
  report.mockResolvedValue({ ...REPORT, last_skip: { mode: 'scheduled', at: '2026-12-16T03:00:00+00:00', reason: 'skipped, lock busy: a script' } });
  await openSection();
  expect(await screen.findByText(/skipped, lock busy: a script/)).toBeInTheDocument();
});

test('a report that cannot be read says so and shows no numbers', async () => {
  report.mockRejectedValue(new Error('API → 500'));
  await openSection();
  expect(await screen.findByText(/Last run report unavailable/)).toBeInTheDocument();
  expect(screen.queryByRole('region', { name: 'Last index list run' })).not.toBeInTheDocument();
});

test('no report yet says so', async () => {
  report.mockResolvedValue({ last_run: null, last_skip: null });
  await openSection();
  expect(await screen.findByText(/No run recorded yet/)).toBeInTheDocument();
});

test('Run now still starts the pipeline and refreshes the report', async () => {
  await openSection();
  await screen.findByRole('region', { name: 'Last index list run' });
  const before = report.mock.calls.length;
  await act(async () => { fireEvent.click(firstButtonAfterHeading('Run now')); });
  expect(trigger).toHaveBeenCalledTimes(1);
  await waitFor(() => expect(screen.getByText('Started')).toBeInTheDocument());
  await waitFor(() => expect(report.mock.calls.length).toBeGreaterThan(before));
});

test('Preview shows the adds and removes and a rejected list; Apply stays off until there is a preview', async () => {
  preview.mockResolvedValue(PREVIEW);
  await openSection();
  expect(screen.getByRole('button', { name: 'Apply previewed changes' })).toBeDisabled();
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Preview changes' })); });
  const box = await screen.findByRole('region', { name: 'Preview of the index list changes' });
  expect(within(box).getByText(/NVDA, SHW/)).toBeInTheDocument();
  expect(within(box).getByText(/WBA/)).toBeInTheDocument();
  expect(within(box).getByText(/29 rows, expected exactly 30/)).toBeInTheDocument();
  expect(apply).not.toHaveBeenCalled();
  expect(screen.getByRole('button', { name: 'Apply previewed changes' })).toBeEnabled();
});

test('Apply asks first; Cancel applies nothing, Confirm applies the previewed id', async () => {
  preview.mockResolvedValue(PREVIEW);
  apply.mockResolvedValue({ status: 'started' });
  await openSection();
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Preview changes' })); });
  await screen.findByRole('region', { name: 'Preview of the index list changes' });

  fireEvent.click(screen.getByRole('button', { name: 'Apply previewed changes' }));
  const dialog = await screen.findByRole('dialog');
  expect(dialog).toHaveTextContent(/scans.*different set of stocks/i);
  fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(apply).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole('button', { name: 'Apply previewed changes' }));
  await act(async () => { fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Apply changes' })); });
  expect(apply).toHaveBeenCalledWith('abc123');
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Preview of the index list changes' })).not.toBeInTheDocument());
});

test('a refused Apply shows the backend reason and keeps the preview on screen', async () => {
  preview.mockResolvedValue(PREVIEW);
  apply.mockRejectedValue(new Error('API /api/data/index-lists/apply → 409: dow30: the list has changed since this preview; run Preview again'));
  await openSection();
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Preview changes' })); });
  await screen.findByRole('region', { name: 'Preview of the index list changes' });
  fireEvent.click(screen.getByRole('button', { name: 'Apply previewed changes' }));
  await act(async () => { fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Apply changes' })); });
  expect(await screen.findByText(/the list has changed since this preview/)).toBeInTheDocument();
});

test('a failed Preview says so', async () => {
  preview.mockRejectedValue(new Error('API /api/data/index-lists/preview → 409: the index lists are being updated by a script'));
  await openSection();
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Preview changes' })); });
  expect(await screen.findByText(/being updated by a script/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Apply previewed changes' })).toBeDisabled();
});
