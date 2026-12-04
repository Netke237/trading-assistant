/**
 * A small in-memory IndexedDB for the phone snapshot tests (MOBILE-P1b B4,
 * #762): open/upgrade, one transaction at a time in creation order (as the real
 * one does for overlapping readwrite transactions), get/put/delete.
 */
type Callback = (() => void) | null;

interface FakeRequest {
  result: unknown;
  error: unknown;
  onsuccess: Callback;
  onerror: Callback;
  onupgradeneeded: Callback;
}

const request = (): FakeRequest =>
  ({ result: undefined, error: null, onsuccess: null, onerror: null, onupgradeneeded: null });

const tick = () => Promise.resolve();
const copy = <T>(value: T): T => (value === undefined ? value : JSON.parse(JSON.stringify(value)));

export function installFakeIndexedDB() {
  const stores = new Map<string, Map<string, unknown>>();
  /** `open` and `put` fail while set. */
  const mode = { openFails: false, putThrows: false };
  /** Database names opened and keys written, for the read-only checks (B7). */
  const log = { opened: [] as string[], written: [] as string[] };
  let queue: Promise<void> = Promise.resolve();

  function transaction(name: string) {
    const operations: Array<{ run: () => unknown; req: FakeRequest }> = [];
    const tx = {
      error: null as unknown,
      oncomplete: null as Callback,
      onerror: null as Callback,
      onabort: null as Callback,
      objectStore: () => {
        const data = () => stores.get(name)!;
        const add = (run: () => unknown) => {
          const req = request();
          operations.push({ run, req });
          return req;
        };
        return {
          get: (key: string) => add(() => copy(data().get(key))),
          put: (value: unknown, key: string) => {
            if (mode.putThrows) throw new Error('QuotaExceededError');
            const stored = copy(value);
            log.written.push(key);
            return add(() => { data().set(key, stored); return key; });
          },
          delete: (key: string) => add(() => { data().delete(key); }),
        };
      },
    };
    queue = queue.then(async () => {
      await tick();
      try {
        while (operations.length) {
          const { run, req } = operations.shift()!;
          await tick();
          req.result = run();
          req.onsuccess?.();
        }
        tx.oncomplete?.();
      } catch (error) {
        tx.error = error;
        tx.onabort?.();
      }
    });
    return tx;
  }

  const database = {
    createObjectStore: (name: string) => { stores.set(name, new Map()); },
    transaction,
    close: () => {},
  };

  const factory = {
    open: (databaseName: string) => {
      log.opened.push(databaseName);
      const req = request();
      void tick().then(() => {
        if (mode.openFails) {
          req.error = new Error('InvalidStateError');
          req.onerror?.();
          return;
        }
        req.result = database;
        if (stores.size === 0) req.onupgradeneeded?.();
        req.onsuccess?.();
      });
      return req;
    },
  };

  Object.defineProperty(globalThis, 'indexedDB', { configurable: true, writable: true, value: factory });

  const only = () => [...stores.values()][0];
  return {
    mode,
    log,
    /** The stored record under `key`, as it sits "on disk". */
    peek: (key: string) => copy(only()?.get(key)),
    /** Writes a record directly, creating the store the snapshot module uses. */
    seed: (storeName: string, key: string, value: unknown) => {
      if (!stores.has(storeName)) stores.set(storeName, new Map());
      stores.get(storeName)!.set(key, copy(value));
    },
    uninstall: () => { delete (globalThis as { indexedDB?: unknown }).indexedDB; },
  };
}
