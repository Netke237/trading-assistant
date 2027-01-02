import { act, cleanup, render, screen, within } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '@/lib/mobile/lockState';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import type { CardSource } from '@/lib/mobile/scanJobs';
import { TradeCardScreen } from '../ScanJobs/TradeCardScreen';
import { ScanJobScreen } from '../ScanJobs/ScanJobScreen';
import { ScanRunScreen } from '../ScanJobs/ScanRunScreen';
import { ManualRunScreen } from '../ScanJobs/ManualRunScreen';
import {
  JOB_ID, MANUAL_ID, RUN_ID, cardBody, manualDetail, optionsCardWire, scanDetail, scheduledRun, stockCardWire,
} from '../../../__mocks__/mobileScanFakes';

// The phone tree must not load a desktop store, directly or through a helper.
jest.mock('@/lib/scanStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/searchProfilesStore', () => { throw new Error('desktop store imported'); });

const API = 'https://api.example.test';
const MANUAL: CardSource = { kind: 'manual', mode: 'options', scanId: MANUAL_ID, symbol: 'AAPL' };
const MANUAL_PATH = `GET /api/scan-jobs/manual/options/${MANUAL_ID}/card/AAPL`;
/** The order check of the card's "Paper order" box (MOBILE-ORDER-BLOCK-REASONS; OrderCheck.test.tsx). */
const MANUAL_CHECK = `GET /api/phone-orders/checks/manual/${MANUAL_ID}/AAPL`;
let answers: Record<string, { status: number; body: unknown } | 'throw'>;
let log: string[];

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(new Date(2026, 11, 2, 10, 0, 0));
  setApiBase(API);
  resetLockState();
  log = [];
  answers = {};
  window.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${url.replace(API, '')}`;
    log.push(key);
    const answer = answers[key] ?? { status: 404, body: { detail: 'Trade card not available' } };
    if (answer === 'throw') throw new TypeError('Failed to fetch');
    return { status: answer.status, ok: answer.status < 300, json: async () => answer.body };
  }) as unknown as typeof window.fetch;
});
afterEach(() => { cleanup(); setApiBase(null); jest.useRealTimers(); });

const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await jest.advanceTimersByTimeAsync(10); });
const open = async (source: CardSource = MANUAL) => { render(<TradeCardScreen source={source} />); await settle(); };
const page = () => document.body.textContent ?? '';
/** The value printed beside a label (first match). */
const value = (label: string) => screen.getAllByText(label)[0].nextElementSibling?.textContent;
const section = (name: string) => screen.getByRole('region', { name });

/**
 * What may never be on a card outside its "Paper order" box: any control, and any of these words.
 * The allowed list is empty on purpose. The box (the order check, its Check again and Prepare
 * paper order) is tested in OrderCheck.test.tsx.
 */
const FORBIDDEN_WORDS = /order|send|broker|place|buy|sell/i;
function expectReadOnly() {
  expect(screen.getByRole('region', { name: 'Paper order' })).toBeInTheDocument();
  const outside = document.body.cloneNode(true) as HTMLElement;
  outside.querySelectorAll('[aria-label="Paper order"]').forEach((box) => box.remove());
  expect(outside.textContent).not.toMatch(FORBIDDEN_WORDS);
  expect(outside.querySelectorAll('button, input, select, textarea, form, [role="button"]')).toHaveLength(0);
  // The one link is the way back.
  expect(outside.querySelectorAll('a')).toHaveLength(1);
}

describe('an options card', () => {
  beforeEach(() => { answers[MANUAL_PATH] = { status: 200, body: cardBody('options', optionsCardWire()) }; });

  it('asks once for the card (and once for its order check) and shows the banner with the scan time', async () => {
    await open();
    expect(log).toEqual([MANUAL_PATH, MANUAL_CHECK]);
    expect(page()).toContain(`Scan-time figures from ${formatLocalTime(Date.parse('2026-12-02T14:55:00+00:00'))} - not a live quote.`);
    await act(async () => { await jest.advanceTimersByTimeAsync(60_000); });
    expect(log).toHaveLength(2);
  });

  it('shows the header: symbol, company, price, direction, final status, score', async () => {
    await open();
    const head = screen.getByRole('article', { name: 'AAPL' });
    for (const part of ['AAPL', 'Apple Inc', '190.5', 'Bullish', 'PASS', '71.25']) expect(head.textContent).toContain(part);
  });

  it('shows every section with the stored values as stored', async () => {
    await open();
    expect(section('Contract').textContent).toContain('AAPL 195C 01/16');
    for (const part of ['195', '2027-01-16', '30', '3.2', '0.4', '-0.05', '40', '45', 'C']) expect(section('Contract').textContent).toContain(part);
    expect(within(section('Entry')).getByText('Limit type').nextElementSibling?.textContent).toBe('LIMIT');
    for (const part of ['3.3']) expect(section('Entry').textContent).toContain(part);
    for (const part of ['180', '1.24', '1.6', '210', '211', 'atr', 'premium']) expect(section('Exit and targets').textContent).toContain(part);
    expect(section('Reward and risk').textContent).toContain('2.123456');
    for (const part of ['FOMC', '30', '45']) expect(section('Event').textContent).toContain(part);
    expect(section('Spread').textContent).toMatch(/call debit spread/);
    for (const part of ['480', '320', '198.2']) expect(section('Spread').textContent).toContain(part);
    expect(section('Alternative contracts').textContent).toContain('2');
    for (const part of ['bull', 'Medium', '60', 'Trend is up']) expect(section('Regime sentiment').textContent).toContain(part);
    for (const part of ['66', '11', '12', '13', '14', '15', '21', '22', '23', '24', '25']) expect(section('Score breakdown').textContent).toContain(part);
  });

  it('prints the server text on a blocked contract, with its mid and days to expiry', async () => {
    const sentence = 'Server words about the blocked strike.';
    answers[MANUAL_PATH] = { status: 200, body: cardBody('options', optionsCardWire({
      contract: null, contractBlockedReason: sentence, status: 'PASS', finalStatus: 'PASS', contractConfidence: 'PASS',
      contractDetails: { strike: null, mid: 3.2, delta: null, theta: null, ivRank: null, iv: null, ivPercentile: null, dte: 30, expiry: null, right: null },
    })) };
    await open();
    const head = screen.getByRole('article', { name: 'AAPL' });
    expect(head.firstElementChild?.lastElementChild?.textContent).toBe('BLOCKED');
    expect(within(head).getByText('Final status').nextElementSibling?.textContent).toBe('BLOCKED');
    const contract = within(section('Contract'));
    expect(contract.getByText('Blocked').nextElementSibling?.textContent).toBe(sentence);
    expect(contract.getByText('Strike').nextElementSibling?.textContent).toBe('—');
    expect(contract.getByText('Right').nextElementSibling?.textContent).toBe('—');
    expect(contract.getByText('Expiry').nextElementSibling?.textContent).toBe('—');
    expect(contract.getByText('Mid').nextElementSibling?.textContent).toBe('3.2');
    expect(contract.getByText('Days to expiry').nextElementSibling?.textContent).toBe('30');
    expect(within(section('Score breakdown')).getByText('Contract confidence').nextElementSibling?.textContent).toBe('—');
    expect(within(section('Score breakdown')).getByText('Status before gates').nextElementSibling?.textContent).toBe('PASS');
    expectReadOnly();
  });

  it('shows the unverified banner when identity_unverified is true, and hides it otherwise', async () => {
    answers[MANUAL_PATH] = { status: 200, body: cardBody('options', optionsCardWire(), { identity_unverified: true }) };
    await open();
    expect(screen.getByRole('status')).toHaveTextContent('Unverified scan — saved before contracts were checked');
    expectReadOnly();
    cleanup();

    answers[MANUAL_PATH] = { status: 200, body: cardBody('options', optionsCardWire(), { identity_unverified: false }) };
    await open();
    expect(screen.queryByText(/Unverified scan/)).toBeNull();
    cleanup();

    answers[MANUAL_PATH] = { status: 200, body: cardBody('options', optionsCardWire()) };
    await open();
    expect(screen.queryByText(/Unverified scan/)).toBeNull();
  });

  it('has no Blocked line when the server sends none', async () => {
    await open();
    expect(screen.queryByText('Blocked')).toBeNull();
  });

  it('shows the flags, with the earnings veto, no live quote and the unvalidated reason', async () => {
    await open();
    const flags = section('Flags');
    expect(within(flags).getByText('Earnings veto').nextElementSibling?.textContent).toBe('Yes');
    expect(within(flags).getByText('Earnings date unknown').nextElementSibling?.textContent).toBe('No');
    expect(within(flags).getByText('ETF').nextElementSibling?.textContent).toBe('No');
    expect(within(flags).getByText('No live quote').nextElementSibling?.textContent).toBe('Yes');
    expect(flags.textContent).toContain('Chain was stale');
  });

  it('labels the stops as the numbers mean: a stock price, two losses per share, and the fixed time exit', async () => {
    await open();
    expect(value('Stock stop price')).toBe('180');
    expect(value('Option loss at stock stop (per share)')).toBe('1.24');
    expect(value('Premium stop (loss per share)')).toBe('1.6');
    expect(section('Exit and targets').textContent).toContain('Time exit alert: 3 days to expiry or fewer');
    expect(page()).not.toContain('Time stop days');
  });

  it('says on a spread card that the contract, entry, exit and reward/risk are one contract only', async () => {
    await open();
    for (const name of ['Contract', 'Entry', 'Exit and targets', 'Reward and risk']) {
      expect(section(name).textContent).toContain('Selected single contract only - not the spread');
    }
  });

  it.each(['single', null])('has no spread warning when the spread type is %s', async (spreadType) => {
    answers[MANUAL_PATH] = { status: 200, body: cardBody('options', optionsCardWire({ spreadType })) };
    await open();
    expect(page()).not.toContain('not the spread');
  });

  it('shows the spread legs as long and short', async () => {
    await open();
    const spread = section('Spread').textContent ?? '';
    expect(spread).toMatch(/Long/);
    expect(spread).toMatch(/Short/);
    expect(spread).toContain('200');
  });

  it('shows a dash for a missing value, never a zero or "null"', async () => {
    answers[MANUAL_PATH] = {
      status: 200,
      body: cardBody('options', optionsCardWire({
        company: null, price: null, stockScore: null, rrRatio: null, contract: null, nextEventLabel: null, nextEventDays: null,
        earningsDays: null, maxProfit: null, earningsVeto: null, unvalidatedReason: null, alternativesCount: null,
        contractDetails: null, entry: null, exit: null, legs: null, sentiment: null, stockBreakdown: null, contractBreakdown: null,
      })),
    };
    await open();
    expect(page()).not.toMatch(/null|undefined|NaN/);
    expect(value('Price')).toBe('—');
    expect(value('Reward/risk')).toBe('—');
    expect(value('Max profit')).toBe('—');
    expect(value('Earnings veto')).toBe('—');
    expect(value('Strike')).toBe('—');
    expect(value('Limit')).toBe('—');
    expect(value('Alternatives')).toBe('—');
    expect(value('Conviction')).toBe('—');
    expect(value('Trend')).toBe('—');
    expect(screen.getByRole('article', { name: 'AAPL' }).textContent).not.toMatch(/Apple/);
  });

  it('has no control but the way back, and no order, send, broker, place, buy or sell word', async () => {
    await open();
    expectReadOnly();
    expect(screen.getByRole('link')).toHaveAttribute('href', `#/scan/manual/options`);
  });

  it('notes that the contract name is not stored for a background run (job and scheduled) but not for a manual one', async () => {
    const jobPath = `GET /api/scan-jobs/${JOB_ID}/card/AAPL`;
    answers[jobPath] = {
      status: 200,
      body: cardBody('options', optionsCardWire({ contract: null, contractDetails: { ...optionsCardWire().contractDetails, expiry: null } }), {
        origin: 'phone', id: JOB_ID, scan_id: null,
      }),
    };
    await open({ kind: 'job', jobId: JOB_ID, symbol: 'AAPL' });
    expect(page()).toContain('Contract name not stored for background runs');
    expect(value('Expiry')).toBe('—');
    expect(value('Strike')).toBe('195');
    expect(screen.getByRole('link')).toHaveAttribute('href', `#/scan/${JOB_ID}`);
    cleanup();
    answers[MANUAL_PATH] = { status: 200, body: cardBody('options', optionsCardWire({ contract: null })) };
    await open();
    expect(page()).not.toContain('Contract name not stored for background runs');
  });

  it('gives no background-run cause for a blank name when the server says the contract is blocked', async () => {
    answers[`GET /api/scan-jobs/${JOB_ID}/card/AAPL`] = {
      status: 200,
      body: cardBody('options', optionsCardWire({ contract: null, contractBlockedReason: 'Server words about the block.' }), {
        origin: 'phone', id: JOB_ID, scan_id: null,
      }),
    };
    await open({ kind: 'job', jobId: JOB_ID, symbol: 'AAPL' });
    expect(value('Blocked')).toBe('Server words about the block.');
    expect(page()).not.toContain('Contract name not stored for background runs');
  });

  it('a scheduled card goes back to its run', async () => {
    answers[`GET /api/scan-jobs/scheduled/${RUN_ID}/card/AAPL`] = {
      status: 200, body: cardBody('options', optionsCardWire({ contract: null }), { origin: 'schedule', id: RUN_ID, scan_id: null }),
    };
    await open({ kind: 'scheduled', runId: RUN_ID, symbol: 'AAPL' });
    expect(screen.getByRole('link')).toHaveAttribute('href', `#/scan/scheduled/${RUN_ID}`);
    expect(page()).toContain('Contract name not stored for background runs');
  });
});

