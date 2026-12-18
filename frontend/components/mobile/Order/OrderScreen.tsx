'use client';

/*
 * The paper-order screens C, C2 and C3 (MOBILE-P3-PAPER-TRADE T6), one route each:
 * `#/order/<origin>/<id>/<SYM>` (C), `/exit` (C2), `/contract` (C3), `/review` (D, T7).
 * The card is loaded once and kept in memory; what is chosen lives in lib/mobile/orderChoice.ts.
 * The order check (MOBILE-ORDER-BLOCK-REASONS) is asked once the card is there: a blocked
 * card shows the check's box instead of the steps, a card whose own contract is refused but
 * another passes shows it above them. Ready and confirm show the steps.
 */
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Text } from '@/components/primitives';
import type { OrderRef } from '@/lib/mobile/phoneOrders';
import { orderResultsHash, type OrderStep } from '@/lib/mobile/router';
import { CardStep } from './CardStep';
import { ContractStep } from './ContractStep';
import { ExitStep } from './ExitStep';
import { ReviewStep } from './ReviewStep';
import { OrderCheckBox } from './OrderCheckBox';
import { useOrderCard } from './useOrderCard';
import { useOrderCheck } from './useOrderCheck';
import styles from './Order.module.css';

function Steps({ order, step }: { order: OrderRef; step: Exclude<OrderStep, 'review'> }) {
  const loaded = useOrderCard(order);
  const { view, again, online } = useOrderCheck(order, { ask: loaded.kind === 'card', reuse: true });
  const verdict = view.kind === 'answer' ? view.check.state : null;
  const box = <OrderCheckBox order={order} view={view} again={again} online={online} withButton={false} />;
  const back = <a className={styles.back} href={orderResultsHash(order)}>‹ Results</a>;
  return (
    <ScreenFrame title={`${order.symbol} paper order`}>
      {loaded.kind === 'loading' && <Text size={13} tone="dim">Loading…</Text>}
      {loaded.kind === 'problem' && (
        <>
          {back}
          <div role="status" className={styles.notice}>
            <Text size={13} tone="caution">{loaded.text}</Text>
          </div>
        </>
      )}
      {loaded.kind === 'card' && verdict !== 'ready' && verdict !== 'confirm' && verdict !== 'contract' && (
        <>
          {back}
          {box}
        </>
      )}
      {loaded.kind === 'card' && (verdict === 'ready' || verdict === 'confirm' || verdict === 'contract') && (
        <>
          {verdict === 'contract' && box}
          {step === 'card' && <CardStep order={order} card={loaded.card} />}
          {step === 'exit' && <ExitStep order={order} />}
          {step === 'contract' && <ContractStep order={order} card={loaded.card} />}
        </>
      )}
    </ScreenFrame>
  );
}

export function OrderScreen({ order, step }: { order: OrderRef; step: OrderStep }) {
  if (step === 'review') {
    return (
      <ScreenFrame title="Review paper order">
        <ReviewStep order={order} />
      </ScreenFrame>
    );
  }
  return <Steps order={order} step={step} />;
}
