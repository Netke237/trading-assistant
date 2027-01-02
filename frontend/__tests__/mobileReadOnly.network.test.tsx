/**
 * The phone app only reads (MOBILE-P1b B7, #765). The real /m layout and page
 * are mounted, every screen is visited with data on it, every control found is
 * pressed, and what left the app is checked:
 *
 * - requests: GET, plus the allowed writes (the /api/mobile-auth ceremonies,
 *   and the scan Start and Cancel, MOBILE-P2-SCAN-JOBS T6, and the notification subscribe POST and
 *   DELETE, T7, and the exit-method calculation of a paper order, MOBILE-P3-PAPER-TRADE T6), and
 *   nothing else;
 * - browser storage: only the phone's own `bamendjou:mobile*` entries.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import MobileLayout from '../app/(mobile)/m/layout';
import MobilePage from '../app/(mobile)/m/page';
import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '@/lib/mobile/lockState';
import { resetOrderChoices } from '@/lib/mobile/orderChoice';
import { resetMobileData } from '@/lib/mobile/mobileData';
import { reloadPage } from '@/lib/mobile/reloadPage';
import { fixture, installAuthenticator } from '../__mocks__/mobileAuthFakes';
import { API, PATHS, wire } from '../__mocks__/mobileDataFakes';
import {
  ENTRY_ID, JOB_ID, MANUAL_ID, RUN_ID, cardBody, job, manualDetail, manualRuns, optionsCardWire, scanDetail, scanEntries,
  scanJobs, scheduledRun, exitMethodsWire, orderCardWire, previewWire, confirmWire, statusWire, ordersWire, REC_ID,
  orderCheckWire,
} from '../__mocks__/mobileScanFakes';
import { installFakeIndexedDB } from '../__mocks__/fakeIndexedDB';
import parity from '../../backend/tests/fixtures/ups_display_parity.json';

jest.mock('@/lib/mobile/reloadPage', () => ({ reloadPage: jest.fn() }));
// The walk over every control is long (the trade-card links added more), more so on a loaded machine.
jest.setTimeout(600_000);

const AUTH = '/api/mobile-auth/';
const CEREMONIES = ['register/begin', 'register/finish', 'login/begin', 'login/finish', 'logout']
  .map((step) => `POST ${API}${AUTH}${step}`);
const SCAN = '/api/scan-jobs';
const SCAN_PATHS = [
  `${SCAN}/entries`, SCAN, `${SCAN}/${JOB_ID}`, `${SCAN}/scheduled/${RUN_ID}`,
  // The PC's manual runs (MOBILE-SCAN-RESULTS-812): the Scan tab's section and the manual run screen.
  `${SCAN}/manual`, `${SCAN}/manual/options`,
];
/** The read-only trade card of the first candidate, from each of the three sources. */
const CARD_PATHS = [
  `${SCAN}/${JOB_ID}/card/AAPL`, `${SCAN}/scheduled/${RUN_ID}/card/AAPL`,
  `${SCAN}/manual/options/${MANUAL_ID}/card/AAPL`,
];
/** The other candidates' card links are the same link again: found, but not walked (the walk is slow). */
const SAME_CARD_LINKS = ['Open trade card for MSFT', 'Open trade card for TSLA'];
/** The two scan writes: Start, and Cancel of a live job. Nothing else may be posted. */
const SCAN_WRITES = [`POST ${API}${SCAN}`, `POST ${API}${SCAN}/${JOB_ID}/cancel`];
/** The labels of the controls that write: pressed only by the dedicated scan test. */
const SCAN_WRITE_CONTROLS = ['Start Swing options', 'Start Stock pullbacks', 'Cancel Swing options', 'Cancel'];
/** The order status screen's cancel is a write too: the paper-order test below presses it and checks what is sent. */
const ORDER_WRITE_CONTROLS = ['Cancel order', 'Confirm with fingerprint'];
const PUSH = '/api/push';
/** The two push writes: subscribe and unsubscribe, both to the one path. */
const PUSH_WRITES = [`POST ${API}${PUSH}/subscribe`, `DELETE ${API}${PUSH}/subscribe`];
const ORDERS = '/api/phone-orders';
/** Every order write the phone may make: calculate, preview, confirm, cancel, reconcile. */
const EXIT_WRITE = `POST ${API}${ORDERS}/exit-methods`;
const PREVIEW_WRITE = `POST ${API}${ORDERS}/preview`;
const CONFIRM_WRITE = `POST ${API}${ORDERS}/confirm`;
const CANCEL_WRITE = `POST ${API}${ORDERS}/${REC_ID}/cancel`;
const RECONCILE_WRITE = `POST ${API}${ORDERS}/${REC_ID}/reconcile`;
const ORDER_WRITES = [EXIT_WRITE, PREVIEW_WRITE, CONFIRM_WRITE, CANCEL_WRITE, RECONCILE_WRITE];
/** Every write the phone may make; `expectOnlyReading` takes the subset a test allows. */
const ALLOWED_WRITES = [...CEREMONIES, ...SCAN_WRITES, ...PUSH_WRITES];
/** The order list and the status of each order on it, read by the walk over the order screens. */
const ORDER_READS = [ORDERS, `${ORDERS}/${REC_ID}`, `${ORDERS}/REC-1765450000001-CD34`];
const CHART_PATHS = ['/api/candles/AAPL', '/chart/history?symbol=AAPL&interval=1h&days=60'];
/** The order check of each trade card's "Paper order" box (MOBILE-ORDER-BLOCK-REASONS): a GET. */
const CHECK_PATHS = [
  `${ORDERS}/checks/phone/${JOB_ID}/AAPL`, `${ORDERS}/checks/schedule/${RUN_ID}/AAPL`,
  `${ORDERS}/checks/manual/${MANUAL_ID}/AAPL`,
];
/** The walk sees a blocked answer (the spread card): its one control, Check again, only reads. */
const BLOCKED_CHECK = orderCheckWire({
  state: 'blocked', contract: null,
  reasons: [{ code: 'spread_card', message: 'Server spread words.', fix: 'Server spread fix.' }],
});

