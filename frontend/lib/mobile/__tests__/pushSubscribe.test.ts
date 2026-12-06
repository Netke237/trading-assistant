import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '../lockState';
import { disablePush, enablePush, pushState } from '../pushSubscribe';

const API = 'https://api.example.test';
// 65 bytes as base64url, the shape of a VAPID public key.
const KEY = 'BAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8gISIjJCUmJygpKissLS4vMDEyMzQ1Njc4OTo7PD0-P0BB';

let calls: Array<{ url: string; init?: RequestInit }>;
let replies: Record<string, { status: number; body: unknown } | 'throw'>;
let permission: NotificationPermission;
let requestPermission: jest.Mock;
let existing: ReturnType<typeof makeSubscription> | null;
let subscribe: jest.Mock;

function makeSubscription() {
  return {
    endpoint: 'https://fcm.googleapis.com/fcm/send/abc',
    toJSON: () => ({ endpoint: 'https://fcm.googleapis.com/fcm/send/abc', keys: { p256dh: 'P', auth: 'A' }, expirationTime: null }),
    unsubscribe: jest.fn(async () => true),
  };
}

function setSupport(on: boolean) {
  const target = navigator as unknown as Record<string, unknown>;
  const win = window as unknown as Record<string, unknown>;
  if (!on) {
    delete target.serviceWorker;
    delete win.PushManager;
    delete win.Notification;
    return;
  }
  Object.defineProperty(navigator, 'serviceWorker', {
    configurable: true,
    value: {
      ready: Promise.resolve({
        pushManager: { getSubscription: async () => existing, subscribe },
      }),
    },
  });
  Object.defineProperty(window, 'PushManager', { configurable: true, value: function PushManager() {} });
  Object.defineProperty(window, 'Notification', {
    configurable: true,
    value: Object.defineProperty({ requestPermission }, 'permission', { get: () => permission }),
  });
}

beforeEach(() => {
  setApiBase(API);
  resetLockState();
  calls = [];
  replies = {
    [`${API}/api/push/public-key`]: { status: 200, body: { publicKey: KEY } },
    [`${API}/api/push/subscribe`]: { status: 200, body: { ok: true } },
  };
  permission = 'default';
  existing = null;
  requestPermission = jest.fn(async () => { permission = 'granted'; return permission; });
  subscribe = jest.fn(async () => { existing = makeSubscription(); return existing; });
  setSupport(true);
  window.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const r = replies[url];
    if (r === 'throw') throw new TypeError('Failed to fetch');
    const { status, body } = r ?? { status: 404, body: {} };
    return { status, ok: status >= 200 && status < 300, json: async () => body };
  }) as unknown as typeof window.fetch;
});
afterEach(() => { setApiBase(null); setSupport(false); });

const sent = () => calls.map((c) => `${c.init?.method ?? 'GET'} ${c.url}`);

describe('pushState', () => {
  it('is unsupported without a service worker, PushManager or Notification', async () => {
    setSupport(false);
    expect(await pushState()).toBe('unsupported');
  });
  it('is blocked when the permission is denied, off with none, on with a subscription', async () => {
    permission = 'denied';
    expect(await pushState()).toBe('blocked');
    permission = 'default';
    expect(await pushState()).toBe('off');
    permission = 'granted';
    expect(await pushState()).toBe('off');
    existing = makeSubscription();
    expect(await pushState()).toBe('on');
  });
  it('sends nothing', async () => {
    await pushState();
    expect(calls).toEqual([]);
  });
});

describe('enablePush', () => {
  it('asks once, subscribes with the server key and POSTs the subscription once', async () => {
    expect(await enablePush()).toEqual({ status: 'ok' });
    expect(requestPermission).toHaveBeenCalledTimes(1);
    expect(subscribe).toHaveBeenCalledTimes(1);
    const options = subscribe.mock.calls[0][0];
    expect(options.userVisibleOnly).toBe(true);
    expect(Array.from(new Uint8Array(options.applicationServerKey)).slice(0, 4)).toEqual([4, 1, 2, 3]);
    expect(sent()).toEqual([`GET ${API}/api/push/public-key`, `POST ${API}/api/push/subscribe`]);
    expect(calls[1].init).toMatchObject({ credentials: 'include' });
    expect(JSON.parse(calls[1].init?.body as string)).toEqual({
      endpoint: 'https://fcm.googleapis.com/fcm/send/abc', keys: { p256dh: 'P', auth: 'A' },
    });
  });

  it('does not prompt when the server cannot give a key (push off or no connection)', async () => {
    replies[`${API}/api/push/public-key`] = { status: 503, body: {} };
    expect(await enablePush()).toEqual({ status: 'unavailable' });
    replies[`${API}/api/push/public-key`] = 'throw';
    expect(await enablePush()).toEqual({ status: 'offline' });
    expect(requestPermission).not.toHaveBeenCalled();
  });

  it('is blocked, and posts nothing, when the person refuses', async () => {
    requestPermission.mockImplementation(async () => { permission = 'denied'; return permission; });
    expect(await enablePush()).toEqual({ status: 'blocked' });
    expect(subscribe).not.toHaveBeenCalled();
    expect(sent()).toEqual([`GET ${API}/api/push/public-key`]);
  });

  it('takes the subscription back when the server refuses it, so the state stays honest', async () => {
    replies[`${API}/api/push/subscribe`] = { status: 422, body: {} };
    expect(await enablePush()).toEqual({ status: 'unavailable' });
    expect(existing?.unsubscribe).toHaveBeenCalled();
    replies[`${API}/api/push/subscribe`] = 'throw';
    expect(await enablePush()).toEqual({ status: 'offline' });
  });

  it('is unsupported without the browser parts', async () => {
    setSupport(false);
    expect(await enablePush()).toEqual({ status: 'unsupported' });
    expect(calls).toEqual([]);
  });
});

describe('disablePush', () => {
  it('DELETEs the endpoint, then drops the browser subscription', async () => {
    permission = 'granted';
    existing = makeSubscription();
    const sub = existing;
    expect(await disablePush()).toEqual({ status: 'ok' });
    expect(sent()).toEqual([`DELETE ${API}/api/push/subscribe`]);
    expect(JSON.parse(calls[0].init?.body as string)).toEqual({ endpoint: sub.endpoint });
    expect(sub.unsubscribe).toHaveBeenCalled();
  });

  it('keeps the browser subscription when the server could not be told', async () => {
    existing = makeSubscription();
    replies[`${API}/api/push/subscribe`] = 'throw';
    expect(await disablePush()).toEqual({ status: 'offline' });
    expect(existing.unsubscribe).not.toHaveBeenCalled();
  });

  it('is ok with nothing subscribed, and sends nothing', async () => {
    expect(await disablePush()).toEqual({ status: 'ok' });
    expect(calls).toEqual([]);
  });
});
