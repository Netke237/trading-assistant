'use client';

/*
 * The paper-order screens C, C2 and C3 (MOBILE-P3-PAPER-TRADE T6), one route each:
 * `#/order/<origin>/<id>/<SYM>` (C), `/exit` (C2), `/contract` (C3), `/review` (D, T7).
 * The card is loaded once and kept in memory; what is chosen lives in lib/mobile/orderChoice.ts.
 */
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Text } from '@/components/primitives';
import type { OrderRef } from '@/lib/mobile/phoneOrders';
import { orderResultsHash, type OrderStep } from '@/lib/mobile/router';
import { CardStep } from './CardStep';
import { ContractStep } from './ContractStep';
import { ExitStep } from './ExitStep';
import { ReviewStep } from './ReviewStep';
import { blockReason } from './orderView';
import { useOrderCard } from './useOrderCard';
import styles from './Order.module.css';

function Steps({ order, step }: { order: OrderRef; step: Exclude<OrderStep, 'review'> }) {
  const loaded = useOrderCard(order);
  const blocked = loaded.kind === 'card' ? blockReason(loaded.card) : null;
  return (
    <ScreenFrame title={`${order.symbol} paper order`}>
      {loaded.kind === 'loading' && <Text size={13} tone="dim">Loading…</Text>}
      {(loaded.kind === 'problem' || blocked !== null) && (
        <>
          <a className={styles.back} href={orderResultsHash(order)}>‹ Results</a>
          <div role="status" className={styles.notice}>
            <Text size={13} tone="caution">{loaded.kind === 'problem' ? loaded.text : blocked}</Text>
          </div>
        </>
      )}
      {loaded.kind === 'card' && blocked === null && (
        <>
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