/** Persisted keys of the desktop stores: /m must leave every one as it is. */
const DESKTOP_KEYS = [
  'bamendjou:theme', 'bamendjou:alerts', 'bamendjou:chart', 'bamendjou:drawings', 'bamendjou:scan-params',
  'bamendjou:search-profiles', 'bamendjou:structure', 'bamendjou-scan-store', 'bamendjou-settings',
  'bamendjou-watchlist-v1', 'bamendjou-watched-contracts-v1', 'bamendjou-portfolio-v1', 'bamendjou-risk-v1',
  'bamendjou-alerts-v2', 'bamendjou-auto-trade',
];

const bar = (time: string | number) => ({ time, open: 1, high: 3, low: 0.5, close: 2, volume: 10 });

const BODIES: Record<string, unknown> = {
  ...Object.fromEntries(Object.entries(PATHS).map(([part, path]) => [path, wire[part as keyof typeof wire]])),
  [CHART_PATHS[0]]: [bar('2026-11-30'), bar('2026-12-01')],
  [CHART_PATHS[1]]: [bar(1796135400), bar(1796139000)],
  [SCAN_PATHS[0]]: scanEntries,
  [SCAN_PATHS[1]]: scanJobs(),
  [SCAN_PATHS[2]]: scanDetail(),
  [SCAN_PATHS[3]]: scanDetail({ ...scheduledRun() }),
  [SCAN_PATHS[4]]: manualRuns(),
  [SCAN_PATHS[5]]: manualDetail(),
  ...Object.fromEntries(CARD_PATHS.map((path) => [path, cardBody('options', optionsCardWire())])),
  ...Object.fromEntries(CHECK_PATHS.map((path) => [path, BLOCKED_CHECK])),
  [`${SCAN}/${JOB_ID}/cancel`]: job({ status: 'cancelled' }),
  [`${PUSH}/public-key`]: { publicKey: 'BAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8gISIjJCUmJygpKissLS4vMDEyMzQ1Njc4OTo7PD0-P0BB' },
  [`${PUSH}/subscribe`]: { ok: true },
  [`${ORDERS}/exit-methods`]: exitMethodsWire(),
  [ORDERS]: ordersWire(),
  [`${ORDERS}/preview`]: previewWire(),
  [`${ORDERS}/confirm`]: confirmWire(),
  [`${ORDERS}/${REC_ID}`]: statusWire({ status: 'working' }),
  [`${ORDERS}/REC-1765450000001-CD34`]: statusWire({ rec_id: 'REC-1765450000001-CD34', status: 'filled' }),
  [`${ORDERS}/${REC_ID}/cancel`]: statusWire({ status: 'canceled', books: 'removed', message: 'Cancelled.' }),
  [`${ORDERS}/${REC_ID}/reconcile`]: statusWire({ status: 'canceled', books: 'removed', message: 'Cancelled.' }),
  [`${AUTH}session`]: { ok: true, credentialCount: 1 },
  [`${AUTH}register/begin`]: fixture.registration.options,
  [`${AUTH}register/finish`]: { ok: true },
  [`${AUTH}login/begin`]: fixture.login.options,
  [`${AUTH}login/finish`]: { ok: true },
  [`${AUTH}logout`]: { ok: true },
};

