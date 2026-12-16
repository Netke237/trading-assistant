'use client';

/*
 * Screen E: the status of one phone order (MOBILE-P3-PAPER-TRADE T7), `#/order/status/<recId>`.
 * It asks the server (GET) when it opens and, only while the order is "still sending", every 5 s
 * while the page is visible, and stops at any other status. It never offers to send again.
 *
 * "Cancel order" (no passkey: it only removes risk) is offered while the order is working. An order
 * that ended unfilled (cancelled, expired, rejected) has its Portfolio row put right by one reconcile
 * call, made automatically once per visit; the server's answer is shown. Offline nothing is called.
 */
import { useEffect, useRef, useState } from 'react';
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Text } from '@/components/primitives';
import {
  cancelOrder, fetchOrderStatus, reconcileOrder, type OrderReply, type OrderStatus,
} from '@/lib/mobile/phoneOrders';
import { orderListHash } from '@/lib/mobile/router';
import { recalledConfirmed } from './confirmNote';
import { money, pipeLabel } from './orderView';
import { goTo } from './useOrderNav';
import { useOnline } from './useOnline';
import styles from './Order.module.css';

const POLL_MS = 5_000;
const UNFILLED_END = ['canceled', 'expired', 'rejected'];
const CANCELLABLE = ['working', 'partially_filled'];

type Tone = 'pass' | 'caution' | 'reject' | 'dim' | 'secondary';
const WORDS: Record<string, { head: string; text: string; tone: Tone }> = {
  sending: { head: 'Still sending', text: 'The order is being sent. Do not send it again. This screen checks every few seconds.', tone: 'caution' },
  working: { head: 'Working', text: 'The broker has the order. It is not filled yet.', tone: 'pass' },
  partially_filled: { head: 'Partly filled', text: 'Part of the order is filled. The rest is still open.', tone: 'pass' },
  filled: { head: 'Filled', text: 'The order is completely filled.', tone: 'pass' },
  canceled: { head: 'Cancelled', text: 'The order was cancelled.', tone: 'secondary' },
  expired: { head: 'Expired', text: 'The order expired before it filled.', tone: 'secondary' },
  rejected: { head: 'Rejected by the broker', text: 'The broker did not accept the order.', tone: 'reject' },
  not_sent: { head: 'Not sent', text: 'No order was sent.', tone: 'caution' },
  unknown: {
    head: 'Order status unknown - check your broker before sending again',
    text: 'The phone cannot tell whether the order went out. It offers no resend.', tone: 'reject',
  },
  tracked: { head: 'Tracked in Portfolio', text: 'No order was sent. This is tracked in Portfolio only.', tone: 'pass' },
  unreadable: { head: 'Status could not be read', text: 'The broker did not answer. Check again in a moment.', tone: 'caution' },
  cancel_requested: { head: 'Cancel requested', text: 'The broker was asked to cancel. Check again shortly.', tone: 'caution' },
};

const BOOKS_TEXT: Record<string, string> = {
  unchanged: 'Portfolio unchanged.', removed: 'Portfolio row removed.', reduced: 'Portfolio row reduced to what filled.',
  released: 'Portfolio row removed and the daily count released.', left_alone: 'Portfolio row left alone (it was changed on the PC).',
};

function problemText(reply: OrderReply<OrderStatus>, did: string): string | null {
  switch (reply.status) {
    case 'ok': return null;
    case 'refused': return reply.detail ?? `Could not ${did}.`;
    case 'offline': return `No connection. Could not ${did}.`;
    case 'unavailable': return `Could not ${did}: the server answered in a way this app cannot read.`;
  }
}

const orderLine = (s: OrderStatus): string => {
  const size = s.quantity === null ? '' : `${s.quantity} ${s.quantity === 1 ? 'contract' : 'contracts'}`;
  const price = s.order_type === 'MKT' ? 'market' : s.limit_price === null ? '' : `limit ${money(s.limit_price)}`;
  return [size, price].filter(Boolean).join(', ');
};

