'use client';

/*
 * PortfolioScreen — open positions and a detail sheet, read-only
 * (MOBILE-P1b B6, #764). Units, formats and the stop direction are the desktop
 * Portfolio page's. No P&L is computed here: the numbers are the server's.
 */

import { useState } from 'react';
import { Field, MobileSection, Unavailable } from '@/components/mobile/MobileSection';
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Data, Text, type DataTone } from '@/components/primitives';
import { hasQuote } from '@/lib/mobile/positionQuote';
import { chartHash } from '@/lib/mobile/router';
import { useMobileData } from '@/lib/mobile/useMobileData';
import { formatMoney, formatSignedPct, readableContract } from '@/lib/portfolioFormat';
import { isShortStockPosition } from '@/lib/premiumStop';
import type { PortfolioPosition } from '@/types/domain';
import styles from './PortfolioScreen.module.css';

const DASH = '—';
const NO_QUOTE = 'no quote';

const isStock = (p: PortfolioPosition) => p.contract.endsWith('|STOCK');
const title = (p: PortfolioPosition) => `${p.symbol} ${readableContract(p.contract)}`;

/** A bought put is bearish but not a short; a bearish stock is a short. */
function side(p: PortfolioPosition): string {
  if (isShortStockPosition(p.contract, p.direction)) return 'Bear (short)';
  return p.direction === 'Bullish' ? 'Bull' : 'Bear';
}

function size(p: PortfolioPosition): string {
  const n = p.contracts ?? 1;
  const unit = isStock(p) ? 'share' : 'contract';
  return `${n} ${unit}${n === 1 ? '' : 's'}`;
}

const money = (value: number) => `$${value.toFixed(2)}`;

function SideAndContract({ position }: { position: PortfolioPosition }) {
  return (
    <>
      <Data size={14} weight={500}>{position.symbol}</Data>
      <Text size={12} tone="secondary">{readableContract(position.contract)}</Text>
      <Text size={12} tone={position.direction === 'Bullish' ? 'pass' : 'reject'}>{side(position)}</Text>
    </>
  );
}

/** Size, entry, last, P&L and stop: the same in the row and in the sheet. */
function PositionFields({ position: p }: { position: PortfolioPosition }) {
  const quoted = hasQuote(p);
  const tone: DataTone | undefined = !quoted ? 'caution'
    : p.pnlDollar > 0 ? 'pass' : p.pnlDollar < 0 ? 'reject' : undefined;
  // `stop` is always a price of the underlying stock, never a premium.
  const stop = p.stop == null ? DASH
    : `${money(p.stop)} · exit ${p.direction === 'Bearish' ? 'above' : 'below'}`;
  const premium = isStock(p) ? '' : ' premium';
  return (
    <>
      <Field label="Size" value={size(p)} />
      <Field label={`Entry${premium} (per share)`} value={money(p.entryPrice)} />
      <Field
        label={`Last${premium} (per share)`}
        value={quoted ? money(p.currentPrice) : NO_QUOTE}
        tone={quoted ? undefined : 'caution'}
      />
      <Field
        label="P&L"
        value={quoted ? `${formatMoney(p.pnlDollar, { plus: true })} · ${formatSignedPct(p.pnlPct, 1)}` : NO_QUOTE}
        tone={tone}
      />
      <Field label={isStock(p) ? 'Stop (per share)' : 'Stop (underlying stock)'} value={stop} />
    </>
  );
}

export function PortfolioScreen() {
  const positions = useMobileData('positions');
  const { data } = positions;
  const [openId, setOpenId] = useState<string | null>(null);
  const selected = data?.find((p) => p.recId === openId);

  return (
    <ScreenFrame title="Portfolio">
      <MobileSection title="Open positions" part="positions" result={positions}>
        {!data ? <Unavailable /> : data.length === 0 ? (
          <Text size={13} tone="dim">No open positions</Text>
        ) : data.map((p) => (
          // The button inside is the keyboard's way in; its click lands here too.
          <article key={p.recId} className={styles.row} aria-label={title(p)} onClick={() => setOpenId(p.recId)}>
            <button type="button" className={styles.rowHead} aria-label={`Details for ${title(p)}`}>
              <SideAndContract position={p} />
              <Text size={12} tone="accent">Details</Text>
            </button>
            <PositionFields position={p} />
          </article>
        ))}
      </MobileSection>

      {selected && (
        <div className={styles.backdrop}>
          <div className={styles.sheet} role="dialog" aria-modal="true" aria-label={`${selected.symbol} position`}>
            <MobileSection title={title(selected)} part="positions" result={positions}>
              <div className={styles.sheetHead}><SideAndContract position={selected} /></div>
              <PositionFields position={selected} />
              <Field
                label={isStock(selected) ? 'Structural level (per share)' : 'Structural level (underlying stock)'}
                value={selected.structuralStop == null ? DASH : money(selected.structuralStop)}
              />
              <Field label="Entry date" value={selected.entryDate || DASH} />
              <a className={styles.action} href={chartHash(selected.symbol)}>
                <Text size={14} tone="accent">Open chart</Text>
              </a>
              <button type="button" className={styles.action} onClick={() => setOpenId(null)}>
                <Text size={14}>Back</Text>
              </button>
            </MobileSection>
          </div>
        </div>
      )}
    </ScreenFrame>
  );
}
