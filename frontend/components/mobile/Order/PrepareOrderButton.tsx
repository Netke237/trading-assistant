'use client';

import type { OrderRef } from '@/lib/mobile/phoneOrders';
import { orderHash } from '@/lib/mobile/router';
import { goTo } from './useOrderNav';
import { useOnline } from './useOnline';
import styles from './Order.module.css';

/** On a bullish options card: opens screen C. It sends nothing itself, and is off while offline. */
export function PrepareOrderButton({ order }: { order: OrderRef }) {
  const online = useOnline();
  return (
    <button type="button" className={styles.main} disabled={!online} onClick={() => goTo(orderHash(order))}>
      Prepare paper order
    </button>
  );
}
