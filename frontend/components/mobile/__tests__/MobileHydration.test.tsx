import { act, cleanup, render } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '@/lib/mobile/lockState';
import { readPart, resetMobileData } from '@/lib/mobile/mobileData';
import { PART_NAMES } from '@/lib/mobile/mobileParts';
import { installFakeIndexedDB } from '../../../__mocks__/fakeIndexedDB';
import { API, PATHS, installDataServer, wire } from '../../../__mocks__/mobileDataFakes';
import { MobileHydration } from '../MobileHydration';

const T0 = new Date(2026, 11, 2, 10, 0, 0).getTime();
const ROUND = Object.values(PATHS).sort();

let db: ReturnType<typeof installFakeIndexedDB>;
let server: ReturnType<typeof installDataServer>;
let visibility = 'visible';

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(T0);
  setApiBase(API);
  resetLockState();
  resetMobileData();
  db = installFakeIndexedDB();
  server = installDataServer();
  visibility = 'visible';
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => visibility });
});
afterEach(() => {
  cleanup();
  db.uninstall();
  setApiBase(null);
  jest.useRealTimers();
});

const advance = (ms: number) => act(async () => { await jest.advanceTimersByTimeAsync(ms); });
const show = (next: 'visible' | 'hidden') => act(async () => {
  visibility = next;
  document.dispatchEvent(new Event('visibilitychange'));
  await jest.advanceTimersByTimeAsync(0);
});
const online = () => act(async () => {
  window.dispatchEvent(new Event('online'));
  await jest.advanceTimersByTimeAsync(0);
});
/** The paths asked for since the last call. */
let seen = 0;
const round = () => {
  const paths = server.paths().slice(seen).sort();
  seen = server.requests.length;
  return paths;
};
beforeEach(() => { seen = 0; });

async function answerAll() {
  for (const name of PART_NAMES) {
    for (const request of server.requests.filter((r) => !r.answered && r.path === PATHS[name])) {
      request.answer(wire[name]);
    }
  }
  await advance(0);
}

it('asks for every part once at start, then every 30 s, with GET only', async () => {
  render(<MobileHydration />);
  expect(round()).toEqual(ROUND);
  await advance(29_999);
  expect(round()).toEqual([]);
  await advance(1);
  expect(round()).toEqual(ROUND);
  await advance(30_000);
  expect(round()).toEqual(ROUND);
  expect(server.requests.every((r) => (r.init?.method ?? 'GET') === 'GET')).toBe(true);
});

it('does not poll while hidden, and asks at once on becoming visible', async () => {
  render(<MobileHydration />);
  await answerAll();
  round();
  await show('hidden');
  await advance(3 * 3_600_000);
  await online();
  expect(round()).toEqual([]);
  // Until the new answers arrive, what is shown is old.
  await show('visible');
  expect(round()).toEqual(ROUND);
  expect(readPart('positions', Date.now())).toMatchObject({ source: 'snapshot', asOf: T0 });
  await answerAll();
  expect(readPart('positions', Date.now()).source).toBe('live');
});

it('does not start polling when mounted hidden', async () => {
  visibility = 'hidden';
  render(<MobileHydration />);
  await advance(60_000);
  expect(round()).toEqual([]);
  await show('visible');
  expect(round()).toEqual(ROUND);
});

it('asks at once when the network comes back', async () => {
  render(<MobileHydration />);
  round();
  await advance(1_000);
  await online();
  expect(round()).toEqual(ROUND);
});

it('removes its timer and listeners when unmounted, and never polls twice after a re-mount', async () => {
  const first = render(<MobileHydration />);
  first.unmount();
  round();
  await advance(60_000);
  await show('visible');
  await online();
  expect(round()).toEqual([]);
  expect(jest.getTimerCount()).toBe(0);

  render(<MobileHydration />);
  expect(round()).toEqual(ROUND);
  await advance(30_000);
  expect(round()).toEqual(ROUND);
});

it('reads the snapshot on start', async () => {
  render(<MobileHydration />);
  await answerAll();
  cleanup();
  resetMobileData();
  render(<MobileHydration />);
  await advance(0);
  expect(readPart('positions', Date.now())).toMatchObject({ source: 'snapshot', asOf: T0 });
  expect(readPart('risk', Date.now()).source).toBe('none');
});
