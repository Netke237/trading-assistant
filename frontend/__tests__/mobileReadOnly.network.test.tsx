/**
 * The phone app only reads (MOBILE-P1b B7, #765). The real /m layout and page
 * are mounted, every screen is visited with data on it, every control found is
 * pressed, and what left the app is checked:
 *
 * - requests: GET, plus the /api/mobile-auth ceremonies, and nothing else;
 * - browser storage: only the phone's own `bamendjou:mobile*` entries.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import MobileLayout from '../app/(mobile)/m/layout';
import MobilePage from '../app/(mobile)/m/page';
import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '@/lib/mobile/lockState';
import { resetMobileData } from '@/lib/mobile/mobileData';
import { reloadPage } from '@/lib/mobile/reloadPage';
import { fixture, installAuthenticator } from '../__mocks__/mobileAuthFakes';
import { API, PATHS, wire } from '../__mocks__/mobileDataFakes';
import { installFakeIndexedDB } from '../__mocks__/fakeIndexedDB';

jest.mock('@/lib/mobile/reloadPage', () => ({ reloadPage: jest.fn() }));
// The walk over every control is long, more so on a loaded machine.
jest.setTimeout(120_000);

const AUTH = '/api/mobile-auth/';
const CEREMONIES = ['register/begin', 'register/finish', 'login/begin', 'login/finish', 'logout']
  .map((step) => `POST ${API}${AUTH}${step}`);
const CHART_PATHS = ['/api/candles/AAPL', '/chart/history?symbol=AAPL&interval=1h&days=60'];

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
  [`${AUTH}session`]: { ok: true, credentialCount: 1 },
  [`${AUTH}register/begin`]: fixture.registration.options,
  [`${AUTH}register/finish`]: { ok: true },
  [`${AUTH}login/begin`]: fixture.login.options,
  [`${AUTH}login/finish`]: { ok: true },
  [`${AUTH}logout`]: { ok: true },
};

/** "METHOD url" of every request, and any other way something was sent. */
let requests: string[];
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

function expectOnlyReading() {
  const writes = requests.filter((r) => !r.startsWith('GET ') && !CEREMONIES.includes(r));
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
  for (const hash of ['#/home', '#/portfolio', '#/watch', '#/more', '#/chart/AAPL']) {
    pressed[hash] = await pressEverything(hash, ['Lock now']);
  }

  // The controls that need data were really there.
  expect(pressed['#/portfolio']).toEqual(expect.arrayContaining([
    expect.stringMatching(/^row AAPL /), expect.stringMatching(/^Details for AAPL /), 'Open chart', 'Back',
  ]));
  expect(pressed['#/watch']).toEqual(expect.arrayContaining(['row AAPL']));
  expect(pressed['#/chart/AAPL']).toEqual(expect.arrayContaining(['1D', '1H', 'Home', 'Portfolio', 'Watch', 'More']));
  expect(pressed['#/more']).toContain('Lock now');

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
  expect(requested('GET')).toEqual([`${AUTH}session`, ...Object.values(PATHS), ...CHART_PATHS].sort());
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
  for (const hash of ['#/home', '#/portfolio', '#/watch', '#/more', '#/chart/AAPL']) {
    pressed.push(...await pressEverything(hash, ['Lock now']));
  }
  expect(pressed).toEqual(expect.arrayContaining(['Open chart', 'Back', '1H']));

  await go('#/more');
  await press('Lock now'); // the logout cannot get through; it is still the only POST
  expect(requested('POST')).toEqual([`${AUTH}logout`]);
  expectOnlyReading();
  expectOnlyPhoneStorage();
});
