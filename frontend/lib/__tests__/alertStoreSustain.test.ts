/**
 * ALERT-NOTIFY-SUSTAIN: with a sustain delay set the backend refuses a report
 * ("not_sustained"). The store must keep asking while the condition stays true.
 */
import { useAlertStore, DEFAULT_CONFIG } from '@/lib/alertStore';

const T0 = Date.parse('2026-12-04T15:00:00Z');
const SCAN = 30_000; // the Dashboard / Portfolio scan interval

const REFUSED = { sent: false, reason: 'not_sustained' };
const ACCEPTED = { sent: true };

let fetchMock: jest.Mock;
const originalFetch = global.fetch;

function replies(body: unknown, ok = true) {
  fetchMock.mockResolvedValue({ ok, json: async () => body });
}

const flush = async () => { for (let i = 0; i < 10; i += 1) await Promise.resolve(); };

// Each test uses its own recId: the "awaiting" memory is module-level.
function stop(recId: string) {
  return {
    kind: 'Critical' as const, symbol: 'AAPL', reason: 'Stop breached', recId,
    alertType: 'STOP_REACHED' as const,
  };
}

async function scan(recId: string, at: number) {
  jest.setSystemTime(at);
  useAlertStore.getState().addToast(stop(recId));
  await flush();
}

const stamp = (recId: string) => useAlertStore.getState().firedAlerts[`${recId}-STOP_REACHED`];
const ack = () => useAlertStore.getState().acknowledgeAlert(useAlertStore.getState().toasts[0]!.id);

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(T0);
  fetchMock = jest.fn();
  global.fetch = fetchMock as unknown as typeof fetch;
  useAlertStore.setState({
    toasts: [], config: DEFAULT_CONFIG, firedAlerts: {}, suppressedAlerts: {}, episodes: {},
  });
});

afterEach(() => {
  jest.useRealTimers();
  global.fetch = originalFetch;
});

it('asks again on the next scan after a refusal, then throttles once accepted', async () => {
  replies(REFUSED);
  await scan('R1', T0);
  expect(stamp('R1')).toBeUndefined();
  await scan('R1', T0 + SCAN);
  expect(fetchMock).toHaveBeenCalledTimes(2);

  replies(ACCEPTED);
  await scan('R1', T0 + 2 * SCAN);
  await scan('R1', T0 + 3 * SCAN);
  expect(fetchMock).toHaveBeenCalledTimes(3);
  expect(stamp('R1')).toBe(T0 + 2 * SCAN);
});

it('keeps reporting an alert acknowledged during the delay until it is accepted', async () => {
  replies(REFUSED);
  await scan('R2', T0);
  ack();
  await scan('R2', T0 + SCAN);
  expect(fetchMock).toHaveBeenCalledTimes(2);

  replies(ACCEPTED);
  await scan('R2', T0 + 2 * SCAN);
  expect(fetchMock).toHaveBeenCalledTimes(3);
  // Accepted: the acknowledgement silences it again, past the throttle window too.
  await scan('R2', T0 + 3 * SCAN);
  await scan('R2', T0 + 60 * 60_000);
  expect(fetchMock).toHaveBeenCalledTimes(3);
  expect(useAlertStore.getState().toasts).toHaveLength(1);
  expect(useAlertStore.getState().toasts[0]!.acknowledged).toBe(true);
});

it('does not re-report an acknowledged alert that was accepted at once', async () => {
  replies(ACCEPTED);
  await scan('R3', T0);
  ack();
  await scan('R3', T0 + 60 * 60_000);
  expect(fetchMock).toHaveBeenCalledTimes(1);
});

it('keeps the throttle when the request fails', async () => {
  fetchMock.mockRejectedValue(new Error('offline'));
  await scan('R4', T0);
  await scan('R4', T0 + SCAN);
  expect(fetchMock).toHaveBeenCalledTimes(1);
  expect(stamp('R4')).toBe(T0);
});

it('keeps the throttle on an error response', async () => {
  replies(REFUSED, false);
  await scan('R5', T0);
  expect(stamp('R5')).toBe(T0);
});

it('keeps the throttle for any other refusal', async () => {
  replies({ sent: false, reason: 'position_not_found' });
  await scan('R7', T0);
  await scan('R7', T0 + SCAN);
  expect(fetchMock).toHaveBeenCalledTimes(1);
  expect(stamp('R7')).toBe(T0);
});

it('does not remove the stamp of a newer report', async () => {
  let answer!: (v: unknown) => void;
  fetchMock.mockReturnValueOnce(new Promise((resolve) => { answer = resolve; }));
  await scan('R6', T0);
  replies(ACCEPTED);
  const later = T0 + 60 * 60_000; // past the throttle window: a second report
  await scan('R6', later);

  answer({ ok: true, json: async () => REFUSED });
  await flush();
  expect(stamp('R6')).toBe(later);
});

