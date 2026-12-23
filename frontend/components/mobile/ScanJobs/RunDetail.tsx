/*
 * The parts of one run's result screen shared by a phone job (ScanJobScreen)
 * and a scheduled run (ScanRunScreen, MOBILE-SCHEDULED-RESULTS). A count, the
 * regime and "No candidates" are printed only for a run with a result
 * (`hasResult`, audit r1 F2); an untrusted result says "Result unavailable".
 */

import { Text } from '@/components/primitives';
import { cardHash } from '@/lib/mobile/router';
import type { CardSource, RunMode, ScanJob, ScanJobDetail } from '@/lib/mobile/scanJobs';
import { CandidateCard } from './CandidateCard';
import {
  RESULT_UNAVAILABLE, countsText, errorText, hasResult, originLabel, resultUnavailable, staleText, stateLabel,
} from './jobText';
import styles from './ScanJobs.module.css';

const MANUAL_TITLE: Record<RunMode, string> = { options: 'Options', stocks: 'Stocks', income: 'Income' };

export function Summary({ job }: { job: ScanJob }) {
  const result = hasResult(job);
  const counts = countsText(job);
  const error = errorText(job.error);
  const stale = staleText(job);
  return (
    <div className={styles.card}>
      <Text size={14} weight={500}>{job.summary ?? job.profile_name ?? (job.origin === 'manual' ? `${MANUAL_TITLE[job.mode]} scan` : 'Scan')}</Text>
      <Text size={12} tone="secondary">{originLabel(job)}</Text>
      <Text size={13}>{stateLabel(job.status)}</Text>
      {job.status === 'succeeded' && result && <Text size={12} tone="secondary">{`${job.candidate_count} candidates`}</Text>}
      {resultUnavailable(job) && <Text size={12} tone="caution">{RESULT_UNAVAILABLE}</Text>}
      {counts && <Text size={12} tone="secondary">{counts}</Text>}
      {result && job.regime && <Text size={12} tone="secondary">{`Regime ${job.regime}`}</Text>}
      {error && job.status !== 'succeeded' && <Text size={12} tone="caution">{error}</Text>}
      {stale && <div role="note" className={styles.banner}><Text size={12} tone="caution">{stale}</Text></div>}
    </div>
  );
}

/** A symbol the server accepts in a card URL; anything else gets no link. */
const CARD_SYMBOL = /^[A-Z][A-Z0-9.\-^]{0,14}$/;

/**
 * The candidate cards, or "No candidates" for a trusted empty result. `cardSource`
 * says where this run's trade cards come from; each candidate with a usable symbol
 * links to its card.
 */
export function Candidates({ job, cardSource }: { job: ScanJobDetail; cardSource: (symbol: string) => CardSource }) {
  const result = hasResult(job);
  return (
    <>
      {job.status === 'succeeded' && result && job.candidates.length === 0 && (
        <Text size={13} tone="dim">No candidates</Text>
      )}
      <div className={styles.cards}>
        {result && job.candidates.map((card, i) => (
          <CandidateCard
            key={`${card.symbol}-${i}`}
            card={card}
            cardHref={typeof card.symbol === 'string' && CARD_SYMBOL.test(card.symbol) ? cardHash(cardSource(card.symbol)) : null}
          />
        ))}
      </div>
    </>
  );
}
