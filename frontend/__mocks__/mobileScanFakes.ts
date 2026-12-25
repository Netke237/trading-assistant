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

/** A manual run's scan id (options: YYYYMMDD-xxxxxxxx). Its job id IS the scan id. */
export const MANUAL_ID = '20261202-ab12cd34';

/** The PC's last manual run of one mode (MOBILE-SCAN-RESULTS-812): origin "manual", no saved scan. */
export const manualRun = (over: Record<string, unknown> = {}) => job({
  id: MANUAL_ID, entry_id: null, origin: 'manual', profile_id: null, profile_name: null, created_at: null, started_at: null,
  summary: null, ...over,
});

export const manualRuns = (over: { options?: unknown; stocks?: unknown; income?: unknown } = {}) => ({
  options: manualRun(), stocks: null, income: null, ...over,
});

export const manualDetail = (over: Record<string, unknown> = {}) => scanDetail({
  ...manualRun(), ...over,
});

/** The server's read-only options trade card (wire shape, MOBILE-SCAN-RESULTS-812). Nothing here may read as an action. */
export const optionsCardWire = (over: Record<string, unknown> = {}) => ({
  symbol: 'AAPL', company: 'Apple Inc', price: 190.5, direction: 'Bullish', finalStatus: 'PASS',
  stockScore: 71.25, contractScore: 66, rrRatio: 2.123456, nextEventDays: 30, earningsDays: 45, netDebitCredit: 3.2,
  maxProfit: 480, maxLoss: 320, breakeven: 198.2, alternativesCount: 2, stopCostPct: 0.3,
  contract: 'AAPL 195C 01/16', nextEventLabel: 'FOMC', unvalidatedReason: 'Chain was stale',
  earningsVeto: true, earningsUnknown: false, isEtf: false, noLiveQuote: true,
  status: 'CAUTION', stockConfidence: 'PASS', contractConfidence: 'CAUTION', spreadType: 'call debit spread', stopCostStatus: 'PASS',
  contractDetails: { strike: 195, mid: 3.2, delta: 0.4, theta: -0.05, ivRank: 40, iv: 0.3, ivPercentile: 45, dte: 30, expiry: '2027-01-16', right: 'C' },
  entry: { limit: 3.2, maxFill: 3.3, orderType: 'LIMIT' },
  exit: {
    invalidation: 180, premiumStop: 1.6, timeStopDays: 10, target: 210, stockStopLoss: 1.24, rrRiskBasis: 'premium', targetSource: 'atr',
    targets: [{ targetPrice: 210, stockPrice: 211, estimatedOptionPrice: 6 }],
  },
  legs: [
    { strike: 195, qty: 1, bid: 3.1, ask: 3.3, right: 'C', expiry: '2027-01-16', action: 'BUY' },
    { strike: 200, qty: 1, bid: 1.1, ask: 1.3, right: 'C', expiry: '2027-01-16', action: 'SELL' },
  ],
  sentiment: { conviction_pct: 60, state: 'bull', conviction_label: 'Medium', interpretation: 'Trend is up' },
  stockBreakdown: { trend: 11, pullback: 12, trigger: 13, event: 14, volatility: 15 },
  contractBreakdown: { dteFit: 21, delta: 22, ivAttractiveness: 23, liquidity: 24, spread: 25 },
  ...over,
});

export const stockCardWire = (over: Record<string, unknown> = {}) => ({
  symbol: 'MSFT', company: 'Microsoft', price: 400, direction: 'Bullish', stock_status: 'PASS',
  stock_score: 80, shares: 10, dollar_risk: 100, dollar_size: 4000, confidence: 0.7, sector_rs_pct: 3.5,
  next_event_days: 12, earnings_days: 40, sizing_basis: 'risk', confidence_text: 'Backtest supports it', next_event_label: 'CPI',
  params_horizon: 'swing', params_source: 'default', earnings_veto: false, profile_overridden: false,
  strategy: { entry_price: 400, stop_price: 390, target_price: 430, rr_ratio: 3, atr: 5, strategy: 'pullback_ema', targets: [420, 430] },
  backtest: {
    n_trades: 30, win_rate: 0.6, total_return_pct: 12, max_drawdown_pct: 5, expectancy: 0.4, sharpe: 1.1, confidence: 0.8,
    n_time_exits: 2, hold_max_days: 10, summary_text: '30 trades, 60% won', passes_gate: true,
  },
  gate_flags: [{ gate: 'fundamentals', status: 'PASS', detail: 'Healthy' }],
  cell_verdict: { state: 'ok', reason: 'Cell is fine', failed_criteria: ['sample size'] },
  sentiment: { conviction_pct: 55, state: 'bull', conviction_label: 'Medium', interpretation: 'Steady' },
  ...over,
});

/** The wire body of one card: `origin` and `id` say where it came from. */
export const cardBody = (
  mode: 'options' | 'stocks', card: unknown, over: Record<string, unknown> = {},
) => ({
  mode, origin: 'manual', id: MANUAL_ID, scan_id: MANUAL_ID, finished_at: '2026-12-02T14:55:00+00:00', card, ...over,
});

