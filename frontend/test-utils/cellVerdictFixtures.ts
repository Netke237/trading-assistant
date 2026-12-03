import type { CellVerdict } from '@/types/stockDomain';

/** Fixture verdicts that follow backend CellVerdictOut (STOCKS-HORIZON-T2). No real J1 result. */
export const EVIDENCE_REF = {
  report_path: 'docs/superpowers/measurements/fixture/tuning_report.md',
  report_sha256: 'a'.repeat(64),
  code_commit: 'd15620d8aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
  evidence_sha256: 'e'.repeat(64),
  params_hash: 'b'.repeat(64),
};

export const verdict = (over: Partial<CellVerdict> = {}): CellVerdict => ({
  state: 'UNVALIDATED', reason: 'no_evidence', failed_criteria: [], evidence_ref: null, adopted_at: null, ...over,
});

export const ADOPTED: CellVerdict = verdict({
  state: 'ADOPTED', reason: null, evidence_ref: EVIDENCE_REF, adopted_at: '2026-12-01T09:30:00+00:00',
});
export const PASSES_NOT_ADOPTED = verdict({ reason: 'passes_bar_not_adopted', evidence_ref: EVIDENCE_REF });
export const FAILS_BAR = verdict({
  reason: 'fails_bar', failed_criteria: ['oos_ci_lower', 'fire_rate'], evidence_ref: EVIDENCE_REF,
});
export const STALE = verdict({ reason: 'stale_evidence', evidence_ref: EVIDENCE_REF });
export const NO_EVIDENCE = verdict({ reason: 'no_evidence' });
export const RESEARCH_ONLY = verdict({ reason: 'research_only' });
export const PARAMS_MISMATCH = verdict({ reason: 'params_mismatch', evidence_ref: EVIDENCE_REF });
export const BLOCKED_BEARISH = verdict({ state: 'BLOCKED_BEARISH', reason: 'bearish_blocked_p0b' });
