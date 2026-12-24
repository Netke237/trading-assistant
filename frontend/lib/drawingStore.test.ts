import { useDrawingStore, migrateDrawings } from './drawingStore';
import type { Drawing } from '@/types/overlays';

// avoid real network in unit test
beforeAll(() => { global.fetch = jest.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve([]) })) as unknown as typeof fetch; });
beforeEach(() => { useDrawingStore.setState({ drawings: [] }); });

const d = (id: string): Drawing => ({ id, symbol: 'AAPL', interval: '1D', kind: 'hline', points: [{ time: 0, price: 100 }], color: '#fff', width: 1, createdAt: '2026-06-04T00:00:00Z' });

describe('drawingStore', () => {
  it('adds and removes a drawing', () => {
    useDrawingStore.getState().addDrawing(d('x1'));
    expect(useDrawingStore.getState().drawings).toHaveLength(1);
    useDrawingStore.getState().removeDrawing('x1');
    expect(useDrawingStore.getState().drawings).toHaveLength(0);
  });
  it('clearForSymbol removes every interval of the symbol only (D8)', () => {
    useDrawingStore.getState().addDrawing(d('a'));
    useDrawingStore.getState().addDrawing({ ...d('a1h'), interval: '1h' });
    useDrawingStore.getState().addDrawing({ ...d('b'), symbol: 'MSFT' });
    useDrawingStore.getState().clearForSymbol('AAPL');
    expect(useDrawingStore.getState().drawings.map((x) => x.id)).toEqual(['b']);
  });
  it('clearForSymbol calls DELETE API for each matching drawing', async () => {
    (global.fetch as jest.Mock).mockClear();
    useDrawingStore.getState().addDrawing(d('c1'));
    useDrawingStore.getState().addDrawing({ ...d('c2'), interval: '15min' });
    useDrawingStore.getState().addDrawing({ ...d('c3'), symbol: 'MSFT' });
    await flushMicrotasks();
    (global.fetch as jest.Mock).mockClear();
    useDrawingStore.getState().clearForSymbol('AAPL');
    expect(useDrawingStore.getState().drawings.map((x) => x.id)).toEqual(['c3']);
    await flushMicrotasks();
    expect(global.fetch).toHaveBeenCalledTimes(2);
    expect((global.fetch as jest.Mock).mock.calls[0][0]).toContain('/chart/drawings/c1');
    expect((global.fetch as jest.Mock).mock.calls[0][1]).toMatchObject({ method: 'DELETE' });
    expect((global.fetch as jest.Mock).mock.calls[1][0]).toContain('/chart/drawings/c2');
    expect((global.fetch as jest.Mock).mock.calls[1][1]).toMatchObject({ method: 'DELETE' });
  });
  it('updateDrawing updates local state and re-POSTs to API', async () => {
    (global.fetch as jest.Mock).mockClear();
    useDrawingStore.getState().addDrawing(d('u1'));
    await flushMicrotasks();
    (global.fetch as jest.Mock).mockClear();
    useDrawingStore.getState().updateDrawing('u1', { color: '#ff0000' });
    const updated = useDrawingStore.getState().drawings.find((x) => x.id === 'u1');
    expect(updated?.color).toBe('#ff0000');
    await flushMicrotasks();
    expect(global.fetch).toHaveBeenCalledTimes(1);
    expect((global.fetch as jest.Mock).mock.calls[0][0]).toContain('/chart/drawings');
    expect((global.fetch as jest.Mock).mock.calls[0][1]).toMatchObject({ method: 'POST' });
  });
});

describe('drawingStore — measure kind', () => {
  it('round-trips a measure drawing through the POST body and syncFromBackend', async () => {
    const measure: Drawing = {
      ...d('m1'), kind: 'measure',
      points: [{ time: 0, price: 325.5 }, { time: 86400, price: 347.24 }],
    };
    (global.fetch as jest.Mock).mockClear();
    useDrawingStore.getState().addDrawing(measure);
    await flushMicrotasks();
    const posted = JSON.parse((global.fetch as jest.Mock).mock.calls[0][1].body);
    expect(posted).toEqual({ ...measure, locked: false });

    useDrawingStore.setState({ drawings: [] });
    const { createdAt, ...rest } = posted;
    (global.fetch as jest.Mock).mockImplementationOnce(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([{ ...rest, created_at: createdAt }]) }));
    await useDrawingStore.getState().syncFromBackend('AAPL');
    expect(useDrawingStore.getState().drawings).toEqual([{ ...measure, locked: false }]);
  });
});

