import { act, cleanup, render, screen, within } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '@/lib/mobile/lockState';
import { ScanScreen } from '../ScanJobs/ScanScreen';
import { ScanJobScreen } from '../ScanJobs/ScanJobScreen';
import { ScanRunScreen } from '../ScanJobs/ScanRunScreen';
import { ManualRunScreen } from '../ScanJobs/ManualRunScreen';
import { ENTRY_ID, JOB_ID, RUN_ID, job, manualRun, manualRuns, scheduledRun } from '../../../__mocks__/mobileScanFakes';

// MOBILE-INCOME S2 (#1074): Income runs on the phone.

// The phone tree must not load a desktop store, directly or through a helper.
jest.mock('@/lib/scanStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/searchProfilesStore', () => { throw new Error('desktop store imported'); });

const API = 'https://api.example.test';
const SENT = 'Nothing is sent anywhere. No order is placed.';

const put = {
  option_symbol: 'XYZ|50|2027-01-15|P', strike: 50, expiry: '2027-01-15', dte: null as number | null, credit: 1.24, credit_fill_pct: 0,
  yield_pct: 2.48, yield_per_week_pct: 0.71, yield_basis: 'per_week', delta: null, chance_of_profit_pct: 78.5,
  assigned_price: 48.76, breakeven_distance_pct: 6.1, collateral: 5000, contracts: 1, buy_back_price: 0.62,
  profit_take_pct: 50, quote_state: 'session_closed', quote_live: false,
};

const incomeResult = () => ({
  mode: 'low_risk_weekly', beginner_only: false, label: 'Unvalidated', nothing_sent_text: SENT,
  market_safety: { verdict: 'unsafe', reasons: ['VIX rose 12%', 'QQQ weekly is red'], cash_reserve_text: 'Keep 30% in cash' },
  candidates: [
    { symbol: 'XYZ', mapped_from: 'XYZL', put, earnings_text: 'No earnings before expiry' },
    { symbol: 'NOPUT', mapped_from: null, put: null, put_note: 'not ranked: no chain' },
  ],
  paused: [{ symbol: 'PPP', reason: 'paused by you' }],
  waiting: [{ symbol: 'WWW', reason: 'weekly RSI too high' }],
  dropped: [{ symbol: 'DDD', gate: 'trend', reason: 'below the weekly clouds' }],
  unverified_ripster_clouds: [], config_warnings: ['income_rules.yaml: unknown key "foo"'],
});

const incomeRun = {
  mode: 'income', candidate_count: 2, status_counts: null, regime: null,
  summary: 'Income · Low-risk weekly', profile_name: 'Low-risk weekly',
};
const incomeDetail = (over: Record<string, unknown> = {}) => ({
  ...job(incomeRun), candidates: [], income: incomeResult(), ...over,
});

const entry = {
  id: ENTRY_ID, label: 'My wheel', mode: 'income', profile_name: 'Low-risk weekly', direction: null, horizon: null,
  summary: 'Income · Low-risk weekly',
};

let answers: Record<string, { status: number; body: unknown }>;

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(new Date(2026, 11, 2, 10, 0, 0));
  setApiBase(API);
  resetLockState();
  answers = {};
  window.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    const answer = answers[`${init?.method ?? 'GET'} ${url.replace(API, '')}`] ?? { status: 404, body: {} };
    return { status: answer.status, ok: answer.status < 300, json: async () => answer.body };
  }) as unknown as typeof window.fetch;
});
afterEach(() => { cleanup(); setApiBase(null); jest.useRealTimers(); });

const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await jest.advanceTimersByTimeAsync(10); });
const openJob = async (detail: unknown) => {
  answers[`GET /api/scan-jobs/${JOB_ID}`] = { status: 200, body: detail };
  render(<ScanJobScreen jobId={JOB_ID} />);
  await settle();
};
const openRun = async (detail: unknown) => {
  answers[`GET /api/scan-jobs/scheduled/${RUN_ID}`] = { status: 200, body: detail };
  render(<ScanRunScreen runId={RUN_ID} />);
  await settle();
};
const text = () => document.body.textContent ?? '';
const candidate = (symbol: string) => screen.getByRole('article', { name: symbol });
/** The value printed next to a label inside one candidate's card. */
const value = (symbol: string, label: string) => within(candidate(symbol)).getByText(label).nextElementSibling?.textContent;