/** "METHOD url" of every request, and any other way something was sent. */
let requests: string[];
let bodies: Array<{ request: string; body: unknown }>;
let otherChannels: string[];
let storageWrites: string[];
let server: { down: boolean; session: number };
let db: ReturnType<typeof installFakeIndexedDB>;
const originals = {
  XMLHttpRequest: window.XMLHttpRequest, WebSocket: window.WebSocket, fetch: window.fetch,
};

function installServer() {
  server = { down: false, session: 200 };
  window.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const request = typeof input === 'string' || 'href' in input ? null : input;
    const url = request ? request.url : String(input);
    requests.push(`${(init?.method ?? request?.method ?? 'GET').toUpperCase()} ${url}`);
    bodies.push({ request: requests[requests.length - 1], body: init?.body });
    if (server.down) throw new TypeError('Failed to fetch');
    const path = url.replace(API, '');
    const status = path === `${AUTH}session` ? server.session : path in BODIES ? 200 : 404;
    return { status, ok: status === 200, json: async () => JSON.parse(JSON.stringify(BODIES[path] ?? {})) };
  }) as unknown as typeof window.fetch;
}

/** XMLHttpRequest, WebSocket, EventSource and sendBeacon: none may be used. */
function watchOtherChannels() {
  const forbid = (name: string) => function used() {
    otherChannels.push(name);
    throw new Error(`${name} used on the phone`);
  };
  for (const name of ['XMLHttpRequest', 'WebSocket', 'EventSource']) {
    Object.defineProperty(window, name, { configurable: true, writable: true, value: forbid(name) });
  }
  Object.defineProperty(navigator, 'sendBeacon', { configurable: true, value: forbid('sendBeacon') });
}

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(new Date(2026, 11, 2, 10, 0, 0));
  localStorage.clear();
  DESKTOP_KEYS.forEach((key) => localStorage.setItem(key, `desktop:${key}`));
  storageWrites = [];
  requests = [];
  bodies = [];
  otherChannels = [];
  const { setItem, removeItem, clear } = Storage.prototype;
  jest.spyOn(Storage.prototype, 'setItem').mockImplementation(function set(this: Storage, key, value) {
    storageWrites.push(key);
    setItem.call(this, key, value);
  });
  jest.spyOn(Storage.prototype, 'removeItem').mockImplementation(function remove(this: Storage, key) {
    storageWrites.push(key);
    removeItem.call(this, key);
  });
  jest.spyOn(Storage.prototype, 'clear').mockImplementation(function wipe(this: Storage) {
    storageWrites.push('<clear>');
    clear.call(this);
  });
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }),
  });
  process.env.MOBILE_API_BASE_URL = API;
  window.location.hash = '';
  resetLockState();
  resetMobileData();
  db = installFakeIndexedDB();
  installAuthenticator();
  installServer();
  watchOtherChannels();
});

afterEach(() => {
  cleanup();
  resetMobileData();
  db.uninstall();
  setApiBase(null);
  delete process.env.MOBILE_API_BASE_URL;
  window.fetch = originals.fetch;
  window.XMLHttpRequest = originals.XMLHttpRequest;
  window.WebSocket = originals.WebSocket;
  jest.restoreAllMocks();
  jest.useRealTimers();
});

const settle = () => act(async () => {
  for (let i = 0; i < 5; i += 1) await jest.advanceTimersByTimeAsync(10);
});

async function open(hash = '') {
  window.location.hash = hash;
  const view = render(<MobileLayout><MobilePage /></MobileLayout>);
  await settle();
  return view;
}

async function go(hash: string) {
  await act(async () => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  });
  await settle();
}

const CONTROLS = 'button, a[href], article, summary, select, [role="button"], input[type="submit"], '
  + 'input[type="button"], input[type="checkbox"], input[type="radio"]';