describe('drawingStore — lock (#1035)', () => {
  const posts = () => (global.fetch as jest.Mock).mock.calls
    .filter((c) => c[1]?.method === 'POST').map((c) => JSON.parse(c[1].body));

  it('sends locked on every upsert', async () => {
    (global.fetch as jest.Mock).mockClear();
    useDrawingStore.getState().addDrawing(d('l1'));
    useDrawingStore.getState().updateDrawing('l1', { locked: true });
    useDrawingStore.getState().updateDrawing('l1', { locked: false });
    await new Promise((r) => setTimeout(r, 0));
    expect(posts().map((b) => b.locked)).toEqual([false, true, false]);
  });

  it('reads locked back from the server', async () => {
    const { createdAt, ...rest } = d('l2');
    (global.fetch as jest.Mock).mockImplementationOnce(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([{ ...rest, locked: true, created_at: createdAt }]) }));
    await useDrawingStore.getState().syncFromBackend('AAPL');
    expect(useDrawingStore.getState().drawings).toEqual([{ ...d('l2'), locked: true }]);
  });

  it('clearForSymbol keeps locked drawings and sends no DELETE for them', async () => {
    useDrawingStore.setState({ drawings: [d('free'), { ...d('kept'), locked: true }] });
    (global.fetch as jest.Mock).mockClear();
    useDrawingStore.getState().clearForSymbol('AAPL');
    await new Promise((r) => setTimeout(r, 0));
    expect(useDrawingStore.getState().drawings.map((x) => x.id)).toEqual(['kept']);
    expect((global.fetch as jest.Mock).mock.calls.map((c) => c[0])).toEqual([
      expect.stringMatching(/\/chart\/drawings\/free$/),
    ]);
  });
});

describe('drawingStore — migrate (T4)', () => {
  it('v1 -> v2 sets locked: false on every drawing and keeps the rest', () => {
    const state = { drawings: [d('d1'), { ...d('d2'), interval: '1h' as const }] };
    expect(migrateDrawings(state, 1)).toEqual({
      drawings: [{ ...d('d1'), locked: false }, { ...d('d2'), interval: '1h', locked: false }],
    });
  });
  it('leaves a v2 state alone', () => {
    const state = { drawings: [{ ...d('d1'), locked: true }] };
    expect(migrateDrawings(state, 2)).toEqual(state);
  });
  it('rehydrates a saved v1 value unlocked, under the same key', async () => {
    localStorage.setItem('bamendjou:drawings', JSON.stringify({ state: { drawings: [d('old')] }, version: 1 }));
    await useDrawingStore.persist.rehydrate();
    expect(useDrawingStore.getState().drawings).toEqual([{ ...d('old'), locked: false }]);
    expect(useDrawingStore.persist.getOptions().version).toBe(2);
  });

  it('handles null persisted state without throwing', () => {
    expect(migrateDrawings(null, 0)).toEqual({});
  });
});

interface Deferred<T> {
  promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (reason?: unknown) => void;
}

function createDeferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

async function flushMicrotasks(turns = 6): Promise<void> {
  for (let i = 0; i < turns; i += 1) {
    await Promise.resolve();
  }
}

