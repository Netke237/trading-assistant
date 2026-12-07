import { act, cleanup, render, screen } from '@testing-library/react';
import { AsOfBanner } from '@/components/mobile/AsOfBanner';
import { SyncedAt } from '@/components/mobile/SyncedAt';
import { setApiBase } from '@/lib/apiBase';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { getLockState, lockNow, resetLockState, startSessionCheck, unlock } from '@/lib/mobile/lockState';
import { fetchPart, loadSnapshot, readPart, resetMobileData } from '@/lib/mobile/mobileData';
import { PART_NAMES, SNAPSHOT_PARTS, type PartName } from '@/lib/mobile/mobileParts';
import { SNAPSHOT_KEY, SNAPSHOT_STORE } from '@/lib/mobile/snapshot';
import { useMobileData } from '@/lib/mobile/useMobileData';
import { installFakeIndexedDB } from '../../../__mocks__/fakeIndexedDB';
import { installAuthenticator, installAuthServer } from '../../../__mocks__/mobileAuthFakes';
import { API, PATHS, installDataServer, wire, wirePosition } from '../../../__mocks__/mobileDataFakes';

jest.mock('@/lib/mobile/reloadPage', () => ({ reloadPage: jest.fn() }));

const T0 = new Date(2026, 11, 2, 10, 0, 0).getTime();
const HOUR = 3_600_000;

let db: ReturnType<typeof installFakeIndexedDB>;
let server: ReturnType<typeof installDataServer>;

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(T0);
  localStorage.clear();
  setApiBase(API);
  resetLockState();
  resetMobileData();
  db = installFakeIndexedDB();
  server = installDataServer();
});
afterEach(() => {
  cleanup();
  db.uninstall();
  setApiBase(null);
  jest.useRealTimers();
});

/** Lets promises (and the fake database) finish without moving the clock. */
const flush = () => act(async () => {
  for (let i = 0; i < 50; i += 1) await Promise.resolve();
});
const advance = (ms: number) => act(async () => { await jest.advanceTimersByTimeAsync(ms); });
/** A long wait: timers run at both ends, the clock jumps over the middle. */
async function wait(ms: number) {
  await advance(30_000);
  jest.setSystemTime(Date.now() + ms - 45_000);
  await advance(15_000);
}

/** Starts a fetch and returns the request it made. */
function start(name: PartName) {
  void fetchPart(name);
  const request = server.requests[server.requests.length - 1];
  expect(request.path).toBe(PATHS[name]);
  return request;
}

async function succeed(name: PartName, body: unknown = wire[name]) {
  const request = start(name);
  request.answer(body);
  await flush();
}

const state = (name: PartName) => readPart(name, Date.now());
const stored = (name: string) => (db.peek(SNAPSHOT_KEY) as { parts: Record<string, { asOf: number }> } | undefined)?.parts[name];

function Probe({ part }: { part: PartName }) {
  const { data, asOf, source } = useMobileData(part);
  return (
    <section>
      <span data-testid="source">{source}</span>
      <span data-testid="data">{JSON.stringify(data)}</span>
      <SyncedAt asOf={asOf} />
      <AsOfBanner part={part} source={source} asOf={asOf} />
    </section>
  );
}
const source = () => screen.getByTestId('source').textContent;
const banner = () => screen.queryByRole('note')?.textContent ?? null;

