/**
 * MOBILE-P0 T7b (#745): the server-owned alert delivery config.
 *
 * The backend (`/settings/alert-delivery`) owns 8 fields; the browser keeps a
 * persisted cache in `config` that is never the source of a write. One fake
 * backend + fake localStorage is shared by every store instance in a test.
 */
import { DEFAULT_CONFIG } from '@/lib/alertStore';

const SUPPORTED = ['TP_HIT', 'STOP_REACHED', 'STRUCTURAL_STOP_BREACHED', 'PREMIUM_STOP', 'TIME_STOP', 'EVENT_RISK', 'REGIME_CHANGE'];
const BACKUP_KEY = 'bamendjou:legacy-backup:alert-delivery';
const CACHE_KEY = 'bamendjou-alerts-v2';

type Block = {
  masterEnabled: boolean; enabledTypes: string[];
  dedupWindowMinutes: number; reminderIntervalHours: number; retentionDays: number;
  positionAlertRetentionDays: number; checkIntervalSeconds: number; positionSustainMinutes: number;
};

const SERVER_DEFAULT: Block = {
  masterEnabled: true, enabledTypes: [...SUPPORTED],
  dedupWindowMinutes: 15, reminderIntervalHours: 4, retentionDays: 30,
  positionAlertRetentionDays: 30, checkIntervalSeconds: 60, positionSustainMinutes: 0,
};

const srv = {
  block: null as Block | null,            // null = no alert_delivery block in settings.yaml
  down: false,
  failPost: 0,                            // number of upcoming POSTs to refuse with 500
  swallowPost: false,                     // POST says ok but does not store (verify failure)
  supported: [...SUPPORTED] as string[],
  posts: [] as Block[],
  gets: 0,
  postGate: [] as Array<() => Promise<void>>,   // one gate per upcoming POST, in order
  getGate: null as null | (() => Promise<void>),
  junkTypes: [] as string[],              // non-supported entries an old save left in the reply
};

function jsonRes(body: unknown, ok = true, status = 200) {
  return { ok, status, json: async () => JSON.parse(JSON.stringify(body)), text: async () => JSON.stringify(body) };
}

function installFetch() {
  global.fetch = jest.fn(async (url: unknown, init?: { method?: string; body?: string }) => {
    if (!String(url).endsWith('/settings/alert-delivery')) return jsonRes({}, false, 404);
    if (srv.down) throw new TypeError('Failed to fetch');
    if (init?.method === 'POST') {
      const body = JSON.parse(init.body as string) as Block;
      srv.posts.push(body);
      const gate = srv.postGate.shift();
      if (gate) await gate();
      if (srv.failPost > 0) { srv.failPost--; return jsonRes({ detail: 'boom' }, false, 500); }
      const saved: Block = {
        ...body,
        positionAlertRetentionDays: Math.max(1, body.positionAlertRetentionDays),
        checkIntervalSeconds: Math.max(15, body.checkIntervalSeconds),
        positionSustainMinutes: Math.max(0, body.positionSustainMinutes),
      };
      if (!srv.swallowPost) srv.block = saved;
      return jsonRes(saved);
    }
    srv.gets++;
    const gate = srv.getGate;
    const snapshot = srv.block ? { ...srv.block, enabledTypes: [...srv.block.enabledTypes, ...srv.junkTypes] } : null;
    if (gate) { srv.getGate = null; await gate(); }
    return jsonRes({
      supportedTypes: srv.supported,
      configured: snapshot !== null,
      ...(snapshot ?? SERVER_DEFAULT),
    });
  }) as unknown as typeof fetch;
}

function deferred() {
  let release!: () => void;
  const p = new Promise<void>((r) => { release = r; });
  return { wait: () => p, release };
}

type Mod = typeof import('@/lib/alertStore');
function freshStore(): Mod['useAlertStore'] {
  let m!: Mod;
  jest.isolateModules(() => {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    m = require('@/lib/alertStore');
  });
  return m.useAlertStore;
}