it('the saved Income scan is listed as Income', async () => {
  answers['GET /api/scan-jobs/entries'] = { status: 200, body: [entry] };
  const last = job(incomeRun);
  answers['GET /api/scan-jobs'] = {
    status: 200, body: { jobs: [last], lastByEntry: { [ENTRY_ID]: last }, runsByEntry: { [ENTRY_ID]: [last] } },
  };
  render(<ScanScreen />);
  await settle();
  const card = screen.getByRole('article', { name: 'My wheel' });
  expect(within(card).getByText('Income')).toBeInTheDocument();
  expect(card.textContent).toMatch(/2 candidates/);
  expect(card.textContent).not.toMatch(/Options|Stocks|PASS|Regime|null/);
});

it('says first that the result is Unvalidated and nothing is sent, then the market verdict and warnings', async () => {
  await openJob(incomeDetail());
  const order = ['Unvalidated', SENT, 'Market unsafe: scan stopped', 'VIX rose 12%', 'QQQ weekly is red',
    'Keep 30% in cash', 'income_rules.yaml: unknown key "foo"', 'XYZ'].map((s) => text().indexOf(s));
  expect(order.every((at) => at >= 0)).toBe(true);
  expect(order).toEqual([...order].sort((a, b) => a - b));
  expect(screen.queryByText('No candidates')).toBeNull();
});

it('prints a put exactly as the backend rounded it, a missing value as a dash', async () => {
  await openJob(incomeDetail());
  expect(candidate('XYZ').textContent).toContain('mapped from XYZL');
  expect(Object.fromEntries(['Strike', 'Expiry', 'DTE', 'Delta', 'Credit', 'Yield', 'Chance of profit',
    'Assigned price', 'Collateral', 'Contracts'].map((l) => [l, value('XYZ', l)]))).toEqual({
    Strike: '50', Expiry: '2027-01-15', DTE: '—', Delta: '—', Credit: '1.24',
    Yield: '2.48% · 0.71% per week', 'Chance of profit': '78.5%', 'Assigned price': '48.76',
    Collateral: '5000', Contracts: '1',
  });
  expect(candidate('XYZ').textContent).toContain('Buy back at 0.62 (50% profit)');
  expect(candidate('XYZ').textContent).toContain('Quote not live: session closed');
  expect(candidate('XYZ').textContent).toContain('No earnings before expiry');
  expect(candidate('NOPUT').textContent).toContain('not ranked: no chain');
  expect(candidate('NOPUT').textContent).not.toMatch(/Strike|Buy back/);
});

it('shows no weekly yield for a period yield, and no quote line for a live quote', async () => {
  const income = incomeResult();
  Object.assign(income.candidates[0].put as object, { dte: 9, yield_basis: 'period', quote_state: 'live', quote_live: true });
  await openJob(incomeDetail({ income }));
  expect(value('XYZ', 'DTE')).toBe('9 days');
  expect(value('XYZ', 'Yield')).toBe('2.48%');
  expect(candidate('XYZ').textContent).not.toMatch(/Quote/);
});