/** A single-leg bullish call card with what the order screens read (MOBILE-P3-PAPER-TRADE T6). */
export const orderCardWire = (over: Record<string, unknown> = {}) => optionsCardWire({
  spreadType: 'single', legs: null, earningsVeto: false, earningsHold: false, earningsReason: null, noLiveQuote: false,
  contractDetails: { strike: 195, mid: 3.2, delta: 0.55, theta: -0.05, ivRank: 34, iv: 0.3, ivPercentile: 45, dte: 45, expiry: '2027-01-15', right: 'C' },
  entry: { limit: 6.4, maxFill: 6.6, orderType: 'LIMIT' },
  exit: {
    invalidation: 188.5, premiumStop: 1.6, timeStopDays: 10, target: 210, stockStopLoss: 1.24, rrRiskBasis: 'premium', targetSource: 'atr',
    targets: [{ targetPrice: 202, stockPrice: 202, estimatedOptionPrice: 9.1 }],
    finalStop: {
      price: 188.5, structuralPrice: 189, atrFloorPrice: 187, distanceDollar: 2, atr: 3.1, source: 'structural',
      stopSource: 'structural', structuralSource: 'swing_low', computedAt: '2026-12-02T14:55:00Z',
    },
  },
  alternatives: [
    { strike: 190, expiry: '2027-01-15', right: 'C', dte: 45, mid: 9.1, delta: 0.67, score: 70, contractConfidence: 'PASS', rrRatio: 1.8, reason: 'Moves more with the stock, costs more.' },
    // Not orderable: no expiry stored.
    { strike: 200, expiry: null, right: 'C', dte: 45, mid: 5, delta: 0.5, score: 60, contractConfidence: 'CAUTION', rrRatio: 2, reason: 'No expiry' },
    { strike: 205, expiry: '2027-01-15', right: 'C', dte: 45, mid: 4.2, delta: 0.42, score: 65, contractConfidence: 'CAUTION', rrRatio: 2.4, reason: 'Cheaper, needs a bigger move.' },
  ],
  ...over,
});

export const REC_ID = 'REC-1765450000000-AB12';

/** POST /api/phone-orders/exit-methods, as the server answers it. */
/** GET /api/phone-orders/checks/<origin>/<id>/<SYM> (MOBILE-ORDER-BLOCK-REASONS): ready unless overridden. */
export const orderCheckWire = (over: Record<string, unknown> = {}) => ({
  state: 'ready', reasons: [], alternatives_tried: [], orderable_alternative: null, needs_ok: false,
  warnings: [], contract: 'AAPL|195|2027-01-15|C', checked_at: '2026-12-02T15:00:00+00:00',
  later: 'Size, daily budget and duplicate positions are checked on review.', ...over,
});

export const exitMethodsWire = (over: Record<string, unknown> = {}) => ({
  result_id: 'result-1', method: 'ladder', contract: 'AAPL|195|2027-01-15|C', expires_at: '2099-01-01T00:00:00+00:00',
  rows: [
    { row: 0, label: 'T1', price: 202, stock_price: 202, option_price: null, estimated_option_price: 9.1, days: null },
    { row: 1, label: 'T2', price: 208, stock_price: 208, option_price: null, estimated_option_price: 13.2, days: 12 },
  ],
  ...over,
});

/** POST /api/phone-orders/preview, as the server answers it (MOBILE-P3-PAPER-TRADE T7). */
export const previewWire = (over: Record<string, unknown> = {}) => ({
  draft_id: 'draft-1', rec_id: REC_ID, expires_at: '2099-01-01T00:00:00+00:00', action: 'order', broker: 'tradier_paper',
  symbol: 'AAPL', contract: 'AAPL|195|2027-01-15|C', order_type: 'LMT', limit_price: 6.4, quantity: 3, max_quantity: 3,
  stock_stop: 188.5, max_loss: 1920, scan_price: 200, live_price: 201.2, option_price: 6.35,
  earnings: { days: 60, zone: 'none', reason: null, unknown: false }, warnings: [],
  pick: { method: 'ladder', row: 0, stop_basis: 'stock', rows: exitMethodsWire().rows },
  passkey: { challenge: 'CeS-DKcA9GiZ5jZjv-p4wspe5zv8tUb7MNg6v6V_tU93esolY-y7RmItlAuhYXrwqRjJIUF4BSl8Kuu81J_mVQ', timeout: 60000, rpId: 'example.test', allowCredentials: [], userVerification: 'required' },
  ...over,
});

/** POST /api/phone-orders/confirm. */
export const confirmWire = (over: Record<string, unknown> = {}) => ({
  result: 'sent', rec_id: REC_ID, action: 'order', contract: 'AAPL|195|2027-01-15|C', quantity: 3, order_type: 'LMT',
  limit_price: 6.4, order_id: '123', reason: null, ...over,
});

/** GET /api/phone-orders/{rec_id}. */
export const statusWire = (over: Record<string, unknown> = {}) => ({
  rec_id: REC_ID, status: 'working', contract: 'AAPL|195|2027-01-15|C', quantity: 3, order_type: 'LMT', limit_price: 6.4,
  filled_quantity: 0, avg_fill_price: null, ...over,
});

/** GET /api/phone-orders. */
export const ordersWire = () => ({
  orders: [
    { rec_id: REC_ID, label: 'AAPL 195C 01/15/27', quantity: 3, order_type: 'LMT', limit_price: 6.4, created_at: '2026-12-02T09:30:00+00:00' },
    { rec_id: 'REC-1765450000001-CD34', label: 'MSFT 400C 01/15/27', quantity: 1, order_type: 'MKT', limit_price: null, created_at: '2026-12-01T09:30:00+00:00' },
  ],
});
