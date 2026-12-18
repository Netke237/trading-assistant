import { setApiBase } from '@/lib/apiBase';
import * as lockState from '../lockState';
import {
  cancelOrder, confirmOrder, fetchExitMethod, fetchOrderStatus, fetchOrders, previewOrder, reconcileOrder,
  type OrderRef,
} from '../phoneOrders';
import { JOB_ID, REC_ID, exitMethodsWire } from '../../../__mocks__/mobileScanFakes';

const API = 'https://api.example.test';
const BASE = `${API}/api/phone-orders`;
const REF: OrderRef = { origin: 'phone', id: JOB_ID, symbol: 'AAPL' };
let calls: Array<{ url: string; init?: RequestInit }>;
let reply: { status: number; body: unknown } | 'throw' | 'hang';

beforeEach(() => {
  setApiBase(API);
  lockState.resetLockState();
  calls = [];
  reply = { status: 200, body: {} };
  window.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const now = reply;
    if (now === 'throw') throw new TypeError('Failed to fetch');
    if (now === 'hang') return new Promise(() => {});
    return { status: now.status, ok: now.status >= 200 && now.status < 300, json: async () => now.body };
  }) as unknown as typeof window.fetch;
});
afterEach(() => { setApiBase(null); jest.useRealTimers(); });

const sent = () => calls.map((c) => [
  `${c.init?.method ?? 'GET'} ${c.url}`, c.init?.body === undefined ? undefined : JSON.parse(String(c.init.body)),
]);

const previewWire = {
  draft_id: 'd1', rec_id: REC_ID, expires_at: '2099-01-01T00:00:00+00:00', action: 'order', broker: 'Tradier paper',
  symbol: 'AAPL', contract: 'AAPL|195|2027-01-15|C', order_type: 'LMT', limit_price: 6.4, quantity: 2, max_quantity: 2,
  stock_stop: 188.5, max_loss: 1280, scan_price: 190.5, live_price: 191, option_price: 6.4,
  earnings: { days: 45, zone: 'none', reason: null, unknown: false }, warnings: [],
  pick: { method: 'ladder', row: 0, stop_basis: 'stock', rows: [] }, passkey: { challenge: 'abc' },
};

describe('exit methods', () => {
  it('POSTs the reference, the contract choice and the method, and nothing else', async () => {
    reply = { status: 200, body: exitMethodsWire() };
    const got = await fetchExitMethod({ ...REF, extra: 'x' } as OrderRef, 'auto', 'ladder');
    expect(got).toEqual({ status: 'ok', data: exitMethodsWire() });
    expect(sent()).toEqual([[`POST ${BASE}/exit-methods`, { ref: REF, contract: 'auto', method: 'ladder' }]]);
    expect(calls[0].init?.credentials).toBe('include');
    expect(calls[0].init?.cache).toBe('no-store');
  });

  it('passes on a refusal with its code and message', async () => {
    reply = { status: 422, body: { detail: 'This scan is from an earlier trading day. Run a new scan.', code: 'stale_run' } };
    expect(await fetchExitMethod(REF, 2, 'monte_carlo')).toEqual({
      status: 'refused', code: 'stale_run', detail: 'This scan is from an earlier trading day. Run a new scan.', httpStatus: 422,
    });
  });

  it('is offline without an answer, and never asks twice', async () => {
    reply = 'throw';
    expect(await fetchExitMethod(REF, 'auto', 'ladder')).toEqual({ status: 'offline' });
    expect(calls).toHaveLength(1);
  });

  it('gives up after a minute of silence', async () => {
    jest.useFakeTimers();
    reply = 'hang';
    const waiting = fetchExitMethod(REF, 'auto', 'monte_carlo');
    await jest.advanceTimersByTimeAsync(61_000);
    expect(await waiting).toEqual({ status: 'offline' });
  });

  it.each([
    {}, { ...exitMethodsWire(), rows: 'x' }, { ...exitMethodsWire(), result_id: 7 },
    { ...exitMethodsWire(), rows: [{ row: 0, label: 'T1', price: 'NaN' }] },
    { ...exitMethodsWire(), method: 'arithmetic' },
  ])('treats a wrong shape as unavailable: %j', async (bad) => {
    reply = { status: 200, body: bad };
    expect(await fetchExitMethod(REF, 'auto', 'ladder')).toEqual({ status: 'unavailable' });
  });

  it('reports a 401 so the app locks', async () => {
    const report = jest.spyOn(lockState, 'reportUnauthorized');
    reply = { status: 401, body: { detail: 'Not signed in' } };
    const got = await fetchExitMethod(REF, 'auto', 'ladder');
    expect(got).toEqual({ status: 'refused', code: null, detail: 'Not signed in', httpStatus: 401 });
    expect(report).toHaveBeenCalledTimes(1);
    report.mockRestore();
  });
});

