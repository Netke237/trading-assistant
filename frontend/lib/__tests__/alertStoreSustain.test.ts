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