export function StatusScreen({ recId }: { recId: string }) {
  const online = useOnline();
  const [status, setStatus] = useState<OrderStatus | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [books, setBooks] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const mounted = useRef(true);
  const loading = useRef(false);
  const reconciled = useRef(false);
  const cancelling = useRef(false);
  const name = status?.status ?? null;

  const load = async () => {
    if (loading.current) return;
    loading.current = true;
    const reply = await fetchOrderStatus(recId);
    loading.current = false;
    if (!mounted.current) return;
    if (reply.status === 'ok') {
      setStatus(reply.data);
      setProblem(null);
    } else {
      setProblem(problemText(reply, 'read the status'));
    }
  };

  useEffect(() => {
    mounted.current = true;
    void load();
    return () => { mounted.current = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recId]);

  // Only "still sending" is asked again by itself, and only while the page is visible.
  useEffect(() => {
    if (name !== 'sending') return undefined;
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') void load();
    }, POLL_MS);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [name, recId]);

  const showBooks = (data: OrderStatus) => {
    if (data.books === undefined) return;
    setBooks(data.message ?? BOOKS_TEXT[data.books] ?? null);
    if (UNFILLED_END.includes(data.status)) reconciled.current = true;
  };

  // An order that ended unfilled: put the Portfolio row right, once per visit.
  useEffect(() => {
    if (name === null || !UNFILLED_END.includes(name) || reconciled.current || !online) return;
    reconciled.current = true;
    void (async () => {
      const reply = await reconcileOrder(recId);
      if (!mounted.current) return;
      if (reply.status === 'ok') showBooks(reply.data);
      else setBooks(problemText(reply, 'update the Portfolio') ?? null);
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [name, online, recId]);

  const cancel = async () => {
    if (cancelling.current || !online) return;
    cancelling.current = true;
    setBusy(true);
    setNote(null);
    const reply = await cancelOrder(recId);
    cancelling.current = false;
    if (!mounted.current) return;
    if (reply.status === 'ok') {
      setStatus(reply.data);
      showBooks(reply.data);
    } else {
      setNote(problemText(reply, 'cancel the order'));
      await load();
    }
    if (mounted.current) setBusy(false);
  };

  const words = name === null ? null : WORDS[name] ?? { head: name, text: 'The server sent a status this app does not know.', tone: 'dim' as Tone };
  const confirmed = recalledConfirmed(recId);
  const reason = confirmed && confirmed.result !== 'sent' ? confirmed.reason : null;
  const filled = status?.filled_quantity ?? 0;

  return (
    <ScreenFrame title="Order status">
      <a className={styles.back} href={orderListHash()}>‹ My phone orders</a>
      {!online && <Text size={12} tone="caution">Offline - order controls are off</Text>}
      {name === null && problem === null && <Text size={13} tone="dim">Loading…</Text>}
      {status && words && (
        <div role="status" className={styles.box}>
          <Text size={14} weight={500} tone={words.tone}>{words.head}</Text>
          <Text size={12} tone="secondary">{words.text}</Text>
          {status.contract && <Text size={13}>{pipeLabel(status.contract)}</Text>}
          {orderLine(status) && <Text size={12} tone="secondary">{orderLine(status)}</Text>}
          {filled > 0 && (
            <Text size={12} tone="secondary">
              {`${filled} of ${status.quantity ?? '?'} filled${status.avg_fill_price === null ? '' : ` at ${money(status.avg_fill_price)}`}`}
            </Text>
          )}
          {reason && <Text size={12} tone="caution">{reason}</Text>}
        </div>
      )}
      {problem && <div role="alert" className={styles.notice}><Text size={13} tone="caution">{problem}</Text></div>}
      {note && <div role="alert" className={styles.notice}><Text size={13} tone="caution">{note}</Text></div>}
      {books && <div className={styles.notice}><Text size={13}>{books}</Text></div>}
      <div className={styles.actions}>
        {name !== null && CANCELLABLE.includes(name) && (
          <button type="button" className={styles.secondary} disabled={!online || busy} onClick={() => { void cancel(); }}>
            Cancel order
          </button>
        )}
        {(name === null || name === 'cancel_requested' || name === 'unreadable') && (name !== null || problem !== null) && (
          <button type="button" className={styles.secondary} disabled={busy} onClick={() => { void load(); }}>Check again</button>
        )}
        <button type="button" className={styles.main} onClick={() => goTo('#/scan')}>Done</button>
      </div>
    </ScreenFrame>
  );
}
