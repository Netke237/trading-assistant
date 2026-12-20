import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '@/lib/mobile/lockState';
import { getOrderChoice, resetOrderChoices } from '@/lib/mobile/orderChoice';
import type { OrderRef } from '@/lib/mobile/phoneOrders';
import { orderHash, parseRoute } from '@/lib/mobile/router';
import { OrderScreen } from '../Order';
import { TradeCardScreen } from '../ScanJobs/TradeCardScreen';
import {
  JOB_ID, cardBody, exitMethodsWire, orderCardWire, orderCheckWire, stockCardWire,
} from '../../../__mocks__/mobileScanFakes';

// The phone tree must not load a desktop store, directly or through a helper.
jest.mock('@/lib/scanStore', () => { throw new Error('desktop store imported'); });

const API = 'https://api.example.test';
const REF: OrderRef = { origin: 'phone', id: JOB_ID, symbol: 'AAPL' };
const CARD = `GET /api/scan-jobs/${JOB_ID}/card/AAPL`;
const EXIT = 'POST /api/phone-orders/exit-methods';
/** The order check (MOBILE-ORDER-BLOCK-REASONS): asked once per card, then kept while moving between steps. */
const CHECK = `GET /api/phone-orders/checks/phone/${JOB_ID}/AAPL`;
const BEARISH = { code: 'bearish', message: 'Server bearish words.', fix: 'Server bearish fix.' };
let answers: Record<string, { status: number; body: unknown } | 'throw'>;
let log: string[];
let bodies: unknown[];

const cardAnswer = (over: Record<string, unknown> = {}) => ({
  status: 200, body: cardBody('options', orderCardWire(over), { origin: 'phone', id: JOB_ID, scan_id: null }),
});

let online = true;
const goOnline = async (value: boolean) => {
  online = value;
  await act(async () => { window.dispatchEvent(new Event(value ? 'online' : 'offline')); });
};

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(new Date(2026, 11, 2, 10, 0, 0));
  setApiBase(API);
  resetLockState();
  resetOrderChoices();
  window.location.hash = '';
  online = true;
  Object.defineProperty(navigator, 'onLine', { configurable: true, get: () => online });
  log = [];
  bodies = [];
  answers = {
    [CARD]: cardAnswer(), [CHECK]: { status: 200, body: orderCheckWire() }, [EXIT]: { status: 200, body: exitMethodsWire() },
  };
  window.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${url.replace(API, '')}`;
    log.push(key);
    if (init?.body) bodies.push(JSON.parse(String(init.body)));
    const answer = answers[key] ?? { status: 404, body: { detail: 'Trade card not available' } };
    if (answer === 'throw') throw new TypeError('Failed to fetch');
    return { status: answer.status, ok: answer.status < 300, json: async () => answer.body };
  }) as unknown as typeof window.fetch;
});
afterEach(() => { cleanup(); setApiBase(null); jest.useRealTimers(); });

const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await jest.advanceTimersByTimeAsync(10); });
const page = () => document.body.textContent ?? '';
const button = (name: string | RegExp) => screen.getByRole('button', { name });
const press = async (name: string | RegExp) => { fireEvent.click(button(name)); await settle(); };
const link = (name: string | RegExp) => screen.getByRole('link', { name }).getAttribute('href');
const value = (label: string) => screen.getByText(label).nextElementSibling?.textContent;

/** Renders the screen the hash says, as MobileApp does. */
async function open(step: 'card' | 'exit' | 'contract' | 'review' = 'card') {
  cleanup();
  window.location.hash = orderHash(REF, step);
  render(<OrderScreen order={REF} step={step} />);
  await settle();
}
/** Follows a navigation the screen made. */
async function follow() {
  const route = parseRoute(window.location.hash);
  if (route.screen !== 'order') throw new Error(`not an order route: ${window.location.hash}`);
  await open(route.step);
}
async function pickLadder() {
  await open('exit');
  await press(/^Ladder/);
  await press('Show ladder targets');
  await press(/^T1/);
  await press('Use this method');
  await follow();
}

describe('the button on the trade card', () => {
  const show = async () => {
    render(<TradeCardScreen source={{ kind: 'job', jobId: JOB_ID, symbol: 'AAPL' }} />);
    await settle();
  };

  it('opens screen C for a bullish options card, and keeps the card as it was', async () => {
    await show();
    expect(screen.getByRole('region', { name: 'Contract' })).toBeInTheDocument();
    await press('Prepare paper order');
    expect(window.location.hash).toBe(`#/order/phone/${JOB_ID}/AAPL`);
    expect(log).toEqual([CARD, CHECK]);
  });

  it('is not on a card the order check blocks, whatever the card says', async () => {
    answers[CHECK] = { status: 200, body: orderCheckWire({ state: 'blocked', contract: null, reasons: [BEARISH] }) };
    await show();
    expect(screen.queryByRole('button', { name: 'Prepare paper order' })).toBeNull();
    expect(screen.getByRole('region', { name: 'Paper order' }).textContent).toContain('Server bearish words.');
  });

  it('is not on a stock card', async () => {
    answers[CARD] = { status: 200, body: cardBody('stocks', stockCardWire({ symbol: 'AAPL' }), { origin: 'phone', id: JOB_ID }) };
    await show();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('is disabled while offline', async () => {
    await show();
    await goOnline(false);
    expect(button('Prepare paper order')).toBeDisabled();
  });
});

