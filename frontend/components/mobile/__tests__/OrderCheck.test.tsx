/**
 * The "Paper order" box (MOBILE-ORDER-BLOCK-REASONS T2, #976): every trade card, and the
 * order screens reached by a direct link, say whether the card can be ordered and why,
 * in the server's words (GET /api/phone-orders/checks/<origin>/<id>/<SYM>).
 */
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '@/lib/mobile/lockState';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { getOrderChoice, resetOrderChoices, saveExitResult, setPick } from '@/lib/mobile/orderChoice';
import type { OrderRef } from '@/lib/mobile/phoneOrders';
import { orderHash } from '@/lib/mobile/router';
import { OrderScreen } from '../Order';
import { TradeCardScreen } from '../ScanJobs/TradeCardScreen';
import {
  JOB_ID, cardBody, exitMethodsWire, orderCardWire, orderCheckWire, previewWire, stockCardWire,
} from '../../../__mocks__/mobileScanFakes';

jest.mock('@/lib/scanStore', () => { throw new Error('desktop store imported'); });

const API = 'https://api.example.test';
const REF: OrderRef = { origin: 'phone', id: JOB_ID, symbol: 'AAPL' };
const CARD = `GET /api/scan-jobs/${JOB_ID}/card/AAPL`;
const CHECK = `GET /api/phone-orders/checks/phone/${JOB_ID}/AAPL`;
const CHECKED_AT = '2026-12-02T15:00:00+00:00';
const LATER = 'Size, daily budget and duplicate positions are checked on review.';

let answers: Record<string, { status: number; body: unknown } | 'throw' | 'hang'>;
let log: string[];
let bodies: Array<{ key: string; body: any }>;
let online = true;