describe('a stock card', () => {
  const STOCK: CardSource = { kind: 'manual', mode: 'stocks', scanId: 'REC-20261202-ABCD1234', symbol: 'MSFT' };
  const path = 'GET /api/scan-jobs/manual/stocks/REC-20261202-ABCD1234/card/MSFT';
  beforeEach(() => { answers[path] = { status: 200, body: cardBody('stocks', stockCardWire()) }; });

  it('shows the header and every section as stored', async () => {
    await open(STOCK);
    const head = screen.getByRole('article', { name: 'MSFT' });
    for (const part of ['MSFT', 'Microsoft', '400', 'Bullish', 'PASS', '80']) expect(head.textContent).toContain(part);
    for (const part of ['pullback_ema', '390', '430', '420', '3', '5']) expect(section('Strategy').textContent).toContain(part);
    for (const part of ['30', '0.6', '0.4', '12', '5', '1.1', '0.8', '30 trades, 60% won']) expect(section('Backtest').textContent).toContain(part);
    expect(within(section('Backtest')).getByText('Passes gate').nextElementSibling?.textContent).toBe('Yes');
    for (const part of ['10', '100', '4000']) expect(section('Size').textContent).toContain(part);
    expect(section('Gate flags').textContent).toMatch(/fundamentals/);
    expect(section('Gate flags').textContent).toMatch(/Healthy/);
    for (const part of ['ok', 'Cell is fine', 'sample size']) expect(section('Cell verdict').textContent).toContain(part);
    for (const part of ['CPI', '12', '40']) expect(section('Event').textContent).toContain(part);
    expect(section('Regime sentiment').textContent).toContain('Steady');
    expectReadOnly();
    expect(screen.getByRole('link')).toHaveAttribute('href', '#/scan/manual/stocks');
  });

  it('shows dashes for missing parts, never a zero', async () => {
    answers[path] = {
      status: 200,
      body: cardBody('stocks', stockCardWire({ strategy: null, backtest: null, gate_flags: null, cell_verdict: null, sentiment: null, shares: null, company: null })),
    };
    await open(STOCK);
    expect(page()).not.toMatch(/null|undefined|NaN/);
    expect(value('Entry')).toBe('—');
    expect(value('Win rate')).toBe('—');
    expect(value('Shares')).toBe('—');
    expect(value('Conviction')).toBe('—');
  });

  it('a null cell verdict of a background card is a dash with a note, not so for a manual card', async () => {
    const jobPath = `GET /api/scan-jobs/${JOB_ID}/card/MSFT`;
    answers[jobPath] = {
      status: 200,
      body: cardBody('stocks', stockCardWire({ cell_verdict: { state: null, reason: null, failed_criteria: null } }), {
        origin: 'phone', id: JOB_ID, scan_id: null,
      }),
    };
    await open({ kind: 'job', jobId: JOB_ID, symbol: 'MSFT' });
    expect(within(section('Cell verdict')).getByText('State').nextElementSibling?.textContent).toBe('—');
    expect(page()).toContain('Not stored for background runs');
    cleanup();
    answers[path] = { status: 200, body: cardBody('stocks', stockCardWire({ cell_verdict: { state: null, reason: null, failed_criteria: null } })) };
    await open(STOCK);
    expect(page()).not.toContain('Not stored for background runs');
  });
});

