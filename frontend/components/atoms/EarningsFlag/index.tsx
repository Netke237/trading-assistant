/*
 * EarningsFlag -- EARNINGS-HOLD-TIERS warning on Steps 4 and 6. A flag only:
 * it changes no score, status or order. Zone, day count and title come from
 * `earningsGateFor` with the same inputs Step 7 uses, never from the card's
 * frozen scan-day fields alone (the scan result is persisted).
 */

import { useScanStore } from '@/lib/scanStore';
import { earningsGateFor, scanVetoDays, scanHoldCautionDays } from '@/lib/earningsGate';
import type { TradeCardData } from '@/types/domain';
import styles from './EarningsFlag.module.css';

export function EarningsFlag({ card }: { card: TradeCardData | undefined }) {
  const scanTimestamp = useScanStore((s) => s.scanResult?.timestamp);
  const eventWindow = useScanStore((s) => s.scanResult?.event_window);
  const context = useScanStore((s) => s.context);
  const gate = earningsGateFor(card, scanTimestamp, {
    rejectDays: eventWindow?.reject_days,
    vetoDays: scanVetoDays(eventWindow, context),
    holdCautionDays: scanHoldCautionDays(eventWindow, context),
  });
  if (gate.zone === 'none') return null;
  return (
    <span
      className={`${styles.flag} ${gate.zone === 'red' ? styles.red : styles.yellow}`}
      title={gate.reason ?? undefined}
      aria-label={gate.reason ?? undefined}
      role="img"
      data-earnings-flag
      data-zone={gate.zone}
      data-days={gate.daysNow ?? ''}
    >
      ERN
      {/* Beside a nearer non-earnings date, say when earnings actually are. */}
      {card?.nextEventLabel && card.nextEventLabel !== 'Earnings' && gate.daysNow != null ? ` ${gate.daysNow}d` : ''}
    </span>
  );
}
