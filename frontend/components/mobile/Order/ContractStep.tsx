'use client';

/*
 * Screen C3: the card's contract and its alternatives (MOBILE-P3-PAPER-TRADE T6). Choosing
 * another one clears the exit method: the server recalculates the plan, the size and the
 * max loss for it, so none of those is shown here.
 */
import { Data, Text } from '@/components/primitives';
import { chooseContract, useOrderChoice } from '@/lib/mobile/orderChoice';
import type { ContractChoice, OrderRef } from '@/lib/mobile/phoneOrders';
import { orderHash } from '@/lib/mobile/router';
import type { OptionsCard } from '@/lib/mobile/scanJobs';
import { DASH, chosenContract, money, orderableAlternatives } from './orderView';
import { goTo } from './useOrderNav';
import { useOnline } from './useOnline';
import styles from './Order.module.css';

export function ContractStep({ order, card }: { order: OrderRef; card: OptionsCard }) {
  const choice = useOrderChoice(order);
  const online = useOnline();
  const own = chosenContract(card, 'auto');
  const choose = (contract: ContractChoice) => {
    chooseContract(order, contract);
    goTo(orderHash(order));
  };
  return (
    <>
      <a className={styles.back} href={orderHash(order)}>{`‹ ${order.symbol} order`}</a>
      <Text size={14} weight={500}>Change contract</Text>
      <Text size={12} tone="dim">Choosing another recalculates size and max loss, and clears your exit method.</Text>
      {own && (
        <button type="button" className={styles.choice} aria-pressed={choice.contract === 'auto'} disabled={!online}
          onClick={() => choose('auto')}>
          <div className={styles.line}>
            <Data size={13} weight={500}>{own.label}</Data>
            <Text size={12} tone="secondary">{choice.contract === 'auto' ? 'chosen' : 'Card’s contract'}</Text>
          </div>
          <Data size={12}>{`limit ${money(own.limit)} · delta ${own.delta ?? DASH}`}</Data>
        </button>
      )}
      {orderableAlternatives(card).map(({ index, label, alt }) => (
        <button key={index} type="button" className={styles.choice} aria-pressed={choice.contract === index}
          disabled={!online} onClick={() => choose(index)}>
          <div className={styles.line}>
            <Data size={13} weight={500}>{label}</Data>
            <Text size={12} tone="secondary">{choice.contract === index ? 'chosen' : 'Alternative'}</Text>
          </div>
          <Data size={12}>{`mid ${money(alt.mid)} · delta ${alt.delta ?? DASH}`}</Data>
          {alt.reason && <Text size={12} tone="secondary">{alt.reason}</Text>}
        </button>
      ))}
      {!online && <Text size={12} tone="caution">Offline - order controls are off</Text>}
    </>
  );
}
