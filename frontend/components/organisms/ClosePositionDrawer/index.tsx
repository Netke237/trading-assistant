// frontend/components/organisms/ClosePositionDrawer/index.tsx
'use client';

/*
 * ClosePositionDrawer — sell/close UI for one portfolio position.
 * - Partial sells: qty defaults to full, capped at contracts held.
 * - Exit price pre-filled with the live current price, fully editable. With
 *   no live quote (lib/mobile/positionQuote.ts hasQuote: flagged, or the
 *   backend's 0 default) it starts EMPTY and the confirm stays disabled until a
 *   fill is typed (#1038): prefilling the entry price booked exit = entry, a
 *   fake $0 realized P&L. An emptied field, or a negative or unreadable
 *   entry, never confirms either: it is no price, not a $0 fill.
 * - Realized P&L preview updates live.
 * - "Also send to broker" is intentionally DISABLED (coming soon), mirroring
 *   the Step 7 Send-basket-to-broker feature that is wired but not yet live.
 * - Exit reason (PORTFOLIO-EXIT-RECORD): required, pre-selected once on open
 *   from defaultExitReason, always editable.
 */

import { useState } from 'react';
import { Text, Data } from '@/components/primitives';
import type { PortfolioPosition } from '@/types/domain';
import { positionMultiplier } from '@/lib/risk';
import { hasQuote } from '@/lib/mobile/positionQuote';
import { formatMoney, formatSignedPct, readableContract } from '@/lib/portfolioFormat';
import { EXIT_REASONS, exitReasonLabel, defaultExitReason, type ExitReason } from '@/lib/exitReason';
import styles from './ClosePositionDrawer.module.css';

interface Props {
  position: PortfolioPosition;
  /** Global premium stop fraction, for the pre-selected exit reason. */
  premiumStopPct: number;
  onCancel: () => void;
  onConfirm: (opts: { qtyToClose: number; exitPrice: number; exitDate: string; exitReason: ExitReason }) => void;
}

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export function ClosePositionDrawer({ position, premiumStopPct, onCancel, onConfirm }: Props) {
  const held = position.contracts ?? 1;
  // null until the user edits the quantity: a full close stays full.
  const [qtyInput, setQty] = useState<number | null>(null);
  // Decided once on open, like the exit reason: a quote arriving under an open
  // dialog must not overwrite what the user typed. null = no price entered.
  const [quoted] = useState<boolean>(() => hasQuote(position));
  const [exitPrice, setExitPrice] = useState<number | null>(() => (quoted ? position.currentPrice : null));
  const [exitDate, setExitDate] = useState<string>(todayIso());
  // Computed once on open: a sync poll moving the row must not overwrite the
  // pre-selection (or the user's own pick) under an open dialog.
  const [exitReason, setExitReason] = useState<ExitReason>(
    () => defaultExitReason(position, { premiumStopPct, exitDate: todayIso() }),
  );
  // The row can change under an open dialog (a close-404 re-save, a resized
  // qty edit, a sync poll), so the quantity is derived from what is held NOW
  // on every render -- never a stale size beside '(of N)' (open question 54,
  // C1). Untouched, it follows the row (a full close stays a full close); a
  // size the user typed is capped at the held size and never raised.
  const qty = qtyInput == null ? held : Math.min(qtyInput, held);

  // Short *stock* positions profit when price falls — flip the delta's sign for
  // those. Options are never flipped: 'Bearish' on an option position just labels
  // a bought put (this app never writes/sells options to open), which is still a
  // long position that profits when its premium rises, same as a bought call.
  const isShortStock = position.direction === 'Bearish' && position.contract.endsWith('|STOCK');
  // Deriving both dollar and pct from this one signed value keeps them from
  // drifting into a contradictory "+$500 (-3.2%)" display for a profitable short close.
  // No price entered -> no preview: missing is shown as missing, never as $0.
  const realized = (() => {
    if (exitPrice == null) return null;
    const priceDelta = isShortStock ? position.entryPrice - exitPrice : exitPrice - position.entryPrice;
    return {
      dollar: Math.round(priceDelta * positionMultiplier(position) * qty),
      pct: position.entryPrice ? (priceDelta / position.entryPrice) * 100 : 0,
    };
  })();
  const tone = realized == null ? undefined : realized.dollar > 0 ? 'pass' : realized.dollar < 0 ? 'reject' : undefined;

  return (
    <div className={styles.drawer}>
      <div className={styles.header}>
        <span title={position.contract}><Text size={12} weight={400}>Close {position.symbol} {readableContract(position.contract)}</Text></span>
        <button type="button" className={styles.close} onClick={onCancel} aria-label="Cancel close">×</button>
      </div>

      <div className={styles.grid}>
        <label className={styles.field}>
          <Text size={11} tone="secondary">Contracts to sell (of {held})</Text>
          <input
            type="number" min={1} max={held} step={1} className={styles.input}
            value={qty}
            onChange={(e) => setQty(Math.max(1, Math.min(held, Math.round(Number(e.target.value) || 1))))}
            aria-label="Contracts to sell"
          />
        </label>

        <label className={styles.field}>
          <Text size={11} tone="secondary">Exit price (per contract)</Text>
          <input
            type="number" min={0} step={0.05} className={styles.input}
            value={exitPrice ?? ''}
            placeholder={quoted ? undefined : 'Enter fill'}
            onChange={(e) => {
              const typed = Number(e.target.value);
              setExitPrice(e.target.value === '' || !Number.isFinite(typed) || typed < 0 ? null : typed);
            }}
            aria-label="Exit price"
          />
          {quoted
            ? <Text size={10} tone="dim">Pre-filled with the live price — edit to match your broker fill.</Text>
            : <Text size={10} tone="caution">No live quote was available — enter your broker fill price.</Text>}
        </label>

        <label className={styles.field}>
          <Text size={11} tone="secondary">Exit date</Text>
          <input
            type="date" className={styles.input}
            value={exitDate}
            onChange={(e) => setExitDate(e.target.value || todayIso())}
            aria-label="Exit date"
          />
        </label>

        <label className={styles.field}>
          <Text size={11} tone="secondary" weight={400}>Reason</Text>
          <select
            className={styles.input}
            value={exitReason}
            required
            onChange={(e) => setExitReason(e.target.value as ExitReason)}
            aria-label="Exit reason"
          >
            {EXIT_REASONS.map((r) => (
              <option key={r} value={r}>{exitReasonLabel(r)}</option>
            ))}
          </select>
        </label>

        <div className={styles.field}>
          <Text size={11} tone="secondary">Realized P&L</Text>
          <Data size={16} weight={500} tone={tone}>
            {realized == null
              ? '—'
              : <>{formatMoney(realized.dollar, { plus: true })}{'  '}({formatSignedPct(realized.pct, 1)})</>}
          </Data>
        </div>
      </div>

      <label className={styles.brokerStub} title="Coming soon — broker routing is not active yet">
        <input type="checkbox" disabled aria-label="Also send close to broker (coming soon)" />
        <Text size={11} tone="dim">Also send to broker (coming soon)</Text>
      </label>

      <div className={styles.footer}>
        <button type="button" className={styles.btn} onClick={onCancel}>Cancel</button>
        <button
          type="button"
          className={`${styles.btn} ${styles.btnPrimary}`}
          disabled={exitPrice == null}
          onClick={() => { if (exitPrice != null) onConfirm({ qtyToClose: qty, exitPrice, exitDate, exitReason }); }}
        >
          {qty >= held ? 'Close position' : `Sell ${qty} of ${held}`}
        </button>
      </div>
    </div>
  );
}