describe('when there is no card', () => {
  it('shows the server text and a way back when the card is gone', async () => {
    answers[MANUAL_PATH] = { status: 404, body: { detail: 'Scan replaced by a newer run' } };
    await open();
    expect(screen.getByText('Scan replaced by a newer run')).toBeInTheDocument();
    expect(screen.getByRole('link')).toHaveAttribute('href', '#/scan/manual/options');
    expect(screen.queryByRole('article')).toBeNull();
  });

  it('falls back to a fixed text when the 404 has no detail', async () => {
    answers[MANUAL_PATH] = { status: 404, body: null };
    await open();
    expect(screen.getByText('Trade card not available')).toBeInTheDocument();
  });

  it('says trade cards need a connection when offline', async () => {
    answers[MANUAL_PATH] = 'throw';
    await open();
    expect(screen.getByText('Trade cards need a connection')).toBeInTheDocument();
    expect(screen.queryByRole('article')).toBeNull();
    expect(screen.getByRole('link')).toBeInTheDocument();
  });

  it('says not available on a server error or a card of the wrong shape', async () => {
    answers[MANUAL_PATH] = { status: 500, body: {} };
    await open();
    expect(screen.getByText('Trade card not available')).toBeInTheDocument();
    cleanup();
    answers[MANUAL_PATH] = { status: 200, body: { nonsense: true } };
    await open();
    expect(screen.getByText('Trade card not available')).toBeInTheDocument();
  });
});

