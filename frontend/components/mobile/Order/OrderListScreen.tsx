'use client';

/*
 * "My phone orders" (MOBILE-P3-PAPER-TRADE T7), `#/order/list`: the orders sent from this phone in the
 * last 7 days, newest first as the server ordered them. A read only: each row opens its status screen.
 */
import { useEffect, useRef, useState } from 'react';
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Text } from '@/components/primitives';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { fetchOrders, type OrderListRow, type OrderReply } from '@/lib/mobile/phoneOrders';
import { orderStatusHash } from '@/lib/mobile/router';
import { money } from './orderView';
import styles from './Order.module.css';

const line = (o: OrderListRow): string => (
  `${o.quantity} × ${o.order_type === 'MKT' ? 'market' : `limit ${money(o.limit_price)}`}`);

export function OrderListScreen() {
  const [reply, setReply] = useState<OrderReply<OrderListRow[]> | null>(null);
  const mounted = useRef(true);
  const load = async () => {
    setReply(null);
    const got = await fetchOrders();
    if (mounted.current) setReply(got);
  };
  useEffect(() => {
    mounted.current = true;
    void load();
    return () => { mounted.current = false; };
  }, []);

  return (
    <ScreenFrame title="My phone orders">
      <a className={styles.back} href="#/scan">‹ Scan</a>
      {reply === null && <Text size={13} tone="dim">Loading…</Text>}
      {reply && reply.status !== 'ok' && (
        <>
          <Text size={13} tone="caution">
            {reply.status === 'offline' ? 'Orders need a connection' : 'Orders unavailable'}
          </Text>
          <button type="button" className={styles.secondary} onClick={() => { void load(); }}>Check again</button>
        </>
      )}
      {reply?.status === 'ok' && reply.data.length === 0 && (
        <Text size={13} tone="dim">No phone orders in the last 7 days.</Text>
      )}
      {reply?.status === 'ok' && reply.data.map((o) => (
        <a key={o.rec_id} className={styles.pick} href={orderStatusHash(o.rec_id)} aria-label={`Open status of ${o.label}`}>
          <Text size={13} weight={500}>{o.label}</Text>
          <Text size={12} tone="secondary">{line(o)}</Text>
          <Text size={12} tone="dim">{formatLocalTime(Date.parse(o.created_at))}</Text>
        </a>
      ))}
    </ScreenFrame>
  );
}
