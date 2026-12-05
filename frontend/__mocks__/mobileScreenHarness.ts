/**
 * Drives the phone screens through the real data layer (MOBILE-P1b B5, #763):
 * fake clock, fake IndexedDB, and a `fetch` the test answers part by part.
 */
import { act, cleanup, screen } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '@/lib/mobile/lockState';
import { fetchPart, resetMobileData } from '@/lib/mobile/mobileData';
import type { PartName } from '@/lib/mobile/mobileParts';
import { installFakeIndexedDB } from './fakeIndexedDB';
import { API, installDataServer, wire } from './mobileDataFakes';

export const T0 = new Date(2026, 11, 2, 10, 0, 0).getTime();

export function installScreenHarness() {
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
    resetMobileData();
    db.uninstall();
    setApiBase(null);
    jest.useRealTimers();
  });

  const flush = () => act(async () => {
    for (let i = 0; i < 50; i += 1) await Promise.resolve();
  });
  const request = (name: PartName) => {
    void fetchPart(name);
    return server.requests[server.requests.length - 1];
  };

  return {
    server: () => server,
    async succeed(name: PartName, body: unknown = wire[name]) {
      await act(async () => { request(name).answer(body); });
      await flush();
      await act(async () => { await jest.advanceTimersByTimeAsync(1); }); // a later start next time
    },
    async fail(name: PartName) {
      await act(async () => { request(name).fail(); });
      await flush();
    },
    advance: (ms: number) => act(async () => { await jest.advanceTimersByTimeAsync(ms); }),
  };
}

/** The section with this heading. */
export const section = (name: string) => screen.getByRole('region', { name });
