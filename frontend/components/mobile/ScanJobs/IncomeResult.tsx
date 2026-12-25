/*
 * IncomeResult — the result of one Income scan run (MOBILE-INCOME, #1074), in
 * place of the candidate cards. Read-only: no order control and no link. Every
 * number is printed as the backend rounded it, nothing is worked out on the
 * phone, and a missing value is a dash, never a zero.
 */

import { Data, Text } from '@/components/primitives';
import type { IncomeCandidate, IncomePut, IncomeScanResult } from '@/lib/incomeScan';
import type { ScanJobDetail } from '@/lib/mobile/scanJobs';
import { DASH, Field, show } from './CardFields';
import { RESULT_UNAVAILABLE, resultUnavailable } from './jobText';
import styles from './ScanJobs.module.css';

const VERDICT: Record<IncomeScanResult['market_safety']['verdict'], string> = {
  safe: 'Market safe', unsafe: 'Market unsafe: scan stopped', not_checked: 'Market safety not checked',
};

const pct = (value: number | null | undefined): string => (
  value === null || value === undefined ? DASH : `${value}%`);

function Put({ put }: { put: IncomePut }) {
  const perWeek = put.yield_basis === 'per_week' ? ` · ${pct(put.yield_per_week_pct)} per week` : '';
  return (
    <>
      <Field label="Strike" value={show(put.strike)} />
      <Field label="Expiry" value={show(put.expiry)} />
      <Field label="DTE" value={put.dte === null || put.dte === undefined ? DASH : `${put.dte} days`} />
      <Field label="Delta" value={show(put.delta)} />
      <Field label="Credit" value={show(put.credit)} />
      <Field label="Yield" value={`${pct(put.yield_pct)}${perWeek}`} />
      <Field label="Chance of profit" value={pct(put.chance_of_profit_pct)} />
      <Field label="Assigned price" value={show(put.assigned_price)} />
      <Field label="Collateral" value={show(put.collateral)} />
      <Field label="Contracts" value={show(put.contracts)} />
      <Text size={13} weight={500}>{`Buy back at ${show(put.buy_back_price)} (${pct(put.profit_take_pct)} profit)`}</Text>
      {!put.quote_live && (
        <Text size={12} tone="caution">{`Quote not live: ${put.quote_state?.replace(/_/g, ' ') ?? DASH}`}</Text>
      )}
    </>
  );
}

function Candidate({ candidate }: { candidate: IncomeCandidate }) {
  return (
    <article className={styles.card} aria-label={candidate.symbol}>
      <div className={styles.head}>
        <Data size={14} weight={500}>{candidate.symbol}</Data>
        {candidate.mapped_from && <Text size={12} tone="secondary">{`mapped from ${candidate.mapped_from}`}</Text>}
      </div>
      {candidate.put ? <Put put={candidate.put} /> : <Text size={12} tone="dim">{candidate.put_note ?? DASH}</Text>}
      {candidate.earnings_text && <Text size={12} tone="secondary">{candidate.earnings_text}</Text>}
    </article>
  );
}

function Stocks({ title, rows }: { title: string; rows: Array<{ symbol: string; reason: string; gate?: string }> }) {
  if (rows.length === 0) return null;
  return (
    <section aria-label={title} className={styles.card}>
      <Text size={14} weight={500}>{title}</Text>
      {rows.map((row) => (
        <div key={`${row.symbol}-${row.gate ?? ''}`} className={styles.run}>
          <div className={styles.runHead}>
            <Data size={13} weight={500}>{row.symbol}</Data>
            {row.gate && <Text size={12} tone="dim">{row.gate}</Text>}
          </div>
          <Text size={12} tone="secondary">{row.reason}</Text>
        </div>
      ))}
    </section>
  );
}

export function IncomeResult({ job }: { job: ScanJobDetail }) {
  if (job.status !== 'succeeded') return null;               // the Summary shows the error
  const result = job.income;
  if (!result) {
    // Summary already says it for a run the server marks unavailable: once is enough.
    return resultUnavailable(job) ? null : <Text size={12} tone="caution">{RESULT_UNAVAILABLE}</Text>;
  }
  const safety = result.market_safety;
  return (
    <>
      <div className={styles.banner}>
        <Text size={13} weight={500} tone="caution">{result.label}</Text>
        <Text size={12} tone="secondary">{result.nothing_sent_text}</Text>
      </div>
      <div className={styles.card}>
        <Text size={13} weight={500}>{VERDICT[safety.verdict]}</Text>
        {safety.reasons.map((reason) => <Text key={reason} size={12} tone="secondary">{reason}</Text>)}
        {safety.cash_reserve_text && <Text size={12} tone="secondary">{safety.cash_reserve_text}</Text>}
      </div>
      {result.config_warnings.map((warning) => <Text key={warning} size={12} tone="caution">{warning}</Text>)}
      <div className={styles.cards}>
        {result.candidates.map((candidate) => <Candidate key={candidate.symbol} candidate={candidate} />)}
      </div>
      <Stocks title="Paused" rows={result.paused} />
      <Stocks title="Waiting" rows={result.waiting} />
      <Stocks title="Dropped" rows={result.dropped} />
    </>
  );
}