describe('a request', () => {
  it('is one GET with no cache, the session cookie and an abort signal', async () => {
    const request = start('positions');
    expect(server.fetch).toHaveBeenCalledTimes(1);
    expect(request.url).toBe(`${API}/api/portfolio`);
    expect(request.init?.method ?? 'GET').toBe('GET');
    expect(request.init).toMatchObject({ cache: 'no-store', credentials: 'include' });
    expect(request.init?.signal).toBeDefined();
  });

  it('is stamped with its start, not with the time the answer came', async () => {
    const request = start('positions');
    await advance(15_000);
    request.answer(wire.positions);
    await flush();
    expect(state('positions')).toMatchObject({ source: 'live', asOf: T0 });
    expect(stored('positions')?.asOf).toBe(T0);
  });

  it('has nothing before the first answer', () => {
    expect(state('positions')).toEqual({ data: null, asOf: null, source: 'none' });
  });

  it('is aborted after 20 s; the part is not live and nothing is applied', async () => {
    server = installDataServer({ honorAbort: true });
    const request = start('positions');
    await advance(19_999);
    expect(request.init!.signal!.aborted).toBe(false);
    await advance(1);
    expect(request.init!.signal!.aborted).toBe(true);
    await flush();
    expect(state('positions')).toEqual({ data: null, asOf: null, source: 'none' });
    expect(db.peek(SNAPSHOT_KEY)).toBeUndefined();
  });

  it('that hangs makes a live part not live at 20 s even if fetch ignores the abort', async () => {
    await succeed('positions');
    await advance(1_000);
    start('positions');
    await advance(19_999);
    expect(state('positions').source).toBe('live');
    await advance(1);
    expect(state('positions')).toMatchObject({ source: 'snapshot', asOf: T0 });
  });

  it('answered 3 h later despite the abort shows its start time, as a snapshot', async () => {
    render(<Probe part="positions" />);
    const request = start('positions');
    await wait(3 * HOUR);
    request.answer(wire.positions);
    await flush();
    expect(source()).toBe('snapshot');
    expect(screen.getByText(/^Synced/)).toHaveTextContent('Synced 10:00');
    expect(banner()).toBe('Positions as of 10:00');
  });

  it('answered just past the timeout is not live although it is younger than 90 s', async () => {
    const request = start('positions');
    await advance(25_000);
    request.answer(wire.positions);
    await flush();
    expect(state('positions')).toMatchObject({ source: 'snapshot', asOf: T0 });
  });

  it('answered 3 h later does not overwrite a newer one', async () => {
    render(<Probe part="positions" />);
    const hung = start('positions');
    await advance(30_000);
    await succeed('positions', [wirePosition({ symbol: 'NEWER' })]);
    await wait(3 * HOUR);
    hung.answer(wire.positions);
    await flush();
    expect(state('positions').asOf).toBe(T0 + 30_000);
    expect(screen.getByTestId('data').textContent).toContain('NEWER');
    expect(source()).toBe('snapshot');
    expect(banner()).toBe('Positions as of 10:00');
  });

  it('that is older and answers after a newer one is discarded', async () => {
    const older = start('positions');
    await advance(5_000);
    const newer = start('positions');
    newer.answer([wirePosition({ symbol: 'NEWER' })]);
    await flush();
    older.answer(wire.positions);
    await flush();
    expect(state('positions')).toMatchObject({ source: 'live', asOf: T0 + 5_000 });
    expect((state('positions').data as Array<{ symbol: string }>)[0].symbol).toBe('NEWER');
    expect(stored('positions')?.asOf).toBe(T0 + 5_000);
  });

  it('that is older and fails after a newer success leaves the part live', async () => {
    const older = start('positions');
    await advance(5_000);
    await succeed('positions');
    older.fail();
    await flush();
    expect(state('positions').source).toBe('live');
  });

  it('that is newer and fails marks the part not live, even if an older one then succeeds', async () => {
    const older = start('positions');
    await advance(5_000);
    start('positions').fail();
    await flush();
    older.answer(wire.positions);
    await flush();
    expect(state('positions')).toMatchObject({ source: 'snapshot', asOf: T0 });
  });
});

describe('a failure', () => {
  const failures: Array<[string, (r: ReturnType<typeof start>) => void]> = [
    ['a dead network', (r) => r.fail()],
    ['a 500', (r) => r.answer({ detail: 'boom' }, 500)],
    ['a 403', (r) => r.answer({ detail: 'refused' }, 403)],
    ['a 500 whose body looks like data', (r) => r.answer(wire.positions, 500)],
    ['an HTML page', (r) => r.answerHtml()],
    ['a wrong shape', (r) => r.answer({ positions: [] })],
    ['null', (r) => r.answer(null)],
  ];

  it.each(failures)('(%s) leaves the data and its time, and the part is not live', async (_name, answer) => {
    await succeed('positions');
    const before = state('positions');
    const record = db.peek(SNAPSHOT_KEY);
    await advance(1_000);
    answer(start('positions'));
    await flush();
    expect(state('positions')).toEqual({ ...before, source: 'snapshot' });
    expect(db.peek(SNAPSHOT_KEY)).toEqual(record);
  });

  it.each(failures)('(%s) with nothing before it stores nothing', async (_name, answer) => {
    answer(start('positions'));
    await flush();
    expect(state('positions')).toEqual({ data: null, asOf: null, source: 'none' });
    expect(db.peek(SNAPSHOT_KEY)).toBeUndefined();
  });

  it('is forgotten after a newer success', async () => {
    start('positions').fail();
    await flush();
    await advance(1_000);
    await succeed('positions');
    expect(state('positions').source).toBe('live');
  });

  it('of other parts leaves their own times, never the successful part’s', async () => {
    await succeed('positions');
    await succeed('alerts');
    await advance(30_000);
    await succeed('regime');
    start('positions').fail();
    start('alerts').fail();
    await flush();
    expect(state('regime')).toMatchObject({ source: 'live', asOf: T0 + 30_000 });
    expect(state('positions')).toMatchObject({ source: 'snapshot', asOf: T0 });
    expect(state('alerts')).toMatchObject({ source: 'snapshot', asOf: T0 });
    expect(stored('positions')?.asOf).toBe(T0);
    expect(stored('alerts')?.asOf).toBe(T0);
    expect(stored('regime')?.asOf).toBe(T0 + 30_000);
  });

  it('with a 401 locks the app and keeps the offline data', async () => {
    await succeed('positions');
    installAuthServer();
    await act(() => startSessionCheck());
    expect(getLockState().status).toBe('unlocked');
    server = installDataServer();
    await advance(1_000);
    start('positions').answer({ detail: 'no session' }, 401);
    await flush();
    expect(getLockState().status).toBe('locked');
    expect(stored('positions')?.asOf).toBe(T0);
    expect(state('positions').source).toBe('snapshot');
  });
});

