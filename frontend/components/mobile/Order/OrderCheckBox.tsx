'use client';

/*
 * The "Paper order" box (MOBILE-ORDER-BLOCK-REASONS): whether the card can be ordered now
 * and why not. Every reason, fix, warning and the "later" line are the server's words,
 * printed as sent (the phone keeps no reason sentence of its own; a static test pins it).
 * On the trade card it carries the Prepare button; on the order screens it stands in
 * for the steps (blocked) or above them (another contract).
 * When the passing contract needs the REJECT OK, the box asks for it first: the way on
 * (Prepare, or the contract link) shows only once it is ticked, and the tick is kept in
 * the card's in-memory order choice so the review's first preview sends it.
 */
import type { ReactNode } from 'react';
import { Text } from '@/components/primitives';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { setConfirmReject, useOrderChoice } from '@/lib/mobile/orderChoice';
import type { OrderRef } from '@/lib/mobile/phoneOrders';
import { orderHash } from '@/lib/mobile/router';
import { PrepareOrderButton } from './PrepareOrderButton';
import type { CheckView } from './useOrderCheck';
import styles from './Order.module.css';

/** The phone's own lines: none of them is a gate's reason. */
export const STOCK_LINE = 'Stock orders are not placed from the phone.';
const OFFLINE_LINE = 'The order check needs a connection.';

function Frame({ tone, children }: { tone?: 'reject'; children: ReactNode }) {
  return (
    <section aria-label="Paper order" className={tone === 'reject' ? `${styles.check} ${styles.checkBlocked}` : styles.check}>
      <Text size={14} weight={500}>Paper order</Text>
      {children}
    </section>
  );
}

/** A stock card: nothing is asked. */
export function StockOrderBox() {
  return <Frame><Text size={13} tone="dim">{STOCK_LINE}</Text></Frame>;
}

interface Props {
  order: OrderRef;
  view: CheckView;
  again: () => void;
  online: boolean;
  /** The trade card shows the Prepare button; the order screens already are the steps. */
  withButton: boolean;
}

export function OrderCheckBox({ order, view, again, online, withButton }: Props) {
  const { confirmReject } = useOrderChoice(order);
  const checkAgain = (
    <button type="button" className={styles.secondary} disabled={!online} onClick={() => { void again(); }}>
      Check again
    </button>
  );
  if (view.kind === 'loading') return <Frame><Text size={13} tone="dim">Checking…</Text></Frame>;
  if (view.kind === 'offline') {
    return <Frame><Text size={13} tone="caution">{OFFLINE_LINE}</Text>{checkAgain}</Frame>;
  }
  if (view.kind === 'failed') {
    return (
      <Frame>
        <Text size={13} tone="caution">Could not check.</Text>
        {view.detail !== null && <Text size={12} tone="dim">{view.detail}</Text>}
        {checkAgain}
      </Frame>
    );
  }

  const { check } = view;
  const at = Date.parse(check.checked_at);
  const checkedLine = !Number.isNaN(at) && <Text size={12} tone="dim">{`Checked ${formatLocalTime(at)}`}</Text>;
  const footer = (
    <>
      {check.warnings.map((w) => <Text key={w} size={12} tone="caution">{w}</Text>)}
      {checkedLine}
      <Text size={12} tone="dim">{check.later}</Text>
    </>
  );
  const reasons = check.reasons.map((r, i) => (
    <div key={`${r.code}-${i}`} className={styles.reason}>
      <Text size={13} tone={check.state === 'blocked' ? 'reject' : 'caution'}>
        {check.state === 'contract' && i === 0 ? `The card's own contract: ${r.message}` : r.message}
      </Text>
      <Text size={12} tone="dim">{r.fix}</Text>
    </div>
  ));

  const askOk = check.needs_ok && (check.state === 'confirm' || check.state === 'contract');
  const okGiven = !askOk || confirmReject;
  const rejectOk = askOk && (
    <label className={styles.toggle}>
      <input type="checkbox" checked={confirmReject} onChange={(e) => setConfirmReject(order, e.target.checked)} />
      <Text size={13}>The scan rated this REJECT. I want to order it anyway.</Text>
    </label>
  );

  if (check.state === 'blocked') {
    return (
      <Frame tone="reject">
        {reasons}
        {check.alternatives_tried.length > 0 && (
          <div className={styles.reason}>
            <Text size={12} tone="secondary">Other contracts on this card:</Text>
            {check.alternatives_tried.map((a) => (
              <Text key={a.index} size={12} tone="dim">{a.message}</Text>
            ))}
          </div>
        )}
        {checkedLine}
        {checkAgain}
      </Frame>
    );
  }
  if (check.state === 'contract') {
    return (
      <Frame>
        {reasons}
        <Text size={13}>Another contract on this card passed the same checks.</Text>
        {rejectOk}
        {okGiven && <a className={styles.change} href={orderHash(order, 'contract')}>Choose another contract</a>}
        {footer}
        {checkAgain}
      </Frame>
    );
  }
  return (
    <Frame>
      {reasons}
      {rejectOk}
      {withButton && okGiven && <PrepareOrderButton order={order} />}
      {footer}
      {checkAgain}
    </Frame>
  );
}
