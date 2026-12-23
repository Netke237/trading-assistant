import { Data, Text, type DataTone, type TextTone } from '@/components/primitives';
import type { OrderHint, ScanCandidate } from '@/lib/mobile/scanJobs';
import styles from './ScanJobs.module.css';

const DASH = '—';

/** A stored number, as it is stored. */
const show = (value: number | string | null | undefined): string => (value === null || value === undefined ? DASH : `${value}`);

const TONE: Record<string, DataTone> = { PASS: 'pass', CAUTION: 'caution', REJECT: 'reject' };

function Field({ label, value, tone }: { label: string; value: string; tone?: DataTone }) {
  return (
    <div className={styles.field}>
      <Text size={13} tone="secondary" className={styles.fieldLabel}>{label}</Text>
      <Data size={13} weight={500} tone={tone} className={styles.value}>{value}</Data>
    </div>
  );
}

/** The phone's own line when the server sent no usable hint. */
const NO_HINT = 'Order: open the card for the live check';
const HINT_TONE: Record<OrderHint['state'], TextTone> = {
  blocked: 'reject', confirm: 'caution', open_card: 'secondary', not_phone: 'secondary',
};

/** The server's hint, only when its state is known and its text is a string. */
function usableHint(hint: unknown): OrderHint | null {
  if (typeof hint !== 'object' || hint === null) return null;
  const { state, text } = hint as Partial<OrderHint>;
  return typeof text === 'string' && typeof state === 'string' && Object.hasOwn(HINT_TONE, state)
    ? (hint as OrderHint) : null;
}

function eventText(card: ScanCandidate): string {
  if (card.event_days === null && card.event_label === null) return DASH;
  return [card.event_label, card.event_days === null ? null : `${card.event_days} d`].filter(Boolean).join(' in ');
}

/**
 * One scan candidate. It prints the fields the server stored and works nothing
 * out; a field the scan did not store is a dash. The status is always shown.
 * `cardHref` is the read-only trade card of this candidate; without it no link
 * is shown (a candidate with no usable symbol has none). The "Order: ..." line
 * prints the server's `order_hint` text as sent (stored data only, never
 * "ready"); without a usable hint it says to open the card for the live check.
 */
export function CandidateCard({ card, cardHref = null }: { card: ScanCandidate; cardHref?: string | null }) {
  const status = card.status ?? DASH;
  const tone = TONE[status];
  const box = tone ? `${styles.status} ${styles[`status${status}` as 'statusPASS']}` : styles.status;
  const hint = usableHint(card.order_hint);
  return (
    <article className={styles.card} aria-label={card.symbol}>
      <div className={styles.head}>
        <Data size={14} weight={500}>{card.symbol}</Data>
        <span className={box}><Data size={13} weight={500} tone={tone ?? 'dim'}>{status}</Data></span>
      </div>
      <Field label="Price" value={card.price === null ? DASH : card.price.toFixed(2)} />
      <Field label="Score" value={show(card.score)} />
      <Field label="Regime fit" value={show(card.regime_alignment)} />
      <Field label="IV rank" value={show(card.iv_rank)} />
      <Field label="Event" value={eventText(card)} />
      {card.event_veto === true && <Text size={12} tone="reject">Event veto</Text>}
      <Field label="Reward/risk" value={show(card.reward_risk)} />
      <Text size={12} tone={hint ? HINT_TONE[hint.state] : 'secondary'}>{hint ? `Order: ${hint.text}` : NO_HINT}</Text>
      {cardHref !== null && (
        <a className={styles.link} href={cardHref} aria-label={`Open trade card for ${card.symbol}`}>Open trade card</a>
      )}
    </article>
  );
}