describe('the other order calls', () => {
  it('previews with references and choices only', async () => {
    reply = { status: 200, body: previewWire };
    const got = await previewOrder({
      ref: REF, contract: 2, orderType: 'MKT', quantity: null,
      pick: { resultId: 'result-1', exitMethod: 'ladder', row: null, stopBasis: 'premium' },
      confirmReject: false, action: 'track',
    });
    expect(got).toEqual({ status: 'ok', data: previewWire });
    expect(sent()).toEqual([[`POST ${BASE}/preview`, {
      ref: REF, contract: 2, order_type: 'MKT', quantity: null,
      pick: { result_id: 'result-1', method: 'ladder', row: null, stop_basis: 'premium' },
      confirm_reject: false, action: 'track',
    }]]);
  });

  it('confirms with the draft and the passkey assertion', async () => {
    const answer = {
      result: 'sent', rec_id: REC_ID, action: 'order', contract: 'AAPL|195|2027-01-15|C', quantity: 2,
      order_type: 'LMT', limit_price: 6.4, order_id: '77', reason: null,
    };
    reply = { status: 200, body: answer };
    expect(await confirmOrder('d1', { id: 'cred' })).toEqual({ status: 'ok', data: answer });
    expect(sent()).toEqual([[`POST ${BASE}/confirm`, { draft_id: 'd1', assertion: { id: 'cred' } }]]);
  });

  it('reads the status and the list with GETs', async () => {
    const status = {
      rec_id: REC_ID, status: 'working', contract: 'AAPL|195|2027-01-15|C', quantity: 2, order_type: 'LMT',
      limit_price: 6.4, filled_quantity: 0, avg_fill_price: null,
    };
    reply = { status: 200, body: status };
    expect(await fetchOrderStatus(REC_ID)).toEqual({ status: 'ok', data: status });
    const row = { rec_id: REC_ID, label: 'AAPL 195C 01/15/27', quantity: 2, order_type: 'LMT', limit_price: 6.4, created_at: 'x' };
    reply = { status: 200, body: { orders: [row] } };
    expect(await fetchOrders()).toEqual({ status: 'ok', data: [row] });
    expect(sent()).toEqual([[`GET ${BASE}/${REC_ID}`, undefined], [`GET ${BASE}`, undefined]]);
  });

  it('cancels and reconciles with a POST without a body', async () => {
    const done = { rec_id: REC_ID, status: 'canceled', books: 'removed', message: 'Nothing was filled.' };
    reply = { status: 200, body: done };
    expect(await cancelOrder(REC_ID)).toEqual({ status: 'ok', data: done });
    expect(await reconcileOrder(REC_ID)).toEqual({ status: 'ok', data: done });
    expect(sent()).toEqual([[`POST ${BASE}/${REC_ID}/cancel`, undefined], [`POST ${BASE}/${REC_ID}/reconcile`, undefined]]);
  });

  it('sends nothing for a rec id of another shape', async () => {
    for (const call of [fetchOrderStatus, cancelOrder, reconcileOrder]) {
      expect(await call('REC-1/../x')).toEqual({ status: 'unavailable' });
    }
    expect(calls).toEqual([]);
  });
});