beforeEach(() => {
  localStorage.clear();
  srv.block = { ...SERVER_DEFAULT, enabledTypes: [...SERVER_DEFAULT.enabledTypes], dedupWindowMinutes: 20, masterEnabled: true };
  srv.down = false; srv.failPost = 0; srv.swallowPost = false;
  srv.supported = [...SUPPORTED]; srv.posts = []; srv.gets = 0; srv.postGate = []; srv.getGate = null; srv.junkTypes = [];
  installFetch();
});

describe('alertStore delivery: hydrate', () => {
  it('starts loading and has no server value', () => {
    const s = freshStore();
    expect(s.getState().deliveryStatus).toBe('loading');
    expect(s.getState().serverDelivery).toBeNull();
  });

  it('configured server: backend wins on the 8 fields; masterEnabled and supportedTypes come from it', async () => {
    srv.block = { ...SERVER_DEFAULT, masterEnabled: false, enabledTypes: ['TP_HIT'], dedupWindowMinutes: 7, reminderIntervalHours: 9, retentionDays: 11, positionAlertRetentionDays: 13, checkIntervalSeconds: 120, positionSustainMinutes: 3 };
    srv.supported = [...SUPPORTED];
    const s = freshStore();
    s.setState({ config: { ...DEFAULT_CONFIG, dedupWindowMinutes: 99, keepAlertsDays: 5, soundEnabled: true } });
    await s.getState().hydrateDelivery();
    const st = s.getState();
    expect(st.deliveryStatus).toBe('ready');
    expect(st.masterEnabled).toBe(false);
    expect(st.serverDelivery?.supportedTypes).toEqual(SUPPORTED);
    expect(st.config.dedupWindowMinutes).toBe(7);
    expect(st.config.reminderIntervalHours).toBe(9);
    expect(st.config.retentionDays).toBe(11);
    expect(st.config.positionAlertRetentionDays).toBe(13);
    expect(st.config.checkIntervalSeconds).toBe(120);
    expect(st.config.positionSustainMinutes).toBe(3);
    expect(st.config.enabledTypes.filter((t) => SUPPORTED.includes(t))).toEqual(['TP_HIT']);
    // device-local fields untouched
    expect(st.config.keepAlertsDays).toBe(5);
    expect(st.config.soundEnabled).toBe(true);
  });

  it('backend down: unavailable, a write is refused and nothing is POSTed', async () => {
    srv.down = true;
    const s = freshStore();
    await s.getState().hydrateDelivery();
    expect(s.getState().deliveryStatus).toBe('unavailable');
    expect(s.getState().deliveryLegacyBlocked).toBe(false);
    const ok = await s.getState().setDeliveryConfig({ dedupWindowMinutes: 30 });
    expect(ok).toBe(false);
    expect(srv.posts).toHaveLength(0);
  });

  it('a non-2xx GET is unavailable too', async () => {
    (global.fetch as jest.Mock).mockImplementationOnce(async () => jsonRes({ detail: 'x' }, false, 500));
    const s = freshStore();
    await s.getState().hydrateDelivery();
    expect(s.getState().deliveryStatus).toBe('unavailable');
  });

  it('a write before the first successful read is refused', async () => {
    const s = freshStore();
    expect(await s.getState().setDeliveryConfig({ dedupWindowMinutes: 30 })).toBe(false);
    expect(srv.posts).toHaveLength(0);
  });
});

