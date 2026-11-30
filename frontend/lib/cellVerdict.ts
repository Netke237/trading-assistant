/*
 * STOCKS-HORIZON-T2 (T2-E): display vocabulary for the backend cell verdict.
 *
 * The verdict (`cell_verdict`) is computed once by the backend (horizon_verdicts.cell_verdict) and only
 * RENDERED here: this module maps the backend's reason / criterion codes to words and answers two UI
 * questions that the backend re-enforces anyway (may the Adopt button be pressed; may an opening send
 * be attempted). It never decides a state.
 */
import type { CellVerdict } from '@/types/stockDomain';

export const CELL_STATE_LABEL: Record<CellVerdict['state'], string> = {
  ADOPTED: 'Adopted',
  UNVALIDATED: 'Unvalidated',
  BLOCKED_BEARISH: 'Blocked (Bearish)',
};

export const CELL_REASON_LABEL: Record<string, string> = {
  no_evidence: 'No published tuning evidence for this cell',
  stale_evidence: 'Evidence is stale: code or config it depends on changed, or the adoption no longer matches it',
  fails_bar: 'Failed the validation bar',
  passes_bar_not_adopted: 'Passed the bar; not Adopted yet',
  research_only: 'Research only: never adoptable',
  params_mismatch: 'Active parameters differ from the validated parameters',
  bearish_blocked_p0b: 'Bearish cells are blocked (P0B)',
};

/** The five adoption-bar criteria, in the order the tuning report lists them (report.py CRITERIA). */
export const CRITERIA: ReadonlyArray<{ key: string; label: string }> = [
  { key: 'oos_ci_lower', label: 'OOS CI lower bound > 0' },
  { key: 'heldout_expectancy', label: 'Held-out expectancy > 0' },
  { key: 'min_oos_trades', label: 'Minimum pooled OOS trades' },
  { key: 'min_symbols', label: 'Minimum symbols with an OOS trade' },
  { key: 'fire_rate', label: 'Fire rate at or above the horizon floor' },
];
const CRITERION_LABEL = Object.fromEntries(CRITERIA.map((c) => [c.key, c.label]));
export const criterionLabel = (key: string): string => CRITERION_LABEL[key] ?? key;

/** Shown in the Adopt dialog when the evidence record does not carry the report's own label. */
export const STANDARD_SURVIVORSHIP_LABEL =
  "The universe is today's constituents only (no delisted names) and the history is mostly a bull market; "
  + 'results overstate what a point-in-time universe would show.';

export const reasonLabel = (reason: string | null | undefined): string =>
  reason ? (CELL_REASON_LABEL[reason] ?? reason) : '';

/** "universe frozen at d15620d8": the commit the evidence was produced at (first 8 characters). */
export function universeFrozenLabel(verdict: CellVerdict | null | undefined): string | null {
  const commit = verdict?.evidence_ref?.code_commit;
  return commit ? `universe frozen at ${commit.slice(0, 8)}` : null;
}

/** Why the Adopt button is disabled, or null when it may be pressed. The server re-enforces every case. */
export function adoptDisabledReason(verdict: CellVerdict | null | undefined): string | null {
  if (!verdict) return 'The cell verdict is not loaded.';
  if (verdict.state === 'ADOPTED') return 'Already Adopted.';
  if (verdict.state === 'BLOCKED_BEARISH') return 'Bearish cells are never adoptable (P0B).';
  if (verdict.reason === 'passes_bar_not_adopted') {
    return verdict.evidence_ref?.evidence_sha256 ? null : 'No recorded evidence hash for this cell, so it cannot be adopted.';
  }
  const why = reasonLabel(verdict.reason) || 'Unknown state';
  if (verdict.reason === 'fails_bar' && verdict.failed_criteria.length) {
    return `Not adoptable: ${why} (${verdict.failed_criteria.map(criterionLabel).join('; ')}).`;
  }
  return `Not adoptable: ${why}.`;
}

/** Message refusing an OPENING stock order when the backend's own verdict says the cell is not Adopted;
 *  null when the verdict is Adopted or absent (a result saved before T2: the backend refuses by itself). */
export function cellOpenBlock(card: { cell_verdict?: CellVerdict | null }): string | null {
  const v = card.cell_verdict;
  if (!v || v.state === 'ADOPTED') return null;
  const why = reasonLabel(v.reason);
  return `Opening order blocked: this setup's strategy x direction x horizon cell is not Adopted${why ? ` (${why})` : ''}. `
    + 'Visible for research; Adopt the cell in Settings > Strategy Tuning, then scan again.';
}