it('lists paused, waiting and dropped stocks with their reasons, and links to no order or trade card', async () => {
  await openJob(incomeDetail());
  expect(screen.getByRole('region', { name: 'Paused' }).textContent).toMatch(/PPP.*paused by you/);
  expect(screen.getByRole('region', { name: 'Waiting' }).textContent).toMatch(/WWW.*weekly RSI too high/);
  expect(screen.getByRole('region', { name: 'Dropped' }).textContent).toMatch(/DDD.*trend.*below the weekly clouds/);
  expect(screen.getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(['#/scan']);
  expect(screen.queryByRole('button')).toBeNull();
});

it('a scheduled Income run renders the same result', async () => {
  await openRun({ ...incomeDetail(), ...scheduledRun(incomeRun) });
  expect(text()).toContain(SENT);
  expect(candidate('XYZ').textContent).toContain('Buy back at 0.62 (50% profit)');
  expect(screen.queryByText('No candidates')).toBeNull();
});

it('a succeeded run with no trusted result says "Result unavailable"', async () => {
  await openJob(incomeDetail({ income: null }));
  expect(screen.getByText('Result unavailable')).toBeInTheDocument();
  expect(screen.queryByRole('article')).toBeNull();
  expect(screen.queryByText('No candidates')).toBeNull();
});

it.each([
  ['no candidates list', { candidates: undefined }],
  ['a candidate that is not an object', { candidates: [null] }],
  ['no market safety', { market_safety: undefined }],
  ['reasons that are not a list', { market_safety: { verdict: 'safe', reasons: 'x', cash_reserve_text: null } }],
  ['a label that is not text', { label: { text: 'x' } }],
  ['no nothing-sent text', { nothing_sent_text: undefined }],
  ['no paused list', { paused: undefined }],
  ['no waiting list', { waiting: null }],
  ['a dropped row that is not an object', { dropped: ['DDD'] }],
  ['no config warnings', { config_warnings: undefined }],
])('a result of the wrong shape (%s) reads as "Result unavailable"', async (_name, damage) => {
  await openJob(incomeDetail({ income: { ...incomeResult(), ...damage } }));
  expect(screen.getByText('Result unavailable')).toBeInTheDocument();
  expect(screen.queryByRole('article')).toBeNull();
});

it('an untrusted scheduled run says "Result unavailable" once', async () => {
  await openRun({
    ...incomeDetail({ income: null }),
    ...scheduledRun({ ...incomeRun, candidate_count: null, result_unavailable: true }),
  });
  expect(screen.getByText('Result unavailable')).toBeInTheDocument();
});

it('a failed Income run shows the error only', async () => {
  await openJob(incomeDetail({ status: 'failed', error: 'scan_failed', candidate_count: 0, income: null }));
  expect(screen.getByText('The scan failed')).toBeInTheDocument();
  expect(text()).not.toMatch(/Result unavailable|Unvalidated|No candidates/);
});

// MOBILE-INCOME S3 (#1075): the PC's last manual Income run.

const manualIncome = () => manualRun({ ...incomeRun, profile_name: null, summary: null });
const openManual = async (detail?: unknown) => {
  if (detail) answers['GET /api/scan-jobs/manual/income'] = { status: 200, body: detail };
  render(<ManualRunScreen mode="income" />);
  await settle();
};
const manualSection = async (income: unknown) => {
  answers['GET /api/scan-jobs/entries'] = { status: 200, body: [] };
  answers['GET /api/scan-jobs'] = { status: 200, body: { jobs: [], lastByEntry: {}, runsByEntry: {} } };
  answers['GET /api/scan-jobs/manual'] = { status: 200, body: manualRuns({ options: null, income }) };
  render(<ScanScreen />);
  await settle();
  return screen.getByRole('group', { name: 'Manual run on the PC income' });
};

it("the manual section shows the PC's last Income run, with a link to it", async () => {
  const row = await manualSection(manualIncome());
  expect(row.textContent).toMatch(/Income/);
  expect(row.textContent).toMatch(/2 candidates/);
  expect(row.textContent).not.toMatch(/Options|Stocks|PASS|Regime|null/);
  expect(within(row).getByRole('link', { name: 'Open manual income results' }))
    .toHaveAttribute('href', '#/scan/manual/income');
});

it('the manual Income row says "Never run" when the PC has none', async () => {
  const row = await manualSection(null);
  expect(row.textContent).toMatch(/Income.*Never run/);
  expect(within(row).queryByRole('link')).toBeNull();
});

it('the manual run screen names an Income scan and shows its result', async () => {
  await openManual({ ...manualIncome(), candidates: [], income: incomeResult() });
  expect(screen.getByText('Income scan')).toBeInTheDocument();
  expect(text()).toContain(SENT);
  expect(value('XYZ', 'Strike')).toBe('50');
  expect(screen.queryByText('No candidates')).toBeNull();
  expect(screen.getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(['#/scan']);
});

it('says "Result unavailable" for a manual Income run with no result', async () => {
  await openManual({ ...manualIncome(), candidates: [], income: null });
  expect(text()).toContain('Result unavailable');
  expect(text()).not.toContain('No candidates');
});

it('says "No manual run yet" when the PC has no Income run', async () => {
  await openManual();
  expect(screen.getByText('No manual run yet')).toBeInTheDocument();
});
