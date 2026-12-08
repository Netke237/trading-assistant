/** Wire shapes of /api/scan-jobs (MOBILE-P2-SCAN-JOBS T6), as the backend router returns them. */

export const ENTRY_ID = 'entry-1';
export const JOB_ID = 'a'.repeat(32);
export const LIVE_JOB_ID = 'b'.repeat(32);
/** A scheduled run's id: canonical lowercase uuid text (MOBILE-SCHEDULED-RESULTS). */
export const RUN_ID = '0f1e2d3c-4b5a-4697-8a8b-9c0d1e2f3a4b';

export const scanEntries = [
  { id: ENTRY_ID, label: 'Swing options', mode: 'options', profile_name: 'Swing', direction: 'Bullish', horizon: 'Swing', summary: 'Bullish Swing' },
  { id: 'entry-2', label: 'Stock pullbacks', mode: 'stocks', profile_name: 'Pullbacks', direction: 'Bullish', horizon: 'Position', summary: 'Bullish Position' },
];

export const job = (over: Record<string, unknown> = {}) => ({
  id: JOB_ID, entry_id: ENTRY_ID, profile_id: 'p1', profile_name: 'Swing', mode: 'options', status: 'succeeded',
  created_at: '2026-12-02T14:50:00+00:00', started_at: '2026-12-02T14:50:01+00:00',
  finished_at: '2026-12-02T14:55:00+00:00', error: null, candidate_count: 3,
  status_counts: { PASS: 1, CAUTION: 1, REJECT: 1 }, regime: 'Bullish', summary: 'Bullish Swing', stale: false,
  result_unavailable: false, origin: 'phone',
  ...over,
});

/** A scheduled run's summary: the job shape with origin "schedule" and no created/started time. */
export const scheduledRun = (over: Record<string, unknown> = {}) => job({
  id: RUN_ID, origin: 'schedule', created_at: null, started_at: null, ...over,
});

export const candidate = (over: Record<string, unknown> = {}) => ({
  symbol: 'AAPL', price: 205.5, score: 82, status: 'PASS', regime_alignment: 'ALIGNED', iv_rank: 41,
  event_days: 30, event_label: 'Earnings', event_veto: false, reward_risk: 2.4, ...over,
});

export const scanJobs = () => ({
  jobs: [job()], lastByEntry: { [ENTRY_ID]: job() }, runsByEntry: { [ENTRY_ID]: [job(), scheduledRun()] },
});

export const scanDetail = (over: Record<string, unknown> = {}) => ({
  ...job(),
  candidates: [
    candidate(),
    candidate({ symbol: 'MSFT', score: 61, status: 'CAUTION', event_days: 8, event_label: 'Dividend', reward_risk: 1.1 }),
    candidate({ symbol: 'TSLA', score: 30, status: 'REJECT', iv_rank: null, event_veto: true, reward_risk: null }),
  ],
  ...over,
});