describe('drawingStore — D3 normalization, persist:false, mutation queue & sync coordination', () => {
  it('normalizes created_at from syncFromBackend so subsequent updateDrawing POSTs valid createdAt', async () => {
    const serverRow = {
      id: 'norm-1',
      symbol: 'AAPL',
      interval: '1D',
      kind: 'hline',
      points: [{ time: 1700000000, price: 150 }],
      color: '#ffffff',
      width: 1,
      created_at: '2026-12-01T10:00:00Z',
    };
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([serverRow]) } as Response),
    );

    await useDrawingStore.getState().syncFromBackend('AAPL');

    const loaded = useDrawingStore.getState().drawings.find((x) => x.id === 'norm-1');
    expect(loaded?.createdAt).toBe('2026-12-01T10:00:00Z');
    expect((loaded as unknown as Record<string, unknown>)?.created_at).toBeUndefined();

    (global.fetch as jest.Mock).mockClear();
    useDrawingStore.getState().updateDrawing('norm-1', { color: '#00ff00' });
    await flushMicrotasks();

    expect(global.fetch).toHaveBeenCalledTimes(1);
    const [, init] = (global.fetch as jest.Mock).mock.calls[0];
    expect(init.method).toBe('POST');
    const body = JSON.parse(init.body as string);
    expect(body.createdAt).toBe('2026-12-01T10:00:00Z');
  });

  it('updateDrawing with { persist: false } updates local state without calling fetch', async () => {
    global.fetch = jest.fn(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response),
    );
    useDrawingStore.getState().addDrawing(d('nopersist-1'));
    await flushMicrotasks();
    (global.fetch as jest.Mock).mockClear();

    useDrawingStore.getState().updateDrawing('nopersist-1', { color: '#123456' }, { persist: false });
    await flushMicrotasks();

    expect(useDrawingStore.getState().drawings.find((x) => x.id === 'nopersist-1')?.color).toBe('#123456');
    expect(global.fetch).not.toHaveBeenCalled();
  });

  it('serializes removeDrawing followed by addDrawing for the same id until DELETE settles', async () => {
    const deleteDeferred = createDeferred<Response>();
    const events: string[] = [];

    global.fetch = jest.fn((_url: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? 'GET';
      events.push(method);
      if (method === 'DELETE') return deleteDeferred.promise;
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) } as Response);
    });

    useDrawingStore.getState().addDrawing(d('ser-1'));
    await flushMicrotasks();
    events.length = 0;

    useDrawingStore.getState().removeDrawing('ser-1');
    useDrawingStore.getState().addDrawing({ ...d('ser-1'), color: '#ff00ff' });
    await flushMicrotasks();

    // POST must NOT be issued while DELETE is still unresolved.
    expect(events).toEqual(['DELETE']);

    deleteDeferred.resolve({ ok: true } as Response);
    await flushMicrotasks();

    expect(events).toEqual(['DELETE', 'POST']);
  });

  it('does not stall queued mutations for the same id when the first request rejects', async () => {
    const firstDelete = createDeferred<Response>();
    const events: string[] = [];

    global.fetch = jest.fn((_url: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? 'GET';
      events.push(method);
      if (method === 'DELETE') return firstDelete.promise;
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) } as Response);
    });

    useDrawingStore.getState().addDrawing(d('err-1'));
    await flushMicrotasks();
    events.length = 0;

    useDrawingStore.getState().removeDrawing('err-1');
    useDrawingStore.getState().addDrawing({ ...d('err-1'), color: '#00ffff' });
    await flushMicrotasks();
    expect(events).toEqual(['DELETE']);

    firstDelete.reject(new Error('network down'));
    await flushMicrotasks();

    expect(events).toEqual(['DELETE', 'POST']);
  });

  it('syncFromBackend awaits queued mutations before GET and preserves local state for mutations in flight at GET (R2-F2)', async () => {
    const pendingDelete = createDeferred<Response>();
    const pendingInFlightDelete = createDeferred<Response>();
    const pendingUpdate = createDeferred<Response>();
    const getDeferred = createDeferred<Response>();
    const calls: string[] = [];

    global.fetch = jest.fn((url: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? 'GET';
      const u = String(url);
      calls.push(`${method}:${u}`);
      if (method === 'DELETE' && u.includes('sync-del-pre')) return pendingDelete.promise;
      if (method === 'DELETE' && u.includes('sync-del-during')) return pendingInFlightDelete.promise;
      if (method === 'POST' && init?.body && String(init.body).includes('sync-edit')) return pendingUpdate.promise;
      if (method === 'GET') return getDeferred.promise;
      return Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response);
    });

    try {
      useDrawingStore.setState({
        drawings: [
          { ...d('sync-del-pre'), color: '#111111' },
          { ...d('sync-del-during'), color: '#111111' },
          { ...d('sync-edit'), color: '#222222' },
          { ...d('sync-other'), symbol: 'MSFT', color: '#333333' },
        ],
      });

      // Queue a DELETE before syncFromBackend starts.
      useDrawingStore.getState().removeDrawing('sync-del-pre');

      const syncPromise = useDrawingStore.getState().syncFromBackend('AAPL');
      await flushMicrotasks();

      // GET must not be called until the already-queued DELETE settles.
      expect(calls.some((c) => c.startsWith('GET:'))).toBe(false);

      // Resolve the pre-queued DELETE so syncFromBackend proceeds to GET.
      pendingDelete.resolve({ ok: true } as Response);
      await flushMicrotasks();
      expect(calls.some((c) => c.startsWith('GET:'))).toBe(true);

      // Start an edit and a delete AFTER GET started; both stay in flight while GET resolves.
      useDrawingStore.getState().updateDrawing('sync-edit', { color: '#abcdef' });
      useDrawingStore.getState().removeDrawing('sync-del-during');
      await flushMicrotasks();

      getDeferred.resolve({
        ok: true,
        json: () => Promise.resolve([
          // Backend already processed sync-del-pre before GET, but still returns stale sync-del-during and sync-edit.
          { ...d('sync-del-during'), color: '#111111', created_at: '2026-06-04T00:00:00Z' },
          { ...d('sync-edit'), color: '#222222', created_at: '2026-06-04T00:00:00Z' },
        ]),
      } as Response);
      await syncPromise;

      const remaining = useDrawingStore.getState().drawings;
      // Neither deleted drawing is resurrected; edited drawing keeps local color; MSFT drawing preserved.
      expect(remaining.find((x) => x.id === 'sync-del-pre')).toBeUndefined();
      expect(remaining.find((x) => x.id === 'sync-del-during')).toBeUndefined();
      expect(remaining.find((x) => x.id === 'sync-edit')?.color).toBe('#abcdef');
      expect(remaining.find((x) => x.id === 'sync-other')?.color).toBe('#333333');
    } finally {
      pendingDelete.resolve({ ok: true } as Response);
      pendingInFlightDelete.resolve({ ok: true } as Response);
      pendingUpdate.resolve({ ok: true } as Response);
      getDeferred.resolve({ ok: true, json: () => Promise.resolve([]) } as Response);
      await flushMicrotasks();
    }
  });

  it('syncFromBackend preserves local state for mutations that BOTH started AND settled during GET (R3-F2)', async () => {
    const getDeferred = createDeferred<Response>();

    global.fetch = jest.fn((_url: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? 'GET';
      if (method === 'GET') return getDeferred.promise;
      return Promise.resolve({ ok: true, json: () => Promise.resolve({}) } as Response);
    });

    useDrawingStore.setState({
      drawings: [
        { ...d('r3-edit'), color: '#111111' },
        { ...d('r3-del'), color: '#222222' },
        { ...d('r3-clean'), color: '#333333' },
      ],
    });

    const syncPromise = useDrawingStore.getState().syncFromBackend('AAPL');
    await flushMicrotasks();

    // Both mutations START and FULLY SETTLE while GET is still unresolved.
    useDrawingStore.getState().updateDrawing('r3-edit', { color: '#ff5500' });
    useDrawingStore.getState().removeDrawing('r3-del');
    await flushMicrotasks();

    getDeferred.resolve({
      ok: true,
      json: () => Promise.resolve([
        { ...d('r3-edit'), color: '#111111', created_at: '2026-06-04T00:00:00Z' },
        { ...d('r3-del'), color: '#222222', created_at: '2026-06-04T00:00:00Z' },
        { ...d('r3-clean'), color: '#999999', created_at: '2026-06-04T00:00:00Z' },
      ]),
    } as Response);
    await syncPromise;

    const remaining = useDrawingStore.getState().drawings;
    expect(remaining.find((x) => x.id === 'r3-edit')?.color).toBe('#ff5500');
    expect(remaining.find((x) => x.id === 'r3-del')).toBeUndefined();
    expect(remaining.find((x) => x.id === 'r3-clean')?.color).toBe('#999999');
  });

  it('clearForSymbol routes every cleared id through mutation queue before subsequent addDrawing or syncFromBackend', async () => {
    const deleteDeferred = createDeferred<Response>();
    const events: string[] = [];

    global.fetch = jest.fn((url: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? 'GET';
      const u = String(url);
      events.push(`${method}:${u}`);
      if (method === 'DELETE' && u.includes('clr-1')) return deleteDeferred.promise;
      return Promise.resolve({ ok: true, json: () => Promise.resolve([]) } as Response);
    });

    useDrawingStore.setState({
      drawings: [d('clr-1'), d('clr-2')],
    });

    useDrawingStore.getState().clearForSymbol('AAPL');
    useDrawingStore.getState().addDrawing({ ...d('clr-1'), color: '#00ff00' });
    await flushMicrotasks();

    // POST for clr-1 must wait until DELETE for clr-1 settles.
    expect(events.some((e) => e.startsWith('POST:'))).toBe(false);

    deleteDeferred.resolve({ ok: true } as Response);
    await flushMicrotasks();

    expect(events.some((e) => e.startsWith('POST:'))).toBe(true);
    const idxDel = events.findIndex((e) => e.startsWith('DELETE:') && e.includes('clr-1'));
    const idxPost = events.findIndex((e) => e.startsWith('POST:'));
    expect(idxDel).toBeGreaterThanOrEqual(0);
    expect(idxPost).toBeGreaterThan(idxDel);
  });
});