describe('alertStore delivery: writes', () => {
  it('a second store instance sees the first one\'s write', async () => {
    const a = freshStore();
    await a.getState().hydrateDelivery();
    expect(await a.getState().setDeliveryConfig({ reminderIntervalHours: 12 })).toBe(true);
    const b = freshStore();
    await b.getState().hydrateDelivery();
    expect(b.getState().config.reminderIntervalHours).toBe(12);
    expect(b.getState().serverDelivery?.reminderIntervalHours).toBe(12);
  });

  it('failed POST: the server value is kept, error is set, the call returns false', async () => {
    const s = freshStore();
    await s.getState().hydrateDelivery();
    srv.failPost = 1;
    const ok = await s.getState().setDeliveryConfig({ dedupWindowMinutes: 45 });
    expect(ok).toBe(false);
    expect(s.getState().deliveryError).not.toBeNull();
    expect(s.getState().config.dedupWindowMinutes).toBe(20);
    expect(s.getState().serverDelivery?.dedupWindowMinutes).toBe(20);
    expect(s.getState().deliveryStatus).toBe('ready');
  });

  it('a successful write clears the error and replaces the 8 fields with the (clamped) reply', async () => {
    const s = freshStore();
    await s.getState().hydrateDelivery();
    srv.failPost = 1;
    await s.getState().setDeliveryConfig({ dedupWindowMinutes: 45 });
    expect(await s.getState().setDeliveryConfig({ checkIntervalSeconds: 5 })).toBe(true);
    expect(s.getState().deliveryError).toBeNull();
    expect(s.getState().config.checkIntervalSeconds).toBe(15); // server clamp wins
    expect(s.getState().serverDelivery?.checkIntervalSeconds).toBe(15);
  });

  it('masterEnabled:false on the server survives an unrelated edit', async () => {
    srv.block = { ...SERVER_DEFAULT, masterEnabled: false };
    const s = freshStore();
    await s.getState().hydrateDelivery();
    await s.getState().setDeliveryConfig({ retentionDays: 40 });
    expect(srv.posts[0]!.masterEnabled).toBe(false);
    expect(srv.block!.masterEnabled).toBe(false);
    expect(s.getState().masterEnabled).toBe(false);
  });

  it('two rapid edits to different fields, first response delayed: both persist', async () => {
    const s = freshStore();
    await s.getState().hydrateDelivery();
    const gate = deferred();
    srv.postGate = [gate.wait];
    const p1 = s.getState().setDeliveryConfig({ dedupWindowMinutes: 33 });
    const p2 = s.getState().setDeliveryConfig({ reminderIntervalHours: 6 });
    await Promise.resolve();
    expect(srv.posts).toHaveLength(1); // second one waits for the first
    gate.release();
    expect(await p1).toBe(true);
    expect(await p2).toBe(true);
    expect(srv.posts).toHaveLength(2);
    expect(srv.posts[1]!.dedupWindowMinutes).toBe(33);
    expect(srv.posts[1]!.reminderIntervalHours).toBe(6);
    expect(srv.block!.dedupWindowMinutes).toBe(33);
    expect(srv.block!.reminderIntervalHours).toBe(6);
    expect(s.getState().config.dedupWindowMinutes).toBe(33);
    expect(s.getState().config.reminderIntervalHours).toBe(6);
  });

  it('two rapid type toggles (function patches) both persist', async () => {
    const s = freshStore();
    await s.getState().hydrateDelivery();
    const gate = deferred();
    srv.postGate = [gate.wait];
    const drop = (t: string) => (cur: { enabledTypes: string[] }) => ({ enabledTypes: cur.enabledTypes.filter((x) => x !== t) });
    const p1 = s.getState().setDeliveryConfig(drop('TP_HIT'));
    const p2 = s.getState().setDeliveryConfig(drop('EVENT_RISK'));
    gate.release();
    await Promise.all([p1, p2]);
    expect(srv.block!.enabledTypes).not.toContain('TP_HIT');
    expect(srv.block!.enabledTypes).not.toContain('EVENT_RISK');
    expect(srv.block!.enabledTypes).toContain('REGIME_CHANGE');
  });

  it('a focus GET while a write is pending is skipped (no GET at all)', async () => {
    const s = freshStore();
    await s.getState().hydrateDelivery();
    const getsBefore = srv.gets;
    const gate = deferred();
    srv.postGate = [gate.wait];
    const p = s.getState().setDeliveryConfig({ dedupWindowMinutes: 50 });
    await s.getState().hydrateDelivery();
    expect(srv.gets).toBe(getsBefore);
    gate.release();
    await p;
    expect(s.getState().config.dedupWindowMinutes).toBe(50);
  });

  it('a GET that began before a write and finishes after it is dropped', async () => {
    const s = freshStore();
    await s.getState().hydrateDelivery();
    const getGate = deferred();
    srv.getGate = getGate.wait;
    const h = s.getState().hydrateDelivery();           // reads the OLD server value (20), then waits
    await Promise.resolve();
    const w = s.getState().setDeliveryConfig({ dedupWindowMinutes: 61 });
    await w;
    getGate.release();
    await h;
    expect(s.getState().config.dedupWindowMinutes).toBe(61);
    expect(s.getState().serverDelivery?.dedupWindowMinutes).toBe(61);
  });

  it('a failed write followed by a queued one: the queued one still runs from the last confirmed value', async () => {
    const s = freshStore();
    await s.getState().hydrateDelivery();
    const gate = deferred();
    srv.postGate = [gate.wait];
    srv.failPost = 1;
    const p1 = s.getState().setDeliveryConfig({ dedupWindowMinutes: 77 });
    const p2 = s.getState().setDeliveryConfig({ retentionDays: 55 });
    gate.release();
    expect(await p1).toBe(false);
    expect(await p2).toBe(true);
    expect(srv.posts[1]!.dedupWindowMinutes).toBe(20);    // failed edit is not carried
    expect(srv.block!.retentionDays).toBe(55);
    expect(srv.block!.dedupWindowMinutes).toBe(20);
  });
});