describe('live', () => {
  it('ends by itself 90 s after the request started', async () => {
    render(<Probe part="positions" />);
    await succeed('positions');
    expect(source()).toBe('live');
    expect(screen.getByText('Synced 10:00')).toBeInTheDocument();
    expect(banner()).toBeNull();
    await advance(75_000);
    expect(source()).toBe('live');
    await advance(15_000);
    expect(source()).toBe('snapshot');
    expect(banner()).toBe('Positions as of 10:00');
    expect(server.fetch).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['visibilitychange', () => document.dispatchEvent(new Event('visibilitychange'))],
    ['online', () => window.dispatchEvent(new Event('online'))],
  ])('is judged again at once on %s', async (_name, fire) => {
    render(<Probe part="positions" />);
    await succeed('positions');
    jest.setSystemTime(T0 + HOUR); // the clock moved, no timer ran
    expect(source()).toBe('live');
    act(() => { fire(); });
    expect(source()).toBe('snapshot');
  });

  it('is not claimed when the clock has gone back behind the request', async () => {
    await succeed('positions');
    jest.setSystemTime(T0 - HOUR);
    expect(state('positions').source).toBe('snapshot');
  });

  it('does not come back when the clock catches up after being set back', async () => {
    await succeed('positions');
    jest.setSystemTime(T0 - HOUR);
    await succeed('positions', [wirePosition({ symbol: 'LATER' })]); // cannot be applied
    jest.setSystemTime(T0 + 1_000);
    expect(state('positions')).toMatchObject({ source: 'snapshot', asOf: T0 });
  });

  it('is kept when two requests of one part start in the same millisecond', async () => {
    const first = start('positions');
    const second = start('positions');
    first.answer(wire.positions);
    second.answer(wire.positions);
    await flush();
    expect(state('positions').source).toBe('live');
  });

  it('marks a failure on screen at once', async () => {
    render(<Probe part="positions" />);
    await succeed('positions');
    const request = start('positions');
    request.fail();
    await flush();
    expect(source()).toBe('snapshot');
  });

  it('dates a time from another day', async () => {
    render(<Probe part="positions" />);
    await succeed('positions');
    await wait(24 * HOUR);
    expect(banner()).toBe('Positions as of 2026-12-02 10:00');
    expect(screen.getByText('Synced 2026-12-02 10:00')).toBeInTheDocument();
    expect(formatLocalTime(T0, T0)).toBe('10:00');
  });
});

