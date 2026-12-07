/**
 * Notification opt-in (MOBILE-P2-SCAN-JOBS T7). The third module that may send
 * a request method, after passkey.ts and scanJobs.ts: POST and DELETE to
 * /api/push/subscribe, and one GET of /api/push/public-key. Everything goes
 * through the one `fetch` in `request`, to /api/push only
 * (__tests__/mobileReadOnly.static.test.ts pins the target, the method and the
 * three calls). Nothing is stored here: the browser keeps the subscription, and
 * turning notifications on or off needs a connection.
 *
 * What the server sends is text; the service worker (public/m-sw.js) shows it.
 */
import { getApiBase } from '@/lib/apiBase';
import { reportUnauthorized } from './lockState';
import { FETCH_TIMEOUT_MS } from './mobileData';

export type PushState = 'unsupported' | 'off' | 'on' | 'blocked';

export type PushResult =
  | { status: 'ok' }
  | { status: 'offline' }
  | { status: 'unavailable' }
  /** The person refused the permission prompt, or the browser blocks notifications. */
  | { status: 'blocked' }
  | { status: 'unsupported' };

interface Reply { ok: boolean; body: unknown }

/** One request, bounded in time even if `fetch` never settles. Never rejects; null = no answer. */
async function request(
  tail: 'public-key' | 'subscribe',
  write?: { method: 'POST' | 'DELETE'; body: unknown },
): Promise<Reply | null> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timedOut = new Promise<null>((resolve) => {
    timer = setTimeout(() => {
      controller.abort();
      resolve(null);
    }, FETCH_TIMEOUT_MS);
  });
  const exchange = async (): Promise<Reply | null> => {
    try {
      const response = await fetch(`${getApiBase()}/api/push/${tail}`, {
        credentials: 'include',
        cache: 'no-store',
        signal: controller.signal,
        ...(write ? {
          method: write.method,
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(write.body),
        } : {}),
      });
      if (response.status === 401) reportUnauthorized();
      const body: unknown = await response.json().catch(() => null);
      return { ok: response.ok, body };
    } catch {
      return null;
    }
  };
  try {
    return await Promise.race([exchange(), timedOut]);
  } finally {
    clearTimeout(timer);
  }
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);

function supported(): boolean {
  return typeof navigator !== 'undefined' && 'serviceWorker' in navigator
    && typeof window !== 'undefined' && 'PushManager' in window && 'Notification' in window;
}

async function currentSubscription(): Promise<PushSubscription | null> {
  const registration = await navigator.serviceWorker.ready;
  return registration.pushManager.getSubscription();
}

/** The control's state: unsupported, off, on or blocked. Sends nothing. */
export async function pushState(): Promise<PushState> {
  if (!supported()) return 'unsupported';
  if (Notification.permission === 'denied') return 'blocked';
  try {
    return (await currentSubscription()) ? 'on' : 'off';
  } catch {
    return 'unsupported';
  }
}

function applicationServerKey(publicKey: string): Uint8Array<ArrayBuffer> {
  const base64 = publicKey.replace(/-/g, '+').replace(/_/g, '/').padEnd(Math.ceil(publicKey.length / 4) * 4, '=');
  const raw = atob(base64);
  const bytes = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

/**
 * Asks for the server's key first (so a server with push off, or no
 * connection, costs no permission prompt), then one permission prompt, one
 * browser subscription and one subscribe POST.
 */
export async function enablePush(): Promise<PushResult> {
  if (!supported()) return { status: 'unsupported' };
  const keyReply = await request('public-key');
  if (!keyReply) return { status: 'offline' };
  const publicKey = isRecord(keyReply.body) ? keyReply.body.publicKey : null;
  if (!keyReply.ok || typeof publicKey !== 'string') return { status: 'unavailable' };

  if ((await Notification.requestPermission()) !== 'granted') return { status: 'blocked' };

  let subscription: PushSubscription;
  try {
    const registration = await navigator.serviceWorker.ready;
    subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: applicationServerKey(publicKey),
    });
  } catch {
    return { status: 'unavailable' };
  }

  const json = subscription.toJSON();
  const reply = await request('subscribe', {
    method: 'POST',
    body: { endpoint: json.endpoint, keys: { p256dh: json.keys?.p256dh, auth: json.keys?.auth } },
  });
  if (reply?.ok) return { status: 'ok' };
  // The server does not know this subscription: do not keep one the screen would call "on".
  await subscription.unsubscribe().catch(() => false);
  return reply ? { status: 'unavailable' } : { status: 'offline' };
}

/** Tells the server first; the browser subscription is dropped only once it is told. */
export async function disablePush(): Promise<PushResult> {
  if (!supported()) return { status: 'unsupported' };
  let subscription: PushSubscription | null;
  try {
    subscription = await currentSubscription();
  } catch {
    return { status: 'unavailable' };
  }
  if (!subscription) return { status: 'ok' };
  const reply = await request('subscribe', { method: 'DELETE', body: { endpoint: subscription.endpoint } });
  if (!reply) return { status: 'offline' };
  if (!reply.ok) return { status: 'unavailable' };
  await subscription.unsubscribe().catch(() => false);
  return { status: 'ok' };
}