const checkWire = orderCheckWire;
const reason = (code: string, message: string, fix: string) => ({ code, message, fix });
const BEARISH = reason('bearish', 'Server bearish words.', 'Server bearish fix.');
const REJECT_TEXT = 'The scan rated this REJECT. I want to order it anyway.';
const CONFIRM_WIRE = checkWire({
  state: 'confirm', needs_ok: true, reasons: [reason('reject_unconfirmed', 'Server REJECT words.', 'Server REJECT fix.')],
});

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
    [CARD]: { status: 200, body: cardBody('options', orderCardWire(), { origin: 'phone', id: JOB_ID, scan_id: null }) },
    [CHECK]: { status: 200, body: checkWire() },
  };
  window.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${url.replace(API, '')}`;
    log.push(key);
    if (init?.body) bodies.push({ key, body: JSON.parse(String(init.body)) });
    const answer = answers[key] ?? { status: 404, body: { detail: 'Trade card not available' } };
    if (answer === 'throw') throw new TypeError('Failed to fetch');
    if (answer === 'hang') return new Promise(() => {});
    return { status: answer.status, ok: answer.status < 300, json: async () => answer.body };
  }) as unknown as typeof window.fetch;
});
afterEach(() => { cleanup(); setApiBase(null); jest.useRealTimers(); });

const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await jest.advanceTimersByTimeAsync(10); });
const showCard = async () => {
  render(<TradeCardScreen source={{ kind: 'job', jobId: JOB_ID, symbol: 'AAPL' }} />);
  await settle();
};
const box = () => screen.getByRole('region', { name: 'Paper order' });
const boxText = () => box().textContent ?? '';
const buttons = () => within(box()).queryAllByRole('button').map((b) => b.textContent);
const rejectBox = () => within(box()).getByRole('checkbox', { name: REJECT_TEXT });
const links = () => within(box()).queryAllByRole('link').map((a) => [a.textContent, a.getAttribute('href')]);

describe('the box on the trade card', () => {
  it('is at the top, above the card figures', async () => {
    await showCard();
    const head = screen.getByRole('article', { name: 'AAPL' });
    // eslint-disable-next-line no-bitwise
    expect(box().compareDocumentPosition(head) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('asks once when the card opens, and never again by itself', async () => {
    await showCard();
    expect(log.filter((r) => r === CHECK)).toHaveLength(1);
    await act(async () => { await jest.advanceTimersByTimeAsync(10 * 60_000); });
    expect(log.filter((r) => r === CHECK)).toHaveLength(1);
  });

  it('says "Checking…" while the answer is on its way, then "Could not check" when none comes', async () => {
    answers[CHECK] = 'hang';
    await showCard();
    expect(boxText()).toContain('Checking…');
    expect(screen.queryByRole('button', { name: 'Prepare paper order' })).toBeNull();
    await act(async () => { await jest.advanceTimersByTimeAsync(60_000); });
    expect(boxText()).toContain('Could not check');
  });

  it('ready: the Prepare button, when it was checked, what the review checks later, and the warnings', async () => {
    answers[CHECK] = { status: 200, body: checkWire({ warnings: ['You will hold through earnings', 'The next earnings date is unknown'] }) };
    await showCard();
    expect(buttons()).toEqual(['Prepare paper order', 'Check again']);
    expect(boxText()).toContain(`Checked ${formatLocalTime(Date.parse(CHECKED_AT))}`);
    expect(boxText()).toContain(LATER);
    expect(boxText()).toContain('You will hold through earnings');
    expect(boxText()).toContain('The next earnings date is unknown');
    fireEvent.click(within(box()).getByRole('button', { name: 'Prepare paper order' }));
    expect(window.location.hash).toBe(orderHash(REF));
  });

  it('confirm: the REJECT reason in the server words, and the OK checkbox before the button', async () => {
    answers[CHECK] = { status: 200, body: CONFIRM_WIRE };
    await showCard();
    expect(boxText()).toContain('Server REJECT words.');
    expect(boxText()).toContain('Server REJECT fix.');
    expect(rejectBox()).not.toBeChecked();
    expect(buttons()).toEqual(['Check again']);
    fireEvent.click(rejectBox());
    expect(rejectBox()).toBeChecked();
    expect(buttons()).toEqual(['Prepare paper order', 'Check again']);
    fireEvent.click(rejectBox());
    expect(rejectBox()).not.toBeChecked();
    expect(buttons()).toEqual(['Check again']);
  });

  it('ready: no REJECT checkbox', async () => {
    await showCard();
    expect(within(box()).queryByRole('checkbox')).toBeNull();
  });

  it('contract needing the OK: the checkbox, and the contract link only once it is ticked', async () => {
    answers[CHECK] = {
      status: 200,
      body: checkWire({
        state: 'contract', orderable_alternative: 0, needs_ok: true,
        reasons: [reason('no_live_quote', 'Server quote words.', 'Server quote fix.')],
      }),
    };
    await showCard();
    expect(links()).toEqual([]);
    fireEvent.click(rejectBox());
    expect(links()).toEqual([['Choose another contract', orderHash(REF, 'contract')]]);
  });

  it('contract: the own contract reason and a link to the contract step, no Prepare button', async () => {
    answers[CHECK] = {
      status: 200,
      body: checkWire({
        state: 'contract', orderable_alternative: 0,
        reasons: [reason('no_live_quote', 'Server quote words.', 'Server quote fix.')],
      }),
    };
    await showCard();
    expect(boxText()).toContain("The card's own contract: Server quote words.");
    expect(boxText()).toContain('Server quote fix.');
    expect(links()).toEqual([['Choose another contract', orderHash(REF, 'contract')]]);
    expect(buttons()).toEqual(['Check again']);
  });

  it('blocked: every reason and its fix in the server words, the tried alternatives, and no Prepare button', async () => {
    answers[CHECK] = {
      status: 200,
      body: checkWire({
        state: 'blocked', contract: null,
        reasons: [reason('put_contract', 'Server put words.', 'Server put fix.')],
        alternatives_tried: [{ index: 0, code: 'earnings_red', message: 'Server earnings words.' }],
      }),
    };
    await showCard();
    for (const text of ['Server put words.', 'Server put fix.', 'Server earnings words.']) expect(boxText()).toContain(text);
    expect(boxText()).toContain(`Checked ${formatLocalTime(Date.parse(CHECKED_AT))}`);
    expect(buttons()).toEqual(['Check again']);
    expect(links()).toEqual([]);
  });

  it("Kenneth's bearish card says why, not just no button", async () => {
    answers[CARD] = { status: 200, body: cardBody('options', orderCardWire({ direction: 'Bearish', finalStatus: 'CAUTION' }), { origin: 'phone', id: JOB_ID, scan_id: null }) };
    answers[CHECK] = { status: 200, body: checkWire({ state: 'blocked', contract: null, reasons: [BEARISH] }) };
    await showCard();
    expect(boxText()).toContain('Server bearish words.');
    expect(boxText()).toContain('Server bearish fix.');
    expect(screen.queryByRole('button', { name: 'Prepare paper order' })).toBeNull();
  });

  it('could not check: says so, and Check again asks once more', async () => {
    answers[CHECK] = { status: 500, body: null };
    await showCard();
    expect(boxText()).toContain('Could not check');
    answers[CHECK] = { status: 200, body: checkWire() };
    fireEvent.click(within(box()).getByRole('button', { name: 'Check again' }));
    await settle();
    expect(log.filter((r) => r === CHECK)).toHaveLength(2);
    expect(buttons()).toEqual(['Prepare paper order', 'Check again']);
  });

  it('an answer of the wrong shape is "could not check", not a verdict', async () => {
    answers[CHECK] = { status: 200, body: { state: 'ready' } };
    await showCard();
    expect(boxText()).toContain('Could not check');
    expect(screen.queryByRole('button', { name: 'Prepare paper order' })).toBeNull();
  });

  it('offline: says the check needs a connection and asks nothing', async () => {
    online = false;
    await showCard();
    expect(boxText()).toContain('The order check needs a connection.');
    expect(log).not.toContain(CHECK);
    expect(screen.queryByRole('button', { name: 'Prepare paper order' })).toBeNull();
  });

  it('a stock card says stock orders are not placed from the phone, and asks nothing', async () => {
    answers[CARD] = { status: 200, body: cardBody('stocks', stockCardWire({ symbol: 'AAPL' }), { origin: 'phone', id: JOB_ID }) };
    await showCard();
    expect(boxText()).toBe('Paper orderStock orders are not placed from the phone.');
    expect(log).toEqual([CARD]);
    expect(screen.queryByRole('button')).toBeNull();
  });
});

describe('the REJECT OK on the card carries into the review (#977)', () => {
  const PREVIEW = 'POST /api/phone-orders/preview';
  const MSFT: OrderRef = { origin: 'phone', id: JOB_ID, symbol: 'MSFT' };
  const picked = (ref: OrderRef) => {
    saveExitResult(ref, 'auto', exitMethodsWire() as never);
    setPick(ref, { resultId: 'result-1', exitMethod: 'ladder', row: 0, stopBasis: 'stock' });
  };
  const review = async (ref: OrderRef) => {
    cleanup();
    window.location.hash = orderHash(ref, 'review');
    render(<OrderScreen order={ref} step="review" />);
    await settle();
  };
  const firstPreview = () => bodies.find((b) => b.key === PREVIEW)?.body;
  beforeEach(() => {
    answers[CHECK] = { status: 200, body: CONFIRM_WIRE };
    answers[PREVIEW] = { status: 200, body: previewWire() };
  });

  it('ticked on the card: kept in memory for this card only, and the first preview sends it', async () => {
    await showCard();
    fireEvent.click(rejectBox());
    expect(getOrderChoice(REF).confirmReject).toBe(true);
    expect(getOrderChoice(MSFT).confirmReject).toBe(false);
    expect(window.localStorage.length).toBe(0);
    picked(REF);
    await review(REF);
    expect(firstPreview().confirm_reject).toBe(true);
  });

  it('not ticked: the first preview is as before, without the OK', async () => {
    await showCard();
    picked(REF);
    await review(REF);
    expect(firstPreview().confirm_reject).toBe(false);
  });

  it('ticked then unticked: the OK is gone', async () => {
    await showCard();
    fireEvent.click(rejectBox());
    fireEvent.click(rejectBox());
    expect(getOrderChoice(REF).confirmReject).toBe(false);
    picked(REF);
    await review(REF);
    expect(firstPreview().confirm_reject).toBe(false);
  });

  it('never reaches another card: ticked on AAPL, the MSFT review asks without it', async () => {
    await showCard();
    fireEvent.click(rejectBox());
    picked(MSFT);
    await review(MSFT);
    expect(firstPreview().confirm_reject).toBe(false);
  });

  it('the review keeps its own checkbox, ticked from the card, if the server still asks', async () => {
    answers[PREVIEW] = { status: 422, body: { detail: 'Server REJECT refusal.', code: 'reject_unconfirmed' } };
    await showCard();
    fireEvent.click(rejectBox());
    picked(REF);
    await review(REF);
    expect(screen.getByRole('checkbox', { name: REJECT_TEXT })).toBeChecked();
  });
});

describe('the order screens reached by a direct link', () => {
  const open = async (step: 'card' | 'contract' = 'card') => {
    cleanup();
    window.location.hash = orderHash(REF, step);
    render(<OrderScreen order={REF} step={step} />);
    await settle();
  };

  it('ready: the steps, after one check', async () => {
    await open();
    expect(page()).toContain('AAPL 195C 01/15/27');
    expect(log).toEqual([CARD, CHECK]);
    expect(screen.queryByRole('region', { name: 'Paper order' })).toBeNull();
  });

  it('blocked: the box instead of the steps', async () => {
    answers[CHECK] = { status: 200, body: checkWire({ state: 'blocked', contract: null, reasons: [BEARISH] }) };
    await open();
    expect(boxText()).toContain('Server bearish words.');
    expect(screen.queryByRole('link', { name: 'Change contract' })).toBeNull();
    expect(screen.queryByRole('button', { name: /Place paper order|Choose an exit method first/ })).toBeNull();
    await open('contract');
    expect(screen.queryByRole('button', { name: /195C/ })).toBeNull();
  });

  it('contract: the box above the steps, and the contract step still works', async () => {
    answers[CHECK] = {
      status: 200,
      body: checkWire({ state: 'contract', orderable_alternative: 0, reasons: [reason('no_live_quote', 'Server quote words.', 'Server quote fix.')] }),
    };
    await open();
    expect(boxText()).toContain("The card's own contract: Server quote words.");
    expect(screen.getByRole('link', { name: 'Change contract' })).toHaveAttribute('href', orderHash(REF, 'contract'));
    await open('contract');
    expect(screen.getByRole('button', { name: /205C/ })).toBeEnabled();
  });

  it('asks the check once across the steps', async () => {
    await open();
    await open('contract');
    await open();
    expect(log.filter((r) => r === CHECK)).toHaveLength(1);
  });

  it('a stock card says the stock line instead of the steps', async () => {
    answers[CARD] = { status: 200, body: cardBody('stocks', stockCardWire({ symbol: 'AAPL' }), { origin: 'phone', id: JOB_ID }) };
    await open();
    expect(page()).toContain('Stock orders are not placed from the phone.');
    expect(log).toEqual([CARD]);
  });
});

const page = () => document.body.textContent ?? '';
