import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '@/lib/mobile/lockState';
import { orderStatusHash } from '@/lib/mobile/router';
import { OrderListScreen, StatusScreen } from '../Order';
import { ScanScreen } from '../ScanJobs';
import { REC_ID, ordersWire, scanEntries, scanJobs, manualRuns, statusWire } from '../../../__mocks__/mobileScanFakes';

jest.mock('@/lib/scanStore', () => { throw new Error('desktop store imported'); });

const API = 'https://api.example.test';
const STATUS = `GET /api/phone-orders/${REC_ID}`;
const CANCEL = `POST /api/phone-orders/${REC_ID}/cancel`;
const RECONCILE = `POST /api/phone-orders/${REC_ID}/reconcile`;
type Answer = { status: number; body: unknown } | 'throw';
let answers: Record<string, Answer | Answer[]>;
let log: string[];
let online = true;
let visibility: 'visible' | 'hidden' = 'visible';

const ok = (body: unknown): Answer => ({ status: 200, body });
const goOnline = async (value: boolean) => {
  online = value;
  await act(async () => { window.dispatchEvent(new Event(value ? 'online' : 'offline')); });
};

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(new Date(2026, 11, 2, 10, 0, 0));
  setApiBase(API);
  resetLockState();
  window.location.hash = '';
  online = true;
  visibility = 'visible';
  Object.defineProperty(navigator, 'onLine', { configurable: true, get: () => online });
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => visibility });
  log = [];
  answers = { [STATUS]: ok(statusWire()) };
  window.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${url.replace(API, '')}`;
    log.push(key);
    const given = answers[key];
    const answer = Array.isArray(given) ? (given.length > 1 ? given.shift()! : given[0]) : given ?? { status: 404, body: { detail: 'Not found' } };
    if (answer === 'throw') throw new TypeError('Failed to fetch');
    return { status: answer.status, ok: answer.status < 300, json: async () => answer.body };
  }) as unknown as typeof window.fetch;
});
afterEach(() => { cleanup(); setApiBase(null); jest.useRealTimers(); delete (document as unknown as Record<string, unknown>).visibilityState; });

const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await jest.advanceTimersByTimeAsync(10); });
const tick = (ms: number) => act(async () => { await jest.advanceTimersByTimeAsync(ms); });
const page = () => document.body.textContent ?? '';
const button = (name: string | RegExp) => screen.getByRole('button', { name });
const press = async (name: string | RegExp) => { fireEvent.click(button(name)); await settle(); };
const count = (key: string) => log.filter((k) => k === key).length;
async function show() {
  cleanup();
  window.location.hash = orderStatusHash(REC_ID);
  render(<StatusScreen recId={REC_ID} />);
  await settle();
}

describe('screen E: the words for each status', () => {
  it.each([
    ['sending', 'Still sending'],
    ['working', 'Working'],
    ['partially_filled', 'Partly filled'],
    ['filled', 'Filled'],
    ['canceled', 'Cancelled'],
    ['expired', 'Expired'],
    ['rejected', 'Rejected by the broker'],
    ['not_sent', 'Not sent'],
    ['unknown', 'Order status unknown - check your broker before sending again'],
    ['tracked', 'Tracked in Portfolio'],
    ['unreadable', 'Status could not be read'],
  ])('%s reads "%s"', async (status, words) => {
    answers[STATUS] = ok(statusWire({ status }));
    answers[RECONCILE] = ok(statusWire({ status, books: 'unchanged', message: 'Nothing to change.' }));
    await show();
    expect(screen.getByRole('status')).toHaveTextContent(words);
  });

  it('describes the order and the fill', async () => {
    answers[STATUS] = ok(statusWire({ status: 'partially_filled', filled_quantity: 1, avg_fill_price: 6.3 }));
    await show();
    expect(page()).toContain('AAPL 195C 01/15/27');
    expect(page()).toContain('3 contracts, limit $6.40');
    expect(page()).toContain('1 of 3 filled at $6.30');
  });

  it('says only that no order was sent for not_sent, and never that there is no position', async () => {
    answers[STATUS] = ok(statusWire({ status: 'not_sent' }));
    await show();
    expect(page()).toContain('No order was sent.');
    expect(page()).not.toMatch(/no position/i);
  });

  it('never offers to send again', async () => {
    answers[STATUS] = ok(statusWire({ status: 'unknown' }));
    await show();
    expect(screen.queryByRole('button', { name: /send|place|confirm/i })).toBeNull();
    expect(page()).toContain('check your broker before sending again');
  });

  it('shows a market order as such', async () => {
    answers[STATUS] = ok(statusWire({ order_type: 'MKT', limit_price: null }));
    await show();
    expect(page()).toContain('3 contracts, market');
  });
});

describe('screen E: polling', () => {
  it('asks again every 5 seconds while still sending, and stops at a final status', async () => {
    answers[STATUS] = [ok(statusWire({ status: 'sending' })), ok(statusWire({ status: 'sending' })), ok(statusWire({ status: 'working' }))];
    await show();
    expect(count(STATUS)).toBe(1);
    await tick(5_000);
    expect(count(STATUS)).toBe(2);
    await tick(5_000);
    expect(count(STATUS)).toBe(3);
    expect(screen.getByRole('status')).toHaveTextContent('Working');
    await tick(60_000);
    expect(count(STATUS)).toBe(3);
  });

  it('does not ask while the page is hidden, and asks again when it is shown', async () => {
    answers[STATUS] = ok(statusWire({ status: 'sending' }));
    await show();
    visibility = 'hidden';
    await tick(30_000);
    expect(count(STATUS)).toBe(1);
    visibility = 'visible';
    await tick(5_000);
    expect(count(STATUS)).toBe(2);
  });

  it('stops asking when the screen is left', async () => {
    answers[STATUS] = ok(statusWire({ status: 'sending' }));
    await show();
    cleanup();
    await tick(60_000);
    expect(count(STATUS)).toBe(1);
  });

  it('keeps the last status when a poll gets no answer, and tries again', async () => {
    answers[STATUS] = [ok(statusWire({ status: 'sending' })), 'throw', ok(statusWire({ status: 'filled' }))];
    await show();
    await tick(5_000);
    expect(screen.getByRole('status')).toHaveTextContent('Still sending');
    await tick(5_000);
    expect(screen.getByRole('status')).toHaveTextContent('Filled');
  });

  it('says there is no connection when the first answer never comes, and can try again', async () => {
    answers[STATUS] = ['throw', ok(statusWire())];
    await show();
    expect(page()).toContain('No connection');
    await press('Check again');
    expect(screen.getByRole('status')).toHaveTextContent('Working');
  });

  it('shows the server words when the order is not known', async () => {
    answers[STATUS] = { status: 404, body: { detail: 'No such phone order' } };
    await show();
    expect(page()).toContain('No such phone order');
  });
});

describe('screen E: cancel', () => {
  it.each(['working', 'partially_filled'])('is offered for %s and for nothing else', async (status) => {
    answers[STATUS] = ok(statusWire({ status }));
    await show();
    expect(button('Cancel order')).toBeEnabled();
  });

  it.each(['sending', 'filled', 'unknown', 'not_sent', 'tracked', 'unreadable'])('is not offered for %s', async (status) => {
    answers[STATUS] = ok(statusWire({ status }));
    await show();
    expect(screen.queryByRole('button', { name: 'Cancel order' })).toBeNull();
  });

  it('asks the server once and shows the result with what happened to the books', async () => {
    answers[CANCEL] = ok(statusWire({ status: 'canceled', books: 'removed', message: 'The unfilled order was cancelled and its Portfolio row removed.' }));
    await show();
    const cancel = button('Cancel order');
    fireEvent.click(cancel);
    fireEvent.click(cancel);
    await settle();
    expect(count(CANCEL)).toBe(1);
    expect(screen.getByRole('status')).toHaveTextContent('Cancelled');
    expect(page()).toContain('The unfilled order was cancelled and its Portfolio row removed.');
    expect(screen.queryByRole('button', { name: 'Cancel order' })).toBeNull();
    // The cancel already applied the books: nothing is reconciled a second time.
    expect(count(RECONCILE)).toBe(0);
  });

  it('shows a cancel that the broker has not yet confirmed, and keeps the order cancellable', async () => {
    answers[CANCEL] = ok(statusWire({ status: 'cancel_requested', books: 'unchanged', message: 'Cancel requested. Check again shortly.' }));
    await show();
    await press('Cancel order');
    expect(page()).toContain('Cancel requested. Check again shortly.');
    expect(count(RECONCILE)).toBe(0);
  });

  it.each([
    [502, 'cancel_failed', 'The broker did not accept the cancel.'],
    [503, 'release_failed', 'The order was cancelled but the books could not be updated.'],
  ])('shows %s %s in the server words', async (status, code, detail) => {
    answers[CANCEL] = { status, body: { detail, code } };
    await show();
    await press('Cancel order');
    expect(page()).toContain(detail);
    expect(count(CANCEL)).toBe(1);
  });

  it('does not repeat a cancel whose answer is lost, and shows the status again', async () => {
    answers[CANCEL] = 'throw';
    await show();
    await press('Cancel order');
    expect(page()).toContain('No connection');
    await tick(120_000);
    expect(count(CANCEL)).toBe(1);
  });

  it('is disabled while offline', async () => {
    await show();
    await goOnline(false);
    expect(button('Cancel order')).toBeDisabled();
    await press('Cancel order');
    expect(count(CANCEL)).toBe(0);
  });
});

describe('screen E: the books after an order that ended unfilled', () => {
  it.each(['canceled', 'expired', 'rejected'])('reconciles %s once per visit and shows the result', async (status) => {
    answers[STATUS] = ok(statusWire({ status }));
    answers[RECONCILE] = ok(statusWire({ status, books: 'released', message: 'The Portfolio row was removed and the daily count released.' }));
    await show();
    expect(count(RECONCILE)).toBe(1);
    expect(page()).toContain('The Portfolio row was removed and the daily count released.');
    await tick(120_000);
    expect(count(RECONCILE)).toBe(1);
  });

  it.each(['working', 'filled', 'sending', 'unknown', 'not_sent', 'tracked'])('does not reconcile %s', async (status) => {
    answers[STATUS] = ok(statusWire({ status }));
    await show();
    await tick(10_000);
    expect(count(RECONCILE)).toBe(0);
  });

  it('shows a reconcile that failed in the server words and does not repeat it', async () => {
    answers[STATUS] = ok(statusWire({ status: 'canceled' }));
    answers[RECONCILE] = { status: 503, body: { detail: 'The books could not be updated. Open this order again to retry.', code: 'release_failed' } };
    await show();
    expect(page()).toContain('The books could not be updated.');
    await tick(120_000);
    expect(count(RECONCILE)).toBe(1);
  });

  it('waits for a connection and then reconciles, once', async () => {
    online = false;
    answers[STATUS] = ok(statusWire({ status: 'canceled' }));
    await show();
    expect(count(RECONCILE)).toBe(0);
    await goOnline(true);
    expect(count(RECONCILE)).toBe(1);
  });
});

describe('screen E: leaving', () => {
  it('Done goes back to the Scan tab', async () => {
    answers[STATUS] = ok(statusWire({ status: 'filled' }));
    await show();
    await press('Done');
    expect(window.location.hash).toBe('#/scan');
  });

  it('shows what the confirm said when no order was sent', async () => {
    const { rememberConfirmed } = await import('../Order/confirmNote');
    rememberConfirmed({
      result: 'not_sent', rec_id: REC_ID, action: 'order', contract: 'AAPL|195|2027-01-15|C', quantity: 3,
      order_type: 'LMT', limit_price: 6.4, order_id: null, reason: 'The broker rejected the price.',
    });
    answers[STATUS] = ok(statusWire({ status: 'not_sent' }));
    await show();
    expect(page()).toContain('The broker rejected the price.');
  });
});

describe('My phone orders', () => {
  const list = async () => {
    cleanup();
    window.location.hash = '#/order/list';
    render(<OrderListScreen />);
    await settle();
  };

  it('lists the orders, newest first as the server sends them, each opening its status', async () => {
    answers['GET /api/phone-orders'] = ok(ordersWire());
    await list();
    expect(page()).toContain('AAPL 195C 01/15/27');
    expect(page()).toContain('3 × limit $6.40');
    expect(page()).toContain('1 × market');
    const links = screen.getAllByRole('link', { name: /Open status/ });
    expect(links.map((l) => l.getAttribute('href'))).toEqual([orderStatusHash(REC_ID), orderStatusHash('REC-1765450000001-CD34')]);
  });

  it('says so when there are none', async () => {
    answers['GET /api/phone-orders'] = ok({ orders: [] });
    await list();
    expect(page()).toContain('No phone orders in the last 7 days.');
  });

  it('needs a connection and can try again', async () => {
    answers['GET /api/phone-orders'] = ['throw', ok(ordersWire())];
    await list();
    expect(page()).toContain('Orders need a connection');
    await press('Check again');
    expect(page()).toContain('AAPL 195C 01/15/27');
  });

  it('is reachable from the Scan tab', async () => {
    answers['GET /api/scan-jobs/entries'] = ok(scanEntries);
    answers['GET /api/scan-jobs'] = ok(scanJobs());
    answers['GET /api/scan-jobs/manual'] = ok(manualRuns());
    cleanup();
    render(<ScanScreen />);
    await settle();
    expect(screen.getByRole('link', { name: 'My phone orders' }).getAttribute('href')).toBe('#/order/list');
  });
});
