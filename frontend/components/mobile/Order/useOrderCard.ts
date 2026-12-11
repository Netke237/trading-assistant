'use client';

import { useEffect, useState } from 'react';
import { recalledCard, rememberCard } from '@/lib/mobile/orderChoice';
import type { OrderRef } from '@/lib/mobile/phoneOrders';
import { cardSourceOf } from '@/lib/mobile/router';
import { fetchCard, type OptionsCard } from '@/lib/mobile/scanJobs';
import { NOT_ORDERABLE } from './orderView';

export type OrderCard =
  | { kind: 'loading' }
  | { kind: 'problem'; text: string }
  | { kind: 'card'; card: OptionsCard };

const GONE = 'Trade card not available';

/**
 * The options card an order is made from, asked once and kept in memory for the screens that
 * follow. Offline, a card that was not loaded yet cannot be.
 */
export function useOrderCard(order: OrderRef): OrderCard {
  const [state, setState] = useState<OrderCard>(() => {
    const kept = recalledCard(order);
    return kept && kept.mode === 'options' ? { kind: 'card', card: kept.card } : { kind: 'loading' };
  });

  useEffect(() => {
    if (recalledCard(order)) return undefined;
    let cancelled = false;
    void (async () => {
      const got = await fetchCard(cardSourceOf(order));
      if (cancelled) return;
      if (got.status === 'ok' && got.data.mode === 'options') {
        rememberCard(order, got.data);
        setState({ kind: 'card', card: got.data.card });
      } else if (got.status === 'ok') {
        setState({ kind: 'problem', text: NOT_ORDERABLE });
      } else if (got.status === 'offline') {
        setState({ kind: 'problem', text: 'Orders need a connection' });
      } else {
        setState({ kind: 'problem', text: got.status === 'gone' ? got.detail ?? GONE : GONE });
      }
    })();
    return () => { cancelled = true; };
  }, [order]);

  return state;
}