const controls = () => [...document.body.querySelectorAll<HTMLElement>(CONTROLS)];
const label = (el: HTMLElement) => (el.tagName === 'ARTICLE' ? `row ${el.getAttribute('aria-label')}`
  : el.getAttribute('aria-label') ?? el.textContent ?? '');
const control = (name: string) => {
  const found = controls().find((el) => label(el) === name);
  if (!found) throw new Error(`no control "${name}" among: ${controls().map(label).join(' | ')}`);
  return found;
};

async function press(name: string) {
  fireEvent.click(control(name));
  await settle();
}

/**
 * Presses every control of a screen, including those that only appear after
 * another one was pressed. Each is reached from a freshly mounted screen.
 */
async function pressEverything(hash: string, except: string[] = []): Promise<string[]> {
  const fresh = async () => {
    await go(hash === '#/home' ? '#/more' : '#/home');
    await go(hash);
  };
  await fresh();
  const queue = controls().map((el) => [label(el)]);
  const seen = new Set(queue.map(([name]) => name));
  for (const path of queue) { // grows while it is walked
    const name = path[path.length - 1];
    if (except.includes(name)) continue;
    await fresh();
    for (const step of path) await press(step);
    for (const next of controls().map(label)) {
      if (!seen.has(next)) {
        seen.add(next);
        queue.push([...path, next]);
      }
    }
  }
  return [...seen];
}

function expectOnlyReading(allowed: string[] = CEREMONIES) {
  const writes = requests.filter((r) => !r.startsWith('GET ') && !allowed.includes(r));
  expect(writes).toEqual([]);
  // Everything goes to the API address, and only to paths the phone is meant to read.
  const known = Object.keys(BODIES).map((path) => `${API}${path}`);
  expect(requests.map((r) => r.split(' ')[1]).filter((url) => !known.includes(url))).toEqual([]);
  expect(otherChannels).toEqual([]);
}

function expectOnlyPhoneStorage() {
  expect(storageWrites.filter((key) => !key.startsWith('bamendjou:mobile-'))).toEqual([]);
  // Also catches a write that did not go through setItem.
  const keys = Object.keys(localStorage).filter((key) => !key.startsWith('bamendjou:mobile-'));
  expect(keys.sort()).toEqual([...DESKTOP_KEYS].sort());
  DESKTOP_KEYS.forEach((key) => expect(localStorage.getItem(key)).toBe(`desktop:${key}`));
  expect(sessionStorage).toHaveLength(0);
  expect(db.log.opened.filter((name) => name !== 'bamendjou:mobile')).toEqual([]);
  expect(db.log.written.filter((key) => !key.startsWith('bamendjou:mobile-'))).toEqual([]);
}

const requested = (method: 'GET' | 'POST') => [...new Set(requests
  .filter((r) => r.startsWith(`${method} `))
  .map((r) => r.slice(method.length + 1).replace(API, '')))].sort();

it('lock screen and enrolment: only the passkey ceremonies are posted', async () => {
  server.session = 401;
  await open('#/home');
  expect(controls().map(label)).toEqual(['Unlock', 'Register this phone']);

  await press('Unlock');
  expect(reloadPage).toHaveBeenCalled();

  await press('Register this phone');
  expect(window.location.hash).toBe('#/enrol');
  fireEvent.change(screen.getByLabelText('6-digit code'), { target: { value: '123456' } });
  fireEvent.change(screen.getByLabelText('Name for this passkey'), { target: { value: 'Phone' } });
  expect(controls().map(label)).toEqual(['Register', 'Back to unlock']);
  await press('Register');
  expect(screen.getByText('Passkey registered.')).toBeInTheDocument();
  await press('Back to unlock');
  expect(window.location.hash).toBe('#/home');
  expect(control('Unlock')).toBeInTheDocument();

  expect(requested('POST')).toEqual([
    `${AUTH}login/begin`, `${AUTH}login/finish`, `${AUTH}register/begin`, `${AUTH}register/finish`,
  ]);
  expect(requested('GET')).toEqual([`${AUTH}session`]);
  expectOnlyReading();
  expectOnlyPhoneStorage();
});

