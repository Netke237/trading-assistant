'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { recalledCheck, rememberCheck } from '@/lib/mobile/orderChoice';
import { fetchOrderCheck, type OrderCheck, type OrderRef } from '@/lib/mobile/phoneOrders';
import { useOnline } from './useOnline';

export type CheckView =
  | { kind: 'loading' }
  | { kind: 'offline' }
  /** No usable answer. `detail` is the server's own text, when it sent one. */
  | { kind: 'failed'; detail: string | null }
  | { kind: 'answer'; check: OrderCheck };

/**
 * The order check of one card (MOBILE-ORDER-BLOCK-REASONS): asked once when `ask` turns
 * on and again on `again()`, never polled. Offline nothing is asked. With `reuse` an
 * answer already kept for the card (the order screens) is used instead of asking.
 */
export function useOrderCheck(order: OrderRef | null, { ask, reuse }: { ask: boolean; reuse: boolean }) {
  const online = useOnline();
  const [view, setView] = useState<CheckView>(() => {
    const kept = order && reuse ? recalledCheck(order) : null;
    return kept ? { kind: 'answer', check: kept } : { kind: 'loading' };
  });
  const asked = useRef(false);
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => { live.current = false; };
  }, []);

  const run = useCallback(async () => {
    if (!order) return;
    if (!online) {
      setView({ kind: 'offline' });
      return;
    }
    setView({ kind: 'loading' });
    const got = await fetchOrderCheck(order);
    if (!live.current) return;
    if (got.status === 'ok') {
      rememberCheck(order, got.data);
      setView({ kind: 'answer', check: got.data });
    } else {
      setView({ kind: 'failed', detail: got.status === 'refused' ? got.detail : null });
    }
  }, [order, online]);

  useEffect(() => {
    if (!ask || !order || asked.current) return;
    asked.current = true;
    if (reuse && recalledCheck(order)) return;
    if (!online) {
      setView({ kind: 'offline' });
      return;
    }
    void run();
  }, [ask, order, reuse, online, run]);

  return { view, again: run, online };
}