describe('the link on a candidate', () => {
  const link = (symbol: string) => within(screen.getByRole('article', { name: symbol })).queryByRole('link', { name: `Open trade card for ${symbol}` });

  it('points a phone job candidate at its job card, for every candidate', async () => {
    answers[`GET /api/scan-jobs/${JOB_ID}`] = { status: 200, body: scanDetail() };
    render(<ScanJobScreen jobId={JOB_ID} />);
    await settle();
    for (const s of ['AAPL', 'MSFT', 'TSLA']) expect(link(s)).toHaveAttribute('href', `#/scan/${JOB_ID}/${s}`);
    expect(link('AAPL')?.textContent).toBe('Open trade card');
  });

  it('points a scheduled run candidate at its run card', async () => {
    answers[`GET /api/scan-jobs/scheduled/${RUN_ID}`] = { status: 200, body: scanDetail({ ...scheduledRun() }) };
    render(<ScanRunScreen runId={RUN_ID} />);
    await settle();
    expect(link('AAPL')).toHaveAttribute('href', `#/scan/scheduled/${RUN_ID}/AAPL`);
  });

  it('points a manual candidate at the card of that scan, with the run id as the scan id', async () => {
    answers['GET /api/scan-jobs/manual/options'] = { status: 200, body: manualDetail() };
    render(<ManualRunScreen mode="options" />);
    await settle();
    expect(link('AAPL')).toHaveAttribute('href', `#/scan/manual/options/${MANUAL_ID}/AAPL`);
  });

  it('gives no link to a candidate without a usable symbol', async () => {
    answers[`GET /api/scan-jobs/${JOB_ID}`] = {
      status: 200,
      body: scanDetail({ candidates: [{ ...scanDetail().candidates[0], symbol: null }, { ...scanDetail().candidates[0], symbol: 'MSFT' }] }),
    };
    render(<ScanJobScreen jobId={JOB_ID} />);
    await settle();
    expect(screen.getAllByRole('link', { name: /Open trade card/ })).toHaveLength(1);
  });
});