describe('alertStore delivery: enabledTypes split', () => {
  it('a server reply never drops a device-local type and ignores non-supported entries in it', async () => {
    srv.junkTypes = ['SCAN_COMPLETE', 'SCAN_FAILED']; // an old Alerts-page save left these on the server
    const s = freshStore();
    // device keeps SCAN_FAILED enabled and SCAN_COMPLETE disabled
    s.setState({ config: { ...DEFAULT_CONFIG, enabledTypes: [...SUPPORTED, 'SCAN_FAILED', 'EARNINGS_APPROACHING'] as never } });
    await s.getState().hydrateDelivery();
    let types = s.getState().config.enabledTypes as string[];
    expect(types).toContain('SCAN_FAILED');
    expect(types).toContain('EARNINGS_APPROACHING');
    expect(types).not.toContain('SCAN_COMPLETE');          // server's junk entry is ignored
    expect(types.filter((t) => t === 'SCAN_FAILED')).toHaveLength(1);
    expect(s.getState().serverDelivery?.enabledTypes.every((t) => SUPPORTED.includes(t))).toBe(true);
    await s.getState().setDeliveryConfig({ dedupWindowMinutes: 21 });
    types = s.getState().config.enabledTypes as string[];
    expect(types).toContain('SCAN_FAILED');
    expect(types).toContain('EARNINGS_APPROACHING');
    expect(types).not.toContain('SCAN_COMPLETE');
  });

  it('a write sends only supported types', async () => {
    const s = freshStore();
    s.setState({ config: { ...DEFAULT_CONFIG } });
    await s.getState().hydrateDelivery();
    await s.getState().setDeliveryConfig({ enabledTypes: ['TP_HIT', 'SCAN_COMPLETE', 'REGIME_CHANGE'] as never });
    expect(srv.posts[0]!.enabledTypes).toEqual(['TP_HIT', 'REGIME_CHANGE']);
    expect(s.getState().config.enabledTypes).toEqual(expect.arrayContaining(['TP_HIT', 'REGIME_CHANGE', 'SCAN_COMPLETE']));
    expect(s.getState().config.enabledTypes).not.toContain('STOP_REACHED');
  });

  it('supportedTypes comes from the server, not a hard-coded list', async () => {
    srv.supported = ['TP_HIT', 'STOP_REACHED'];
    srv.block = { ...SERVER_DEFAULT, enabledTypes: ['TP_HIT', 'STOP_REACHED'] };
    const s = freshStore();
    s.setState({ config: { ...DEFAULT_CONFIG } });
    await s.getState().hydrateDelivery();
    // PREMIUM_STOP is not supported by this server: it stays device-local, as cached
    expect(s.getState().config.enabledTypes).toContain('PREMIUM_STOP');
    await s.getState().setDeliveryConfig({ dedupWindowMinutes: 22 });
    expect(srv.posts[0]!.enabledTypes).toEqual(['TP_HIT', 'STOP_REACHED']);
  });
});

