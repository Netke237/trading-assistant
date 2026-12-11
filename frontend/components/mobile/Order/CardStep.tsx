'use client';

/*
 * Screen C: one card, ready to prepare as a paper order (MOBILE-P3-PAPER-TRADE T6).
 * It prints what the stored card carries. Quantity and max loss (and, for another
 * contract, the limit and the stop) come from the server's preview, so they read
 * "set on review" here: no money value is worked out on the phone. Nothing is sent
 * from this screen; "Place paper order" and "Track only" open the review.
 */
import { STATUS_TONE } from '@/components/mobile/ScanJobs/CardFields';
import { Data, Text } from '@/components/primitives';
import { setAction, setOrderType, useOrderChoice, usablePick } from '@/lib/mobile/orderChoice';
import type { OrderRef } from '@/lib/mobile/phoneOrders';
import { cardHash, cardSourceOf, orderHash, orderResultsHash } from '@/lib/mobile/router';
import type { OptionsCard } from '@/lib/mobile/scanJobs';
import {
  DASH, METHOD_LABEL, REVIEW_LATER, RUN_AGAIN, chosenContract, money, rowPrice,
} from './orderView';
import { goTo } from './useOrderNav';
import { useOnline } from './useOnline';
import styles from './Order.module.css';

function Cell({ label, value }: { label: string; value: string }) {
  return (
    <div className={styles.cell}>
      <Text size={12} tone="dim">{label}</Text>
      <Data size={14} weight={500}>{value}</Data>
    </div>
  );
}

type Tone = 'pass' | 'caution' | 'reject' | 'dim';
interface Check { tone: Tone; text: string }

/** The event checks the stored card carries. The server checks earnings again at every step. */
function eventChecks(card: OptionsCard): Check[] {
  const checks: Check[] = [];
  if (card.earningsVeto === true) {
    checks.push({ tone: 'reject', text: card.earningsReason ?? 'Earnings inside the reject window' });
  } else if (card.earningsHold === true) {
    checks.push({ tone: 'caution', text: card.earningsReason ?? 'You will hold through earnings' });
  }
  if (card.earningsUnknown === true) checks.push({ tone: 'caution', text: 'Earnings date unknown' });
  if (checks.length === 0) {
    checks.push(card.earningsVeto === false
      ? { tone: 'pass', text: 'No earnings flag at scan time' }
      : { tone: 'dim', text: 'Earnings check not stored' });
  }
  if (card.nextEventLabel !== null && card.nextEventDays !== null) {
    checks.push({ tone: 'dim', text: `${card.nextEventLabel} in ${card.nextEventDays}d` });
  }
  if (card.finalStatus === 'REJECT') checks.push({ tone: 'reject', text: 'The scan rated this REJECT' });
  return checks;
}

export function CardStep({ order, card }: { order: OrderRef; card: OptionsCard }) {
  const choice = useOrderChoice(order);
  const online = useOnline();
  const contract = chosenContract(card, choice.contract);
  const pick = usablePick(choice);
  const result = pick ? choice.results[pick.exitMethod] : undefined;
  const row = result && pick && pick.row !== null ? result.rows.find((r) => r.row === pick.row) : undefined;
  const status = card.finalStatus;

  const back = <a className={styles.back} href={orderResultsHash(order)}>‹ Results</a>;
  if (contract === null) {
    return (
      <>
        {back}
        <div role="status" className={styles.notice}>
          <Text size={13} tone="caution">{RUN_AGAIN}</Text>
          <Text size={12} tone="dim">This scan did not store the contract. A new scan does.</Text>
        </div>
      </>
    );
  }

  const market = choice.orderType === 'MKT';
  const review = (action: 'order' | 'track') => {
    setAction(order, action);
    goTo(orderHash(order, 'review'));
  };
  const limit = market ? 'Market' : contract.onCard ? money(contract.limit) : REVIEW_LATER;

  return (
    <>
      <div className={styles.head}>
        {back}
        <Data size={13} weight={500} tone={status ? STATUS_TONE[status] ?? 'dim' : 'dim'}>
          {`${status ?? DASH} ${card.stockScore ?? ''}`.trim()}
        </Data>
      </div>
      <div className={styles.contract}>
        <Data size={14} weight={500}>{`${contract.label}${contract.dte === null ? '' : ` · ${contract.dte} DTE`}`}</Data>
        <a className={styles.change} href={orderHash(order, 'contract')}>Change contract</a>
      </div>
      <Text size={12} tone="secondary">
        {`Delta ${contract.delta ?? DASH} · IV rank ${contract.ivRank ?? DASH}`}
      </Text>
      <div className={`${styles.box} ${styles.figures}`}>
        <Cell label="Limit" value={limit} />
        <Cell label="Stock stop" value={contract.onCard ? money(contract.stockStop) : REVIEW_LATER} />
        <Cell label="Quantity" value={REVIEW_LATER} />
        <Cell label="Max loss" value={REVIEW_LATER} />
      </div>
      <div className={styles.box}>
        {eventChecks(card).map((c) => (
          <Text key={c.text} size={12} tone={c.tone}>{c.text}</Text>
        ))}
      </div>
      <a className={styles.row} href={orderHash(order, 'exit')}>
        <Text size={13}>
          {pick && result
            ? `Exit: ${METHOD_LABEL[pick.exitMethod]}${row ? ` · ${row.label} ${rowPrice(row)}` : ''}`
            : 'Exit method: not chosen'}
        </Text>
        <Text size={13} tone="dim">›</Text>
      </a>
      <label className={styles.toggle}>
        <input type="checkbox" checked={market} disabled={!online}
          onChange={(e) => setOrderType(order, e.target.checked ? 'MKT' : 'LMT')} />
        <Text size={13}>Market order (no price limit)</Text>
      </label>
      <a className={styles.row} href={cardHash(cardSourceOf(order))}>
        <Text size={13}>Details</Text>
        <Text size={13} tone="dim">›</Text>
      </a>
      <div className={styles.actions}>
        {!online && <Text size={12} tone="caution">Offline - order controls are off</Text>}
        <button type="button" className={styles.main} disabled={!online || pick === null} onClick={() => review('order')}>
          {pick ? 'Place paper order' : 'Choose an exit method first'}
        </button>
        <button type="button" className={styles.secondary} disabled={!online || pick === null}
          onClick={() => review('track')}>
          Track only (no order)
        </button>
      </div>
    </>
  );
}