describe('screen C', () => {
  it('shows the contract and the figures the card carries; the rest is set on review', async () => {
    await open();
    expect(page()).toContain('AAPL 195C 01/15/27');
    expect(page()).toContain('45 DTE');
    expect(page()).toContain('Delta 0.55');
    expect(page()).toContain('IV rank 34');
    expect(value('Limit')).toBe('$6.40');
    expect(value('Stock stop')).toBe('$188.50');
    expect(value('Quantity')).toBe('set on review');
    expect(value('Max loss')).toBe('set on review');
    expect(page()).toContain('No earnings flag');
    expect(page()).toContain('FOMC in 30d');
    expect(log).toEqual([CARD, CHECK]);
  });

  it('links to the exit method, the other contracts, the details card and the results', async () => {
    await open();
    expect(link(/Exit method: not chosen/)).toBe(orderHash(REF, 'exit'));
    expect(link('Change contract')).toBe(orderHash(REF, 'contract'));
    expect(link(/^Details/)).toBe(`#/scan/${JOB_ID}/AAPL`);
    expect(link(/Results/)).toBe(`#/scan/${JOB_ID}`);
  });

  it('keeps the main button and Track only disabled until a method is picked', async () => {
    await open();
    expect(button('Choose an exit method first')).toBeDisabled();
    expect(button('Track only (no order)')).toBeDisabled();
  });

  it('goes to review with action order, or action track', async () => {
    await pickLadder();
    expect(page()).toContain('Exit: Ladder');
    expect(page()).toContain('T1 $202.00');
    await press('Place paper order');
    expect(window.location.hash).toBe(orderHash(REF, 'review'));
    expect(getOrderChoice(REF).action).toBe('order');
    await open();
    await press('Track only (no order)');
    expect(window.location.hash).toBe(orderHash(REF, 'review'));
    expect(getOrderChoice(REF).action).toBe('track');
    // Neither press asks the server for anything: the preview is the review screen's.
    expect(log).toEqual([CARD, CHECK, EXIT]);
  });

  it('switches to a market order and keeps it across screens', async () => {
    await open();
    fireEvent.click(screen.getByRole('checkbox', { name: /Market order/ }));
    expect(value('Limit')).toBe('Market');
    await open('contract');
    await open();
    expect(screen.getByRole('checkbox', { name: /Market order/ })).toBeChecked();
    expect(getOrderChoice(REF).orderType).toBe('MKT');
  });

  it.each([
    [{ earningsVeto: true, earningsReason: 'Earnings in 5d, inside the 21d reject window' }, 'Earnings in 5d, inside the 21d reject window'],
    [{ earningsHold: true }, 'You will hold through earnings'],
    [{ earningsUnknown: true }, 'Earnings date unknown'],
    [{ finalStatus: 'REJECT' }, 'REJECT'],
  ])('shows the event check for %j', async (over, text) => {
    answers[CARD] = cardAnswer(over);
    await open();
    expect(page()).toContain(text);
    expect(page()).not.toContain(('earningsVeto' in over || 'earningsHold' in over || 'earningsUnknown' in over) ? 'No earnings flag' : 'null');
  });

  it.each([
    ['no expiry', { contractDetails: { ...orderCardWire().contractDetails, expiry: null } }],
    ['no contract', { contractDetails: null }],
  ])('says to run the scan again for an old stored run (%s)', async (_name, over) => {
    answers[CARD] = cardAnswer(over);
    await open();
    expect(page()).toContain('Run the scan again');
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('shows the order check box instead of the steps for a card the check blocks', async () => {
    answers[CHECK] = { status: 200, body: orderCheckWire({ state: 'blocked', contract: null, reasons: [BEARISH] }) };
    await open();
    expect(page()).toContain('Server bearish words.');
    expect(screen.queryByRole('button', { name: /Place paper order|Choose an exit method first|Track only/ })).toBeNull();
  });

  it('needs a connection to load the card', async () => {
    answers[CARD] = 'throw';
    await open();
    expect(page()).toContain('Orders need a connection');
  });

  it('shows the server text when the card is gone', async () => {
    delete answers[CARD];
    await open();
    expect(page()).toContain('Trade card not available');
  });

  it('disables every order control while offline', async () => {
    await pickLadder();
    await goOnline(false);
    expect(page()).toContain('Offline');
    expect(button('Place paper order')).toBeDisabled();
    expect(button('Track only (no order)')).toBeDisabled();
    expect(screen.getByRole('checkbox', { name: /Market order/ })).toBeDisabled();
    await goOnline(true);
    expect(button('Place paper order')).toBeEnabled();
  });
});

describe('screen C2: exit method', () => {
  it('offers the four methods, nothing preselected and nothing asked', async () => {
    await open('exit');
    for (const name of [/^Ladder/, /^Arithmetic/, /^Monte Carlo/, /^Barrier race/]) {
      expect(button(name)).toHaveAttribute('aria-pressed', 'false');
    }
    expect(page()).toContain('No method chosen.');
    expect(button('Choose a method')).toBeDisabled();
    expect(log).toEqual([CARD, CHECK]);
  });

  it.each([
    [/^Ladder/, 'Show ladder targets', 'ladder'],
    [/^Arithmetic/, 'Compute arithmetic plan', 'arithmetic'],
    [/^Monte Carlo/, 'Run Monte Carlo estimate', 'monte_carlo'],
    [/^Barrier race/, 'Run barrier race', 'barrier_race'],
  ])('asks the server only when %s is calculated', async (tab, calculate, name) => {
    answers[EXIT] = { status: 200, body: exitMethodsWire({ method: name }) };
    await open('exit');
    await press(tab);
    expect(log).toEqual([CARD, CHECK]);
    await press(calculate);
    expect(log).toEqual([CARD, CHECK, EXIT]);
    expect(bodies).toEqual([{ ref: REF, contract: 'auto', method: name }]);
    expect(button(/^T1/).textContent).toContain('$202.00');
    expect(button('Use this method')).toBeEnabled();
  });

  it('stores the method, the row and what it is judged on', async () => {
    await open('exit');
    await press(/^Ladder/);
    await press('Show ladder targets');
    expect(button('Stock stop')).toHaveAttribute('aria-pressed', 'true');
    await press(/^T2/);
    await press('Premium stop');
    await press('Use this method');
    expect(getOrderChoice(REF).pick).toEqual({ resultId: 'result-1', exitMethod: 'ladder', row: 1, stopBasis: 'premium' });
    expect(window.location.hash).toBe(orderHash(REF));
    // Back on C2 the pick is shown again, without a second request.
    await open('exit');
    expect(button(/^T2/)).toHaveAttribute('aria-pressed', 'true');
    expect(button('Premium stop')).toHaveAttribute('aria-pressed', 'true');
    expect(log.filter((r) => r === EXIT)).toHaveLength(1);
  });

  it('allows a method without a row, and a row can be unpicked', async () => {
    await open('exit');
    await press(/^Ladder/);
    await press('Show ladder targets');
    await press(/^T1/);
    await press(/^T1/);
    await press('Use this method');
    expect(getOrderChoice(REF).pick).toMatchObject({ exitMethod: 'ladder', row: null });
  });

  it('shows a refusal in the server words and does not ask again by itself', async () => {
    answers[EXIT] = { status: 422, body: { detail: 'That exit method cannot be calculated for this contract right now.', code: 'method_unavailable' } };
    await open('exit');
    await press(/^Arithmetic/);
    await press('Compute arithmetic plan');
    expect(page()).toContain('That exit method cannot be calculated');
    await act(async () => { await jest.advanceTimersByTimeAsync(120_000); });
    expect(log.filter((r) => r === EXIT)).toHaveLength(1);
    expect(button('Choose a method')).toBeDisabled();
  });

  it('asks once however often the button is pressed while waiting', async () => {
    await open('exit');
    await press(/^Ladder/);
    const calculate = button('Show ladder targets');
    fireEvent.click(calculate);
    fireEvent.click(calculate);
    await settle();
    expect(log.filter((r) => r === EXIT)).toHaveLength(1);
  });

  it('sends nothing while offline and queues nothing', async () => {
    await open('exit');
    await press(/^Ladder/);
    await goOnline(false);
    expect(button('Show ladder targets')).toBeDisabled();
    await press('Show ladder targets');
    await goOnline(true);
    await act(async () => { await jest.advanceTimersByTimeAsync(60_000); });
    expect(log).toEqual([CARD, CHECK]);
  });

  it('says so when the request gets no answer, and does not retry', async () => {
    answers[EXIT] = 'throw';
    await open('exit');
    await press(/^Ladder/);
    await press('Show ladder targets');
    expect(page()).toContain('No connection');
    await act(async () => { await jest.advanceTimersByTimeAsync(60_000); });
    expect(log.filter((r) => r === EXIT)).toHaveLength(1);
  });

  it('asks again once a result has expired', async () => {
    answers[EXIT] = { status: 200, body: exitMethodsWire({ expires_at: new Date(2026, 11, 2, 10, 15).toISOString() }) };
    await pickLadder();
    jest.setSystemTime(new Date(2026, 11, 2, 10, 20));
    await open();
    expect(button('Choose an exit method first')).toBeDisabled();
    await open('exit');
    await press(/^Ladder/);
    expect(button('Show ladder targets')).toBeEnabled();
  });
});

describe('screen C3: change contract', () => {
  it('lists the card contract and the orderable alternatives with their trade-off', async () => {
    await open('contract');
    expect(button(/195C 01\/15\/27/)).toHaveAttribute('aria-pressed', 'true');
    expect(button(/190C/).textContent).toContain('Moves more with the stock, costs more.');
    expect(button(/205C/).textContent).toContain('Cheaper, needs a bigger move.');
    expect(screen.queryByRole('button', { name: /200C/ })).toBeNull();
  });

  it('chooses another contract by its place in the list and clears the pick', async () => {
    await pickLadder();
    await open('contract');
    await press(/205C/);
    expect(window.location.hash).toBe(orderHash(REF));
    expect(getOrderChoice(REF)).toMatchObject({ contract: 2, pick: null, results: {} });
    await follow();
    expect(page()).toContain('AAPL 205C 01/15/27');
    expect(page()).toContain('Delta 0.42');
    // The server recalculates the plan for another contract: no figure of the old one is shown.
    expect(value('Limit')).toBe('set on review');
    expect(value('Stock stop')).toBe('set on review');
    expect(button('Choose an exit method first')).toBeDisabled();
    await open('exit');
    await press(/^Ladder/);
    await press('Show ladder targets');
    expect(bodies[bodies.length - 1]).toEqual({ ref: REF, contract: 2, method: 'ladder' });
  });

  it('cannot be changed while offline', async () => {
    await open('contract');
    await goOnline(false);
    expect(button(/205C/)).toBeDisabled();
  });
});