describe('ALERT-TOAST-SUSTAIN: with a delay set, the pop-up waits for the server', () => {
  const LABEL = ' (not confirmed by the server)';
  const HOUR = 3_600_000;
  const rows = () => useAlertStore.getState().toasts;
  const episode = (recId: string) => useAlertStore.getState().episodes[`${recId}-STOP_REACHED`];
  let beeps: jest.Mock;
  const originalAudio = window.AudioContext;

  beforeAll(() => {
    beeps = jest.fn();
    window.AudioContext = jest.fn(() => ({
      state: 'running', currentTime: 0, destination: {},
      createOscillator: () => ({ connect: jest.fn(), frequency: {}, start: beeps, stop: jest.fn() }),
    })) as unknown as typeof AudioContext;
  });
  afterAll(() => { window.AudioContext = originalAudio; });

  beforeEach(() => {
    beeps.mockClear();
    useAlertStore.setState({ config: { ...DEFAULT_CONFIG, positionSustainMinutes: 10, soundEnabled: true } });
  });

  async function priced(recId: string, at: number, price: string) {
    jest.setSystemTime(at);
    useAlertStore.getState().addToast({ ...stop(recId), reason: price });
    await flush();
  }

  it('shows and sounds nothing while refused, then once on acceptance', async () => {
    replies(REFUSED);
    await scan('H1', T0);
    await scan('H1', T0 + SCAN);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(rows()).toHaveLength(0);
    expect(episode('H1')).toBeUndefined();
    expect(beeps).not.toHaveBeenCalled();

    replies(ACCEPTED);
    await scan('H1', T0 + 2 * SCAN);
    await scan('H1', T0 + 3 * SCAN);
    expect(rows()).toHaveLength(1);
    expect(rows()[0]!.reason).toBe('Stop breached');
    expect(beeps).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it('treats a deduped sent:false without a reason as accepted', async () => {
    replies({ sent: false });
    await scan('H2', T0);
    expect(rows()[0]!.reason).toBe('Stop breached');
  });

  it.each([
    ['network error', () => fetchMock.mockRejectedValue(new Error('offline'))],
    ['error status', () => replies({}, false)],
    ['position_not_found', () => replies({ sent: false, reason: 'position_not_found' })],
    ['unreadable body', () => replies(null)],
  ])('shows a labelled pop-up on %s and keeps the label on refresh', async (name, arrange) => {
    arrange();
    const id = `H3-${name}`;
    await scan(id, T0);
    await scan(id, T0 + SCAN);
    expect(rows()).toHaveLength(1);
    expect(rows()[0]!.reason).toBe(`Stop breached${LABEL}`);
    expect(beeps).toHaveBeenCalledTimes(1);
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).reason).toBe('Stop breached');
  });

  it('shows a labelled pop-up when the server does not answer in 10 s, once', async () => {
    let answer!: (v: unknown) => void;
    fetchMock.mockReturnValue(new Promise((resolve) => { answer = resolve; }));
    await scan('H4', T0);
    await scan('H4', T0 + SCAN);
    expect(fetchMock).toHaveBeenCalledTimes(1); // one in flight
    expect(rows()).toHaveLength(0);
    jest.advanceTimersByTime(10_000);
    expect(rows()[0]!.reason).toBe(`Stop breached${LABEL}`);
    answer({ ok: true, json: async () => ACCEPTED });
    await flush();
    expect(rows()).toHaveLength(1);
    expect(beeps).toHaveBeenCalledTimes(1);
  });

  it('holds the daily reminder but still refreshes the price on the open row', async () => {
    replies(ACCEPTED);
    await priced('H5', T0, 'price 99');
    replies(REFUSED);
    const due = T0 + 25 * HOUR;
    await priced('H5', due, 'price 85');
    expect(rows()[0]!.reason).toBe('price 85');
    expect(episode('H5')!.lastSeenAt).toBe(due);
    expect(episode('H5')!.lastSurfacedAt).toBe(T0);
    expect(beeps).toHaveBeenCalledTimes(1);

    replies(ACCEPTED);
    await priced('H5', due + SCAN, 'price 84');
    expect(beeps).toHaveBeenCalledTimes(2);
    expect(rows()[0]!.firedAt).toBe(new Date(T0).toISOString());
  });

  it('keeps the first trigger time when refusals outlast the episode gap', async () => {
    replies(ACCEPTED);
    await scan('H6', T0);
    replies(REFUSED);
    for (let h = 25; h <= 121; h += 24) await scan('H6', T0 + h * HOUR);
    replies(ACCEPTED);
    await scan('H6', T0 + 122 * HOUR);
    expect(rows()[0]!.firedAt).toBe(new Date(T0).toISOString());
  });

  it('keeps an acknowledged alert silent until its reminder is accepted', async () => {
    replies(ACCEPTED);
    await scan('H7', T0);
    ack();
    await scan('H7', T0 + HOUR);
    expect(rows()).toHaveLength(1);
    replies(REFUSED);
    await scan('H7', T0 + 25 * HOUR);
    expect(rows()).toHaveLength(1);
    expect(useAlertStore.getState().suppressedAlerts['H7-STOP_REACHED']).toBe(true);
    replies(ACCEPTED);
    await scan('H7', T0 + 25 * HOUR + SCAN);
    expect(rows()).toHaveLength(2);
    expect(beeps).toHaveBeenCalledTimes(2);
  });

  it('does not hold a type without a sustain clock, or any type at delay 0', async () => {
    replies(REFUSED);
    useAlertStore.getState().addToast({ ...stop('H8'), alertType: 'TIME_STOP' });
    expect(rows()).toHaveLength(1);
    useAlertStore.setState({ config: DEFAULT_CONFIG });
    useAlertStore.getState().addToast(stop('H9'));
    expect(rows()).toHaveLength(2);
    await flush();
  });
});