describe('alertStore delivery: legacy local config', () => {
  const legacy = { ...DEFAULT_CONFIG, dedupWindowMinutes: 5, reminderIntervalHours: 8, retentionDays: 90 };

  it('unconfigured server + cache equal to defaults: nothing to migrate, ready, no POST', async () => {
    srv.block = null;
    const s = freshStore();
    s.setState({ config: { ...DEFAULT_CONFIG } });
    await s.getState().hydrateDelivery();
    expect(s.getState().deliveryStatus).toBe('ready');
    expect(srv.posts).toHaveLength(0);
  });

  it('unconfigured server + differing cache: uploaded once, verified, ready', async () => {
    srv.block = null;
    const s = freshStore();
    s.setState({ config: legacy });
    await s.getState().hydrateDelivery();
    expect(srv.posts).toHaveLength(1);
    expect(srv.posts[0]!.dedupWindowMinutes).toBe(5);
    expect(srv.posts[0]!.masterEnabled).toBe(true);
    expect(s.getState().deliveryStatus).toBe('ready');
    expect(s.getState().deliveryLegacyBlocked).toBe(false);
    expect(s.getState().config.retentionDays).toBe(90);
    expect(srv.block!.retentionDays).toBe(90);
  });

  it('upload failure: stays unavailable, cache untouched, both actions work', async () => {
    srv.block = null;
    srv.failPost = 1;
    const s = freshStore();
    s.setState({ config: legacy });
    await s.getState().hydrateDelivery();
    expect(s.getState().deliveryStatus).toBe('unavailable');
    expect(s.getState().deliveryLegacyBlocked).toBe(true);
    expect(s.getState().config.dedupWindowMinutes).toBe(5);
    expect(s.getState().config.retentionDays).toBe(90);
    expect(await s.getState().setDeliveryConfig({ dedupWindowMinutes: 30 })).toBe(false);

    // Retry upload: the backend recovered
    await s.getState().retryLegacyUpload();
    expect(s.getState().deliveryStatus).toBe('ready');
    expect(s.getState().deliveryLegacyBlocked).toBe(false);
    expect(srv.block!.dedupWindowMinutes).toBe(5);
    expect(s.getState().config.retentionDays).toBe(90);
  });

  it('upload failure then "Use server values": backup written first, the server wins', async () => {
    srv.block = null;
    srv.failPost = 1;
    const s = freshStore();
    s.setState({ config: legacy });
    await s.getState().hydrateDelivery();
    expect(s.getState().deliveryLegacyBlocked).toBe(true);
    await s.getState().adoptServerDelivery();
    const backup = JSON.parse(localStorage.getItem(BACKUP_KEY) ?? 'null');
    expect(backup).toMatchObject({ dedupWindowMinutes: 5, reminderIntervalHours: 8, retentionDays: 90 });
    expect(s.getState().deliveryStatus).toBe('ready');
    expect(s.getState().deliveryLegacyBlocked).toBe(false);
    expect(s.getState().config.dedupWindowMinutes).toBe(15);
    expect(s.getState().config.retentionDays).toBe(30);
  });

  it('a rejected POST and a connection error on the POST are treated the same', async () => {
    srv.block = null;
    const s = freshStore();
    s.setState({ config: legacy });
    (global.fetch as jest.Mock).mockImplementation(async (url: unknown, init?: { method?: string }) => {
      if (init?.method === 'POST') throw new TypeError('Failed to fetch');
      return jsonRes({ supportedTypes: SUPPORTED, configured: false, ...SERVER_DEFAULT });
    });
    await s.getState().hydrateDelivery();
    expect(s.getState().deliveryStatus).toBe('unavailable');
    expect(s.getState().deliveryLegacyBlocked).toBe(true);
  });

  it('GET itself failed: unavailable with no actions (nothing is known)', async () => {
    srv.block = null;
    srv.down = true;
    const s = freshStore();
    s.setState({ config: legacy });
    await s.getState().hydrateDelivery();
    expect(s.getState().deliveryStatus).toBe('unavailable');
    expect(s.getState().deliveryLegacyBlocked).toBe(false);
    expect(s.getState().config.dedupWindowMinutes).toBe(5);
  });

  it('verify failure (POST ok, re-GET differs): unavailable, cache untouched', async () => {
    srv.block = null;
    srv.swallowPost = true;
    const s = freshStore();
    s.setState({ config: legacy });
    await s.getState().hydrateDelivery();
    expect(srv.posts).toHaveLength(1);
    expect(s.getState().deliveryStatus).toBe('unavailable');
    expect(s.getState().deliveryLegacyBlocked).toBe(true);
    expect(s.getState().config.dedupWindowMinutes).toBe(5);
    expect(localStorage.getItem(BACKUP_KEY)).toBeNull();
  });

  it('comparison clamps the cache and treats enabledTypes as a set restricted to supportedTypes', async () => {
    // server is configured at the clamp floor; the cache holds out-of-range values,
    // supported types in another order and device-local types the server never sees
    srv.block = { ...SERVER_DEFAULT, positionAlertRetentionDays: 1, checkIntervalSeconds: 15, positionSustainMinutes: 0, enabledTypes: ['REGIME_CHANGE', 'TP_HIT'] };
    const s = freshStore();
    s.setState({ config: {
      ...DEFAULT_CONFIG,
      dedupWindowMinutes: 15, reminderIntervalHours: 4, retentionDays: 30,
      positionAlertRetentionDays: 0, checkIntervalSeconds: 5, positionSustainMinutes: -2,
      enabledTypes: ['TP_HIT', 'SCAN_COMPLETE', 'REGIME_CHANGE'] as never,
    } });
    await s.getState().hydrateDelivery();
    expect(localStorage.getItem(BACKUP_KEY)).toBeNull();   // equal after clamping: no backup
    expect(s.getState().deliveryStatus).toBe('ready');
    expect(s.getState().config.enabledTypes).toContain('SCAN_COMPLETE');
  });

  it('configured server + differing cache: cache backed up before the server replaces it', async () => {
    const s = freshStore();
    s.setState({ config: { ...DEFAULT_CONFIG, dedupWindowMinutes: 3, retentionDays: 77 } });
    await s.getState().hydrateDelivery();
    const backup = JSON.parse(localStorage.getItem(BACKUP_KEY) ?? 'null');
    expect(backup).toMatchObject({ dedupWindowMinutes: 3, retentionDays: 77 });
    expect(s.getState().config.dedupWindowMinutes).toBe(20);
    expect(s.getState().config.retentionDays).toBe(30);
  });

  it('an existing backup is never overwritten', async () => {
    localStorage.setItem(BACKUP_KEY, '{"first":true}');
    const s = freshStore();
    s.setState({ config: { ...DEFAULT_CONFIG, dedupWindowMinutes: 3 } });
    await s.getState().hydrateDelivery();
    expect(localStorage.getItem(BACKUP_KEY)).toBe('{"first":true}');
    expect(s.getState().config.dedupWindowMinutes).toBe(20);
  });

  it('a malformed cache is ignored (defaults compared) and its raw text is backed up first', async () => {
    srv.block = null;
    localStorage.setItem(CACHE_KEY, '{not json');
    const s = freshStore();
    await s.getState().hydrateDelivery();
    expect(localStorage.getItem(BACKUP_KEY)).toBe('{not json');
    expect(s.getState().deliveryStatus).toBe('ready');
    expect(srv.posts).toHaveLength(0);
  });
});