it('every screen and control, with data on it: only GETs, and logout on "Lock now"', async () => {
  await open('#/home');
  const pressed: Record<string, string[]> = {};
  // Start and Cancel are real writes: the scan test below presses them and checks what is sent.
  for (const hash of [
    '#/home', '#/portfolio', '#/watch', '#/scan', `#/scan/${JOB_ID}`, `#/scan/scheduled/${RUN_ID}`,
    '#/scan/manual/options', '#/more', '#/chart/AAPL', '#/order/list', `#/order/status/${REC_ID}`,
  ]) {
    pressed[hash] = await pressEverything(hash, ['Lock now', ...SCAN_WRITE_CONTROLS, ...ORDER_WRITE_CONTROLS, ...SAME_CARD_LINKS]);
  }
  expect(pressed['#/scan']).toContain('My phone orders');
  expect(pressed['#/order/list']).toEqual(expect.arrayContaining(['Open status of AAPL 195C 01/15/27']));
  expect(pressed[`#/order/status/${REC_ID}`]).toEqual(expect.arrayContaining(['Cancel order', 'Done']));

  // The controls that need data were really there.
  expect(pressed['#/portfolio']).toEqual(expect.arrayContaining([
    expect.stringMatching(/^row AAPL /), expect.stringMatching(/^Details for AAPL /), 'Open chart', 'Back',
  ]));
  expect(pressed['#/watch']).toEqual(expect.arrayContaining(['row AAPL']));
  expect(pressed['#/chart/AAPL']).toEqual(expect.arrayContaining(['1D', '1H', 'Home', 'Portfolio', 'Watch', 'More']));
  expect(pressed['#/more']).toContain('Lock now');
  expect(pressed['#/scan']).toEqual(expect.arrayContaining(['Start Swing options', 'Start Stock pullbacks', 'Open results']));
  expect(pressed[`#/scan/${JOB_ID}`]).toEqual(expect.arrayContaining(['Saved scans', 'row AAPL']));
  expect(pressed[`#/scan/scheduled/${RUN_ID}`]).toEqual(expect.arrayContaining(['Saved scans', 'row AAPL']));
  expect(pressed['#/scan/manual/options']).toEqual(expect.arrayContaining(['Saved scans', 'row AAPL']));
  expect(pressed['#/scan']).toContain('Open manual options results');
  // Every candidate links to its read-only trade card, and the card is only a reading screen.
  for (const hash of [`#/scan/${JOB_ID}`, `#/scan/scheduled/${RUN_ID}`, '#/scan/manual/options']) {
    expect(pressed[hash]).toEqual(expect.arrayContaining(['Open trade card for AAPL', 'Open trade card for TSLA', 'Back to the results']));
  }
  // A scheduled run has nothing to cancel: it only reads.
  expect(pressed[`#/scan/scheduled/${RUN_ID}`]).not.toContain('Cancel');

  // The timer, a return to the app and a return of the network.
  await act(async () => { await jest.advanceTimersByTimeAsync(31_000); });
  await act(async () => {
    document.dispatchEvent(new Event('visibilitychange'));
    window.dispatchEvent(new Event('online'));
  });
  await settle();
  expect(requested('POST')).toEqual([]);
  expect(db.log.written).toContain('bamendjou:mobile-snapshot');

  await go('#/more');
  await press('Lock now');
  expect(control('Unlock')).toBeInTheDocument();

  expect(requested('POST')).toEqual([`${AUTH}logout`]);
  expect(requested('GET')).toEqual([`${AUTH}session`, ...Object.values(PATHS), ...CHART_PATHS, ...SCAN_PATHS, ...CARD_PATHS, ...CHECK_PATHS, ...ORDER_READS].sort());
  expectOnlyReading();
  expectOnlyPhoneStorage();
});