describe('drawingStore — D8 symbol-wide sync', () => {
  it('requests without interval, replaces the symbol drawings of all intervals, keeps others and local mutations', async () => {
    const urls: string[] = [];
    let resolveGet!: (v: Response) => void;
    const get = new Promise<Response>((res) => { resolveGet = res; });
    global.fetch = jest.fn((url: RequestInfo | URL, init?: RequestInit) => {
      if ((init?.method ?? 'GET') === 'GET') { urls.push(String(url)); return get; }
      return Promise.resolve({ ok: true } as Response);
    });
    useDrawingStore.setState({
      drawings: [
        { ...d('d8-day'), color: '#111111' },
        { ...d('d8-hour'), interval: '1h', color: '#111111' },
        { ...d('d8-edited'), interval: '15min', color: '#111111' },
        { ...d('d8-msft'), symbol: 'MSFT', color: '#111111' },
      ],
    });

    const sync = useDrawingStore.getState().syncFromBackend('AAPL');
    await flushMicrotasks();
    useDrawingStore.getState().updateDrawing('d8-edited', { color: '#abcdef' });
    await flushMicrotasks();
    const server = (id: string, interval: string) => ({ ...d(id), interval, color: '#999999' });
    resolveGet({
      ok: true,
      json: () => Promise.resolve([
        server('d8-day', '1D'), server('d8-hour', '1h'), server('d8-edited', '15min'), server('d8-new', '4h'),
      ]),
    } as Response);
    await sync;

    expect(urls).toHaveLength(1);
    expect(urls[0]).toMatch(/\/chart\/drawings\?symbol=AAPL$/);
    const colors = Object.fromEntries(useDrawingStore.getState().drawings.map((x) => [x.id, x.color]));
    expect(colors).toEqual({
      'd8-day': '#999999',
      'd8-hour': '#999999',
      'd8-edited': '#abcdef',
      'd8-new': '#999999',
      'd8-msft': '#111111',
    });
  });
});

describe('drawingStore — delete during an in-flight sync (D8)', () => {
  it('a drawing of another interval deleted while the GET is in flight does not come back', async () => {
    let resolveGet!: (v: Response) => void;
    const get = new Promise<Response>((res) => { resolveGet = res; });
    global.fetch = jest.fn((_url: RequestInfo | URL, init?: RequestInit) =>
      (init?.method ?? 'GET') === 'GET' ? get : Promise.resolve({ ok: true } as Response));
    useDrawingStore.setState({ drawings: [d('f-day'), { ...d('f-hour'), interval: '1h' }] });

    const sync = useDrawingStore.getState().syncFromBackend('AAPL');
    await flushMicrotasks();
    useDrawingStore.getState().removeDrawing('f-hour');
    await flushMicrotasks();
    resolveGet({ ok: true, json: () => Promise.resolve([d('f-day'), { ...d('f-hour'), interval: '1h' }]) } as Response);
    await sync;

    expect(useDrawingStore.getState().drawings.map((x) => x.id)).toEqual(['f-day']);
  });
});
