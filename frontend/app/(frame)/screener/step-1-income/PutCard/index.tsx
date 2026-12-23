/*
 * Gate 6 (T9 #927): the put to sell, under its Income candidate row. Every number comes from the
 * backend exactly as it rounded it; none is computed here, and a missing value is a dash, never 0.
 * Shows the backend's earnings line (Gate 7, T11 #929; a pill when the report is inside the
 * put's life; no date logic here) and that nothing is sent anywhere.
 */
import { Text } from '@/components/primitives';
import type { IncomePut } from '@/lib/incomeScan';
import styles from './PutCard.module.css';

function finite(v: number | null | undefined): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

const money = (v: number | null | undefined): string => (finite(v) ? v.toFixed(2) : '—');
const pct = (v: number | null | undefined): string => (finite(v) ? `${v.toFixed(2)}%` : '—');

export default function PutCard({ symbol, put, rank, atmIv, earningsStatus, earningsText, nothingSent }: {
  symbol: string;
  put: IncomePut;
  rank: number | null;
  /** The stock's absolute at-the-money IV (the spec's card "IV"), as the backend displays it. */
  atmIv: string | null;
  earningsStatus: string | null;
  earningsText: string | null;
  nothingSent: string;
}) {
  const fill = finite(put.credit_fill_pct) && put.credit_fill_pct > 0
    ? `${put.credit_fill_pct}% from bid to ask`
    : 'bid';
  const collateral = finite(put.collateral)
    ? `$${put.collateral.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
    : '—';
  const contracts = `${put.contracts} contract${put.contracts === 1 ? '' : 's'}`;
  const days = finite(put.dte) ? `${put.dte} days` : '— days';
  const earnings = earningsStatus === 'not_checked' || !earningsStatus ? 'not yet checked' : earningsText ?? '—';
  const earningsCaution = earningsStatus === 'inside' || earningsStatus === 'unknown';
  const perWeek = put.yield_basis === 'per_week' ? ` (${pct(put.yield_per_week_pct)} per week)` : '';
  const notes = (put.labels ?? []).filter((l) => l !== 'not live');
  const lines = [
    `${rank != null ? `#${rank} · ` : ''}Sell the ${put.strike} put, ${put.expiry ?? '—'} (${days})`,
    `Credit ${money(put.credit)} (${fill}) · Yield ${pct(put.yield_pct)}${perWeek} · `
      + `Chance of profit ${pct(put.chance_of_profit_pct)} (approximation: 1 − |delta|)`,
    `If assigned ${money(put.assigned_price)} · Breakeven ${pct(put.breakeven_distance_pct)} below the price · `
      + `Collateral ${collateral} (${contracts})`,
    `Buy back at ${money(put.buy_back_price)} for ${put.profit_take_pct}% profit · `
      + `Open interest ${finite(put.open_interest) ? put.open_interest : '—'} · Spread ${pct(put.spread_pct)}`,
    `IV ${atmIv ?? '—'} (at the money) · Put IV ${pct(put.iv_pct)}`,
  ];
  return (
    <div className={styles.card} data-testid={`income-put-${symbol}`}>
      {lines.map((l) => <div key={l}><Text size={12} tone="secondary">{l}</Text></div>)}
      <div><Text size={12} tone={earningsCaution ? 'caution' : 'secondary'}>{`Earnings: ${earnings}`}</Text></div>
      {earningsStatus === 'inside' && (
        <span className={styles.pill}><Text size={11} tone="caution">earnings before expiry</Text></span>
      )}
      {notes.map((n) => <div key={n}><Text size={11} tone="dim">{n}</Text></div>)}
      {!put.quote_live && (
        <span className={styles.pill}><Text size={11} tone="caution">not live</Text></span>
      )}
      <div><Text size={11} tone="dim">{nothingSent}</Text></div>
    </div>
  );
}