it('offline unlock and the offline screens send nothing but GETs', async () => {
  // Online once, so that there is a passkey and a snapshot on the phone.
  localStorage.setItem('bamendjou:mobile-credential-id', fixture.login.credential.id);
  localStorage.setItem('bamendjou:mobile-rp-id', 'example.test');
  await open('#/home');
  cleanup();
  resetMobileData();
  resetLockState();
  server.down = true;
  requests = [];

  await open('#/home');
  expect(controls().map(label)).toEqual(['Unlock offline', 'Try again']);
  await press('Try again');
  await press('Unlock offline');
  expect(screen.getByText('Offline — unlocked on this phone only')).toBeInTheDocument();
  const pressed: string[] = [];
  for (const hash of ['#/home', '#/portfolio', '#/watch', '#/scan', '#/more', '#/chart/AAPL']) {
    pressed.push(...await pressEverything(hash, ['Lock now', ...SCAN_WRITE_CONTROLS]));
  }
  expect(pressed).toEqual(expect.arrayContaining(['Open chart', 'Back', '1H']));
  // Nothing of a scan is kept: offline, the Scan tab has no saved scan to show or start.
  await go('#/scan');
  expect(screen.getByText('Scans need a connection')).toBeInTheDocument();
  expect(controls().map(label)).not.toContain('Start Swing options');
  expect(controls().map(label)).not.toContain('Open manual options results');

  await go('#/more');
  await press('Lock now'); // the logout cannot get through; it is still the only POST
  expect(requested('POST')).toEqual([`${AUTH}logout`]);
  expectOnlyReading();
  expectOnlyPhoneStorage();
});

it('the scan screens write exactly Start (the entry id) and Cancel (that job), and nothing else', async () => {
  // A live job for the first saved scan, so that it offers Cancel; the second offers Start.
  const live = job({ status: 'running', finished_at: null });
  BODIES[SCAN] = { jobs: [live], lastByEntry: { [ENTRY_ID]: live }, runsByEntry: { [ENTRY_ID]: [live] } };
  await open('#/scan');
  requests = [];

  await press('Start Stock pullbacks');
  await press('Cancel Swing options');
  const posts = requests.filter((r) => r.startsWith('POST '));
  expect(posts).toEqual([`POST ${API}${SCAN}`, `POST ${API}${SCAN}/${JOB_ID}/cancel`]);
  expect(posts.every((r) => SCAN_WRITES.includes(r))).toBe(true);
  const sent = bodies.filter((b) => b.request.startsWith('POST '));
  expect(sent.map((b) => b.body && JSON.parse(String(b.body)))).toEqual([{ entry_id: 'entry-2' }, undefined]);
  expect(requested('POST')).toEqual([SCAN, `${SCAN}/${JOB_ID}/cancel`]);
  expectOnlyReading(ALLOWED_WRITES);
  expectOnlyPhoneStorage();
});

it('notifications: one permission prompt, one subscribe POST, one unsubscribe DELETE, to /api/push/subscribe only', async () => {
  const subscription = {
    endpoint: 'https://fcm.googleapis.com/fcm/send/abc',
    toJSON: () => ({ endpoint: 'https://fcm.googleapis.com/fcm/send/abc', keys: { p256dh: 'P', auth: 'A' } }),
    unsubscribe: jest.fn(async () => true),
  };
  let current: typeof subscription | null = null;
  const requestPermission = jest.fn(async () => 'granted');
  Object.defineProperty(navigator, 'serviceWorker', {
    configurable: true,
    value: {
      ready: Promise.resolve({
        pushManager: { getSubscription: async () => current, subscribe: async () => { current = subscription; return subscription; } },
      }),
    },
  });
  Object.defineProperty(window, 'PushManager', { configurable: true, value: function PushManager() {} });
  Object.defineProperty(window, 'Notification', {
    configurable: true, value: Object.defineProperty({ requestPermission }, 'permission', { get: () => 'default' }),
  });
  try {
    await open('#/more');
    expect(controls().map(label)).toContain('Turn on notifications');
    requests = [];
    bodies = [];

    await press('Turn on notifications');
    expect(requestPermission).toHaveBeenCalledTimes(1);
    await press('Turn off notifications');
    expect(requests).toEqual([
      `GET ${API}${PUSH}/public-key`, `POST ${API}${PUSH}/subscribe`, `DELETE ${API}${PUSH}/subscribe`,
    ]);
    expect(requests.filter((r) => !r.startsWith('GET ')).every((r) => PUSH_WRITES.includes(r))).toBe(true);
    const sent = bodies.filter((b) => !b.request.startsWith('GET ')).map((b) => JSON.parse(String(b.body)));
    expect(sent).toEqual([
      { endpoint: subscription.endpoint, keys: { p256dh: 'P', auth: 'A' } },
      { endpoint: subscription.endpoint },
    ]);
    expectOnlyReading(ALLOWED_WRITES);
    expectOnlyPhoneStorage();
  } finally {
    delete (navigator as unknown as Record<string, unknown>).serviceWorker;
    delete (window as unknown as Record<string, unknown>).PushManager;
    delete (window as unknown as Record<string, unknown>).Notification;
  }
});

