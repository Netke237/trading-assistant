import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '@/lib/mobile/lockState';
import { resetOrderChoices, saveExitResult, setAction, setPick } from '@/lib/mobile/orderChoice';
import type { OrderRef } from '@/lib/mobile/phoneOrders';
import { orderHash, orderStatusHash } from '@/lib/mobile/router';
import { OrderScreen } from '../Order';
import { fixture, installAuthenticator } from '../../../__mocks__/mobileAuthFakes';
import { JOB_ID, REC_ID, confirmWire, exitMethodsWire, previewWire } from '../../../__mocks__/mobileScanFakes';

// The phone tree must not load a desktop store, directly or through a helper.
jest.mock('@/lib/scanStore', () => { throw new Error('desktop store imported'); });

const API = 'https://api.example.test';
const REF: OrderRef = { origin: 'phone', id: JOB_ID, symbol: 'AAPL' };
const PREVIEW = 'POST /api/phone-orders/preview';
const CONFIRM = 'POST /api/phone-orders/confirm';
type Answer = { status: number; body: unknown } | 'throw';
let answers: Record<string, Answer | Answer[]>;
let log: string[];
let bodies: Array<{ key: string; body: any }>;
let authenticator: ReturnType<typeof installAuthenticator>;
let online = true;

const refusal = (status: number, code: string, detail: string): Answer => ({ status, body: { detail, code } });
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
  authenticator = installAuthenticator();
  log = [];
  bodies = [];
  answers = { [PREVIEW]: { status: 200, body: previewWire() }, [CONFIRM]: { status: 200, body: confirmWire() } };
  window.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${url.replace(API, '')}`;
    log.push(key);
    if (init?.body) bodies.push({ key, body: JSON.parse(String(init.body)) });
    const given = answers[key];
    const answer = Array.isArray(given) ? (given.length > 1 ? given.shift()! : given[0]) : given ?? { status: 404, body: { detail: 'Not found' } };
    if (answer === 'throw') throw new TypeError('Failed to fetch');
    return { status: answer.status, ok: answer.status < 300, json: async () => answer.body };
  }) as unknown as typeof window.fetch;
  // What screens C and C2 leave behind: a calculated ladder, row T1 picked.
  saveExitResult(REF, 'auto', exitMethodsWire() as never);
  setPick(REF, { resultId: 'result-1', exitMethod: 'ladder', row: 0, stopBasis: 'stock' });
});
afterEach(() => { cleanup(); setApiBase(null); jest.useRealTimers(); });

const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await jest.advanceTimersByTimeAsync(10); });
const page = () => document.body.textContent ?? '';
const button = (name: string | RegExp) => screen.getByRole('button', { name });
const press = async (name: string | RegExp) => { fireEvent.click(button(name)); await settle(); };
const value = (label: string) => screen.getByText(label).nextElementSibling?.textContent;
const count = (key: string) => log.filter((k) => k === key).length;

async function review() {
  cleanup();
  window.location.hash = orderHash(REF, 'review');
  render(<OrderScreen order={REF} step="review" />);
  await settle();
}

describe('screen D: the re-check', () => {
  it('asks the server for the preview with the choices made, and nothing else', async () => {
    await review();
    expect(log).toEqual([PREVIEW]);
    expect(bodies[0].body).toEqual({
      ref: REF, contract: 'auto', order_type: 'LMT', quantity: null,
      pick: { result_id: 'result-1', method: 'ladder', row: 0, stop_basis: 'stock' }, confirm_reject: false, action: 'order',
    });
  });

  it('shows what will be sent, exactly as the server worked it out', async () => {
    await review();
    expect(page()).toContain('Re-checked just now');
    expect(value('Broker')).toBe('Tradier paper');
    expect(value('Contract')).toBe('AAPL 195C 01/15/27');
    expect(value('Action')).toBe('Buy to open');
    expect(value('Order')).toBe('Limit');
    expect(value('Limit price')).toBe('$6.40');
    expect(value('Quantity')).toBe('3');
    expect(value('Stock stop')).toBe('$188.50');
    expect(value('Max loss')).toBe('$1920.00');
    expect(value('Option price now')).toBe('$6.35');
    expect(page()).toContain('Exit: Ladder');
    expect(page()).toContain('T1 $202.00');
    expect(page()).toContain('Judged on the stock stop');
    expect(page()).toContain('No stop-loss order is sent to the broker. The stop is an alert only.');
    expect(button('Confirm with fingerprint')).toBeEnabled();
  });

  it('shows a market order as such', async () => {
    answers[PREVIEW] = { status: 200, body: previewWire({ order_type: 'MKT', limit_price: null }) };
    await review();
    expect(value('Order')).toBe('Market');
    expect(screen.queryByText('Limit price')).toBeNull();
  });

  it('prints the earnings line and every warning', async () => {
    answers[PREVIEW] = { status: 200, body: previewWire({
      earnings: { days: 12, zone: 'yellow', reason: 'Earnings in 12d, you will hold through them', unknown: false },
      warnings: ['Spread is wide.', 'Price moved 2% since the scan.'],
    }) };
    await review();
    expect(page()).toContain('Earnings in 12d, you will hold through them');
    expect(page()).toContain('Spread is wide.');
    expect(page()).toContain('Price moved 2% since the scan.');
  });

  it('says so when the earnings date is not known', async () => {
    answers[PREVIEW] = { status: 200, body: previewWire({ earnings: { days: null, zone: 'none', reason: null, unknown: true } }) };
    await review();
    expect(page()).toContain('Earnings date unknown');
  });

  it('asks for nothing when no exit method was picked', async () => {
    resetOrderChoices();
    await review();
    expect(log).toEqual([]);
    expect(page()).toContain('Choose an exit method first');
    expect(screen.getByRole('link', { name: /Back/ }).getAttribute('href')).toBe(orderHash(REF));
    expect(screen.queryByRole('button', { name: 'Confirm with fingerprint' })).toBeNull();
  });

  it('shows a track-only review without a broker, an order or the stop line', async () => {
    setAction(REF, 'track');
    answers[PREVIEW] = { status: 200, body: previewWire({ action: 'track', broker: null, order_type: null, limit_price: null }) };
    await review();
    expect(bodies[0].body.action).toBe('track');
    expect(page()).toContain('No order is sent. This is tracked in Portfolio only.');
    expect(screen.queryByText('Broker')).toBeNull();
    expect(page()).not.toContain('No stop-loss order is sent to the broker');
  });
});

describe('screen D: quantity', () => {
  it('can only go down, one at a time, and the server checks again each time', async () => {
    await review();
    expect(screen.queryByRole('button', { name: /more/i })).toBeNull();
    answers[PREVIEW] = { status: 200, body: previewWire({ quantity: 2, max_loss: 1280 }) };
    await press('One fewer contract');
    expect(bodies[1].body.quantity).toBe(2);
    expect(value('Quantity')).toBe('2');
    expect(value('Max loss')).toBe('$1280.00');
    answers[PREVIEW] = { status: 200, body: previewWire({ quantity: 1, max_loss: 640 }) };
    await press('One fewer contract');
    expect(bodies[2].body.quantity).toBe(1);
    expect(button('One fewer contract')).toBeDisabled();
  });
});

describe('screen D: a refused preview', () => {
  it.each([
    ['stale_run', 'This scan is from an earlier trading day. Run it again.'],
    ['bearish', 'Bearish orders are not available.'],
    ['no_contract', 'The contract is not in the scan.'],
    ['earnings_red', 'Earnings are too close.'],
    ['earnings_unverifiable', 'The earnings date cannot be checked.'],
    ['no_live_quote', 'No live quote right now.'],
    ['no_stop', 'No stop level.'],
    ['daily_count', 'Daily order count reached.'],
    ['pick_required', 'Pick an exit method.'],
    ['over_limit', 'Over a risk limit.'],
    ['method_unavailable', 'Calculate the method again.'],
    ['card_not_found', 'Trade card not available'],
    ['duplicate_contract', 'You already have this contract.'],
  ])('shows the server words for %s and offers no confirmation', async (code, detail) => {
    answers[PREVIEW] = refusal(code === 'card_not_found' ? 404 : 422, code, detail);
    await review();
    expect(page()).toContain(detail);
    expect(screen.queryByRole('button', { name: 'Confirm with fingerprint' })).toBeNull();
    expect(screen.queryByRole('checkbox')).toBeNull();
    expect(count(CONFIRM)).toBe(0);
    await act(async () => { await jest.advanceTimersByTimeAsync(120_000); });
    expect(count(PREVIEW)).toBe(1);
  });

  it('asks for the REJECT confirmation, and previews again once it is ticked', async () => {
    answers[PREVIEW] = [
      refusal(422, 'reject_unconfirmed', 'The scan rated this REJECT. Confirm that you want it anyway.'),
      { status: 200, body: previewWire() },
    ];
    await review();
    expect(page()).toContain('The scan rated this REJECT');
    expect(screen.queryByRole('button', { name: 'Confirm with fingerprint' })).toBeNull();
    fireEvent.click(screen.getByRole('checkbox', { name: /rated this REJECT/ }));
    await settle();
    expect(bodies[1].body.confirm_reject).toBe(true);
    expect(button('Confirm with fingerprint')).toBeEnabled();
    expect(screen.getByRole('checkbox', { name: /rated this REJECT/ })).toBeChecked();
  });

  it('says a lost connection plainly and does not ask again by itself', async () => {
    answers[PREVIEW] = 'throw';
    await review();
    expect(page()).toContain('No connection');
    await act(async () => { await jest.advanceTimersByTimeAsync(120_000); });
    expect(count(PREVIEW)).toBe(1);
    answers[PREVIEW] = { status: 200, body: previewWire() };
    await press('Check again');
    expect(button('Confirm with fingerprint')).toBeEnabled();
  });

  it('cannot be confirmed once the draft has expired, and checks again on request', async () => {
    answers[PREVIEW] = { status: 200, body: previewWire({ expires_at: new Date(2026, 11, 2, 10, 5).toISOString() }) };
    await review();
    expect(button('Confirm with fingerprint')).toBeEnabled();
    await act(async () => { await jest.advanceTimersByTimeAsync(6 * 60_000); });
    expect(button('Confirm with fingerprint')).toBeDisabled();
    expect(page()).toContain('This check has expired');
    answers[PREVIEW] = { status: 200, body: previewWire() };
    await press('Check again');
    expect(button('Confirm with fingerprint')).toBeEnabled();
  });
});

describe('screen D: confirm', () => {
  it('checks the fingerprint for the draft, posts the assertion once and opens the status of the order', async () => {
    await review();
    await press('Confirm with fingerprint');
    expect(authenticator.get).toHaveBeenCalledTimes(1);
    const { publicKey } = authenticator.get.mock.calls[0][0] as { publicKey: PublicKeyCredentialRequestOptions };
    expect(publicKey.userVerification).toBe('required');
    expect(log).toEqual([PREVIEW, CONFIRM]);
    expect(bodies[1].body).toEqual({ draft_id: 'draft-1', assertion: fixture.login.credential });
    expect(window.location.hash).toBe(orderStatusHash(REC_ID));
  });

  it('sends the same draft only once however often the button is pressed', async () => {
    await review();
    const confirm = button('Confirm with fingerprint');
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    await settle();
    await act(async () => { await jest.advanceTimersByTimeAsync(120_000); });
    expect(count(CONFIRM)).toBe(1);
    expect(authenticator.get).toHaveBeenCalledTimes(1);
  });

  it.each(['not_sent', 'unknown'])('opens the status screen for the answer %s', async (result) => {
    answers[CONFIRM] = { status: 200, body: confirmWire({ result, order_id: null, reason: 'The broker said no.' }) };
    await review();
    await press('Confirm with fingerprint');
    expect(window.location.hash).toBe(orderStatusHash(REC_ID));
    expect(count(CONFIRM)).toBe(1);
  });

  it('finishes a track-only order on the spot, with a way out', async () => {
    setAction(REF, 'track');
    answers[PREVIEW] = { status: 200, body: previewWire({ action: 'track', broker: null, order_type: null, limit_price: null }) };
    answers[CONFIRM] = { status: 200, body: confirmWire({ result: 'tracked', action: 'track', order_id: null }) };
    await review();
    await press('Confirm with fingerprint');
    expect(window.location.hash).toBe(orderHash(REF, 'review'));
    expect(page()).toContain('Tracked in Portfolio. No order was sent.');
    expect(button('Done')).toBeEnabled();
    expect(screen.queryByRole('button', { name: 'Confirm with fingerprint' })).toBeNull();
    fireEvent.click(button('Done'));
    expect(window.location.hash).toBe(`#/scan/${JOB_ID}`);
  });

  it('goes to the status of the order when the answer is lost, and never posts again', async () => {
    answers[CONFIRM] = 'throw';
    await review();
    await press('Confirm with fingerprint');
    expect(window.location.hash).toBe(orderStatusHash(REC_ID));
    await act(async () => { await jest.advanceTimersByTimeAsync(300_000); });
    expect(count(CONFIRM)).toBe(1);
  });

  it('goes to the status of the order when the answer cannot be read', async () => {
    answers[CONFIRM] = { status: 500, body: 'Internal Server Error' };
    await review();
    await press('Confirm with fingerprint');
    expect(window.location.hash).toBe(orderStatusHash(REC_ID));
    expect(count(CONFIRM)).toBe(1);
  });

  it('treats a server error with a message as a lost answer too: the order may have gone out', async () => {
    answers[CONFIRM] = refusal(500, 'oops', 'Something broke.');
    await review();
    await press('Confirm with fingerprint');
    expect(window.location.hash).toBe(orderStatusHash(REC_ID));
    expect(count(CONFIRM)).toBe(1);
    expect(count(PREVIEW)).toBe(1);
  });

  it('sends nothing when the fingerprint prompt is cancelled, and may be tried again', async () => {
    authenticator.get.mockRejectedValueOnce(new DOMException('cancelled', 'NotAllowedError'));
    await review();
    await press('Confirm with fingerprint');
    expect(count(CONFIRM)).toBe(0);
    expect(page()).toContain('The fingerprint check was cancelled. Nothing was sent.');
    await press('Confirm with fingerprint');
    expect(count(CONFIRM)).toBe(1);
    expect(count(PREVIEW)).toBe(1);
  });

  it.each([
    [403, 'passkey_failed', 'The fingerprint was not accepted.'],
    [412, 'review_changed', 'The numbers changed. Check them again.'],
    [409, 'draft_gone', 'This check is no longer valid.'],
    [429, 'too_many_attempts', 'Too many tries. Wait a little.'],
    [422, 'earnings_red', 'Earnings are too close.'],
  ])('shows %s %s in the server words, then checks again with a new draft and never confirms by itself', async (status, code, detail) => {
    answers[CONFIRM] = refusal(status, code, detail);
    answers[PREVIEW] = [
      { status: 200, body: previewWire({ draft_id: 'draft-1' }) },
      { status: 200, body: previewWire({ draft_id: 'draft-2' }) },
    ];
    await review();
    await press('Confirm with fingerprint');
    expect(page()).toContain(detail);
    expect(count(PREVIEW)).toBe(2);
    expect(count(CONFIRM)).toBe(1);
    expect(window.location.hash).toBe(orderHash(REF, 'review'));
    await act(async () => { await jest.advanceTimersByTimeAsync(120_000); });
    expect(count(CONFIRM)).toBe(1);
    answers[CONFIRM] = { status: 200, body: confirmWire() };
    await press('Confirm with fingerprint');
    expect(bodies[bodies.length - 1].body.draft_id).toBe('draft-2');
    expect(window.location.hash).toBe(orderStatusHash(REC_ID));
  });
});

describe('screen D: offline', () => {
  it('disables every order control and sends nothing, then or later', async () => {
    await review();
    await goOnline(false);
    expect(page()).toContain('Offline');
    expect(button('Confirm with fingerprint')).toBeDisabled();
    expect(button('One fewer contract')).toBeDisabled();
    await press('Confirm with fingerprint');
    await goOnline(true);
    await act(async () => { await jest.advanceTimersByTimeAsync(120_000); });
    expect(log).toEqual([PREVIEW]);
    expect(authenticator.get).not.toHaveBeenCalled();
  });

  it('disables the REJECT tick while offline', async () => {
    answers[PREVIEW] = refusal(422, 'reject_unconfirmed', 'The scan rated this REJECT. Confirm that you want it anyway.');
    await review();
    await goOnline(false);
    expect(screen.getByRole('checkbox')).toBeDisabled();
  });

  it('does not preview at all while offline', async () => {
    online = false;
    await review();
    expect(log).toEqual([]);
    expect(page()).toContain('Offline');
  });
});
