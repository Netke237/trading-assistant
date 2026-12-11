'use client';

/*
 * The review route, `#/order/.../review` (screen D). A placeholder until MOBILE-P3-PAPER-TRADE T7
 * fills it: it asks the server for nothing. The choices made on C, C2 and C3 are in
 * lib/mobile/orderChoice.ts (`action` is "order" or "track").
 */
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Text } from '@/components/primitives';
import type { OrderRef } from '@/lib/mobile/phoneOrders';
import { orderHash } from '@/lib/mobile/router';
import styles from './Order.module.css';

export function ReviewPlaceholder({ order }: { order: OrderRef }) {
  return (
    <ScreenFrame title="Review paper order">
      <a className={styles.back} href={orderHash(order)}>‹ Back</a>
      <Text size={13} tone="dim">The review screen is not available yet.</Text>
    </ScreenFrame>
  );
}

/** `#/order/status/<recId>`: filled by T7. */
export function StatusPlaceholder() {
  return (
    <ScreenFrame title="Order status">
      <Text size={13} tone="dim">The order status screen is not available yet.</Text>
    </ScreenFrame>
  );
}