it('a paper order: preparing it posts the exit-method calculation and nothing else; offline, nothing', async () => {
  const card = BODIES[CARD_PATHS[0]];
  BODIES[CARD_PATHS[0]] = cardBody('options', orderCardWire(), { origin: 'phone', id: JOB_ID });
  BODIES[CHECK_PATHS[0]] = orderCheckWire();
  const order = `#/order/phone/${JOB_ID}/AAPL`;
  let online = true;
  Object.defineProperty(navigator, 'onLine', { configurable: true, get: () => online });
  try {
    await open(`#/scan/${JOB_ID}/AAPL`);
    requests = [];
    bodies = [];
    await press('Prepare paper order');
    expect(window.location.hash).toBe(order);
    await go(`${order}/contract`);
    await go(`${order}/exit`);
    fireEvent.click(controls().find((el) => label(el).startsWith('Ladder'))!);
    await settle();
    expect(requests.filter((r) => !r.startsWith('GET '))).toEqual([]);
    await press('Show ladder targets');
    await press('Use this method');
    await go(order);
    await press('Place paper order');
    expect(window.location.hash).toBe(`${order}/review`);
    await go(order);
    await press('Track only (no order)');

    // The two review screens opened (Place, Track) each ask for a preview: a read of the gates, nothing saved.
    expect(requests.filter((r) => !r.startsWith('GET '))).toEqual([EXIT_WRITE, PREVIEW_WRITE, PREVIEW_WRITE]);
    expect(bodies.filter((b) => b.request === EXIT_WRITE).map((b) => JSON.parse(String(b.body)))).toEqual([
      { ref: { origin: 'phone', id: JOB_ID, symbol: 'AAPL' }, contract: 'auto', method: 'ladder' },
    ]);

    // Offline: the controls are disabled, so pressing them sends nothing, then or later.
    await go(`${order}/exit`);
    await act(async () => { online = false; window.dispatchEvent(new Event('offline')); });
    await go(order);
    for (const name of ['Place paper order', 'Track only (no order)']) await press(name);
    await act(async () => { online = true; window.dispatchEvent(new Event('online')); });
    await settle();
    expect(requests.filter((r) => !r.startsWith('GET '))).toEqual([EXIT_WRITE, PREVIEW_WRITE, PREVIEW_WRITE]);
    expectOnlyReading(ORDER_WRITES);
    expectOnlyPhoneStorage();
  } finally {
    BODIES[CARD_PATHS[0]] = card;
    BODIES[CHECK_PATHS[0]] = BLOCKED_CHECK;
    delete (navigator as unknown as Record<string, unknown>).onLine;
  }
});

it('a paper order: the review, the one confirm, the status, cancel and the list send exactly those calls; offline, none', async () => {
  const card = BODIES[CARD_PATHS[0]];
  BODIES[CARD_PATHS[0]] = cardBody('options', orderCardWire(), { origin: 'phone', id: JOB_ID });
  BODIES[CHECK_PATHS[0]] = orderCheckWire();
  const order = `#/order/phone/${JOB_ID}/AAPL`;
  let online = true;
  Object.defineProperty(navigator, 'onLine', { configurable: true, get: () => online });
  resetOrderChoices();
  try {
    await open(order);
    await go(`${order}/exit`);
    fireEvent.click(controls().find((el) => label(el).startsWith('Ladder'))!);
    await settle();
    await press('Show ladder targets');
    await press('Use this method');
    requests = [];
    bodies = [];
    await go(`${order}/review`);
    expect(requests).toEqual([PREVIEW_WRITE]);
    await press('Confirm with fingerprint');
    // One confirm, with the assertion; then the status of the order, read.
    expect(requests).toEqual([PREVIEW_WRITE, CONFIRM_WRITE, `GET ${API}${ORDERS}/${REC_ID}`]);
    expect(window.location.hash).toBe(`#/order/status/${REC_ID}`);
    const confirm = JSON.parse(String(bodies.find((b) => b.request === CONFIRM_WRITE)!.body));
    expect(Object.keys(confirm).sort()).toEqual(['assertion', 'draft_id']);
    expect(confirm.draft_id).toBe('draft-1');

    // Cancel, from the status screen, once; the cancel carries the books, so no reconcile follows.
    await press('Cancel order');
    expect(requests.filter((r) => !r.startsWith('GET '))).toEqual([PREVIEW_WRITE, CONFIRM_WRITE, CANCEL_WRITE]);

    // The list reads, and offline the status screen's controls send nothing.
    await go('#/order/list');
    expect(requests).toContain(`GET ${API}${ORDERS}`);
    await go(`#/order/status/${REC_ID}`);
    await act(async () => { online = false; window.dispatchEvent(new Event('offline')); });
    const before = requests.length;
    for (const el of controls().filter((c) => label(c) === 'Cancel order')) fireEvent.click(el);
    await settle();
    expect(requests.slice(before).filter((r) => !r.startsWith('GET '))).toEqual([]);
    await act(async () => { online = true; window.dispatchEvent(new Event('online')); });
    expectOnlyReading(ORDER_WRITES);
    expectOnlyPhoneStorage();
  } finally {
    BODIES[CARD_PATHS[0]] = card;
    BODIES[CHECK_PATHS[0]] = BLOCKED_CHECK;
    delete (navigator as unknown as Record<string, unknown>).onLine;
  }
});