describe('the snapshot', () => {
  const positions = () => [wirePosition({ quoteUnavailable: true, currentPrice: 0, pnlDollar: 0, pnlPct: 0 }),
    wirePosition({ recId: 'rec-2', currentPrice: 7.25, pnlDollar: 675, pnlPct: 45 })];

  /** A page session that wrote the snapshot, then a new one. */
  async function reopen() {
    await succeed('positions', positions());
    await advance(HOUR);
    resetMobileData();
    await loadSnapshot();
    await flush();
  }

  it('shows the stored numbers, flag and time, never as live', async () => {
    const first = start('positions');
    first.answer(positions());
    await flush();
    resetMobileData();
    const load = loadSnapshot();
    await flush();
    await load;
    const { data, asOf, source: from } = state('positions');
    expect(from).toBe('snapshot'); // 0 s old, still not from this page session
    expect(asOf).toBe(T0);
    expect(data).toMatchObject([
      { quoteUnavailable: true, currentPrice: 0 },
      { currentPrice: 7.25, pnlDollar: 675, pnlPct: 45, contracts: 3 },
    ]);
  });

  it('prints the banner for each part with its own time', async () => {
    await reopen();
    render(<Probe part="positions" />);
    expect(source()).toBe('snapshot');
    expect(banner()).toBe('Positions as of 10:00');
  });

  it('does not replace a newer answer that arrived first', async () => {
    await succeed('positions', positions());
    resetMobileData();
    await advance(1_000);
    const request = start('positions');
    request.answer(wire.positions);
    const load = loadSnapshot();
    await flush();
    await load;
    expect(state('positions')).toMatchObject({ source: 'live', asOf: T0 + 1_000 });
  });

  it('is none when the record is malformed', async () => {
    db.seed(SNAPSHOT_STORE, SNAPSHOT_KEY, {
      version: 1, parts: { positions: { data: wire.positions, asOf: T0 - 1 }, regime: { data: {}, asOf: T0 - 1 } },
    });
    const load = loadSnapshot();
    await flush();
    await load;
    for (const name of SNAPSHOT_PARTS) expect(state(name).source).toBe('none');
  });

  it('holds the six offline parts and nothing else', async () => {
    for (const name of PART_NAMES) await succeed(name);
    const record = db.peek(SNAPSHOT_KEY) as { parts: object };
    expect(Object.keys(record.parts).sort()).toEqual([...SNAPSHOT_PARTS].sort());
    expect(JSON.stringify(record)).not.toMatch(/example\.test|123456789|portfolioValue|Tiingo/);
    for (const name of PART_NAMES) expect(state(name).source).toBe('live');

    resetMobileData();
    const load = loadSnapshot();
    await flush();
    await load;
    for (const name of ['health', 'configHealth', 'dataSources', 'risk', 'alertDelivery', 'passkeys'] as const) {
      expect(state(name)).toEqual({ data: null, asOf: null, source: 'none' });
    }
  });

  it('never keeps the delivery addresses, even in memory', async () => {
    await succeed('alertDelivery');
    expect(state('alertDelivery').data).toEqual({ gmail: true, telegram: false });
  });

  it('never touches localStorage', async () => {
    localStorage.setItem('bamendjou-portfolio-v1', 'desktop');
    for (const name of PART_NAMES) await succeed(name);
    expect(Object.keys(localStorage)).toEqual(['bamendjou-portfolio-v1']);
  });

  it('keeps working in memory without IndexedDB', async () => {
    db.uninstall();
    const load = loadSnapshot();
    await succeed('positions');
    await load;
    expect(state('positions').source).toBe('live');
  });
});

describe('clearing', () => {
  const nothing = () => {
    for (const name of PART_NAMES) expect(state(name)).toEqual({ data: null, asOf: null, source: 'none' });
    expect(db.peek(SNAPSHOT_KEY)).toBeUndefined();
  };

  it('on "Lock now" drops the record, the memory and the answers still on the way', async () => {
    render(<Probe part="positions" />);
    await succeed('positions');
    await succeed('risk');
    await advance(1_000);
    const inFlight = start('positions');
    const inFlightRisk = start('risk');
    const dataRequests = server;
    installAuthServer(); // lockNow logs out
    await act(async () => { void lockNow(); await jest.advanceTimersByTimeAsync(0); });
    await flush();
    nothing();
    expect(source()).toBe('none');

    // A later unlock: the old requests answer only now.
    await advance(1_000);
    inFlight.answer(wire.positions);
    inFlightRisk.answer(wire.risk);
    await flush();
    nothing();
    expect(dataRequests.requests).toHaveLength(4);
  });

  it('on "Lock now" also stops a slow snapshot read from bringing the data back', async () => {
    await succeed('positions');
    resetMobileData();
    installAuthServer();
    const load = loadSnapshot();
    await act(async () => { void lockNow(); await jest.advanceTimersByTimeAsync(0); });
    await flush();
    await load;
    nothing();
  });

  it('happens when a reset passkey is rejected', async () => {
    await succeed('positions');
    installAuthenticator();
    installAuthServer({ 'login/finish': 400 });
    await act(async () => { void unlock(); await jest.advanceTimersByTimeAsync(0); });
    await flush();
    nothing();
  });
});