/** The order check of a card the server refuses: its words, from the #937 parity fixture. */
const refusedCheck = (scanKind: 'checked' | 'unchecked', symbol: 'MSFT' | 'UPS') => {
  const refusal = parity.order[scanKind][symbol];
  if (typeof refusal === 'string') throw new Error(`fixture: ${scanKind} ${symbol} is not refused`);
  return orderCheckWire({ state: 'blocked', contract: null, reasons: [{ ...refusal, fix: 'Server fix words.' }] });
};

it('a blocked and an unverified trade card: only GETs, and no paper-order control', async () => {
  const scanId = parity.scan.scan_id;
  const cards = [
    {
      symbol: 'MSFT', reason: "This contract's expiry did not match",
      card: cardBody('options', parity.phone.checked.MSFT, { id: scanId, scan_id: scanId }),
      check: refusedCheck('checked', 'MSFT'),
    },
    {
      symbol: 'UPS', reason: 'This scan was saved before contracts were checked',
      card: cardBody('options', parity.phone.unchecked.UPS, { id: scanId, scan_id: scanId, identity_unverified: true }),
      check: refusedCheck('unchecked', 'UPS'),
    },
  ].map((c) => ({
    ...c,
    cardPath: `${SCAN}/manual/options/${scanId}/card/${c.symbol}`,
    checkPath: `${ORDERS}/checks/manual/${scanId}/${c.symbol}`,
  }));
  cards.forEach((c) => { BODIES[c.cardPath] = c.card; BODIES[c.checkPath] = c.check; });
  try {
    await open('#/home');
    for (const { symbol, reason, cardPath, checkPath } of cards) {
      const hash = `#/scan/manual/options/${scanId}/${symbol}`;
      const fresh = async () => { await go('#/home'); await go(hash); };
      requests = [];
      await fresh();
      expect(screen.getByRole('region', { name: 'Paper order' }).textContent).toContain(reason);
      const names = controls().map(label);
      expect(names).toEqual(expect.arrayContaining(['Check again', 'Back to the results']));
      let stayed = 0;
      for (const name of names) {
        await fresh();
        requests = [];
        await press(name);
        // Nothing but reads, wherever the control leads.
        expect(requests.filter((r) => !r.startsWith('GET '))).toEqual([]);
        if (window.location.hash !== hash) continue;
        stayed += 1;
        expect(requests.filter((r) => ![`GET ${API}${cardPath}`, `GET ${API}${checkPath}`].includes(r))).toEqual([]);
        expect(controls().map(label)).not.toContain('Prepare paper order');
        expect(controls().map(label)).not.toContain('Choose another contract');
      }
      expect(stayed).toBeGreaterThan(0);
      // The card itself asked for the card and its check, and nothing of an order.
      requests = [];
      await fresh();
      expect(requests).toEqual(expect.arrayContaining([`GET ${API}${cardPath}`, `GET ${API}${checkPath}`]));
      expect(requests.filter((r) => r.includes(ORDERS))).toEqual([`GET ${API}${checkPath}`]);
      expect(controls().map(label)).not.toContain('Prepare paper order');
      expect(controls().map(label)).not.toContain('Choose another contract');
    }
    expectOnlyReading([]);
    expectOnlyPhoneStorage();
  } finally {
    cards.forEach((c) => { delete BODIES[c.cardPath]; delete BODIES[c.checkPath]; });
  }
});
