import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '../lockState';
import { fetchCard, fetchManualRun, fetchManualRuns } from '../scanJobs';
import type { CardSource } from '../scanJobs';
import { orderableAlternatives } from '@/components/mobile/Order/orderView';
import { JOB_ID, RUN_ID, job } from '../../../__mocks__/mobileScanFakes';

const API = 'https://api.example.test';
const SCAN = '20261201-ab12cd34';
let calls: Array<{ url: string; init?: RequestInit }>;
let reply: { status: number; body: unknown } | 'throw';

beforeEach(() => {
  setApiBase(API);
  resetLockState();
  calls = [];
  reply = { status: 200, body: {} };
  window.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    if (reply === 'throw') throw new TypeError('Failed to fetch');
    return { status: reply.status, ok: reply.status >= 200 && reply.status < 300, json: async () => reply === 'throw' ? null : reply.body };
  }) as unknown as typeof window.fetch;
});
afterEach(() => { setApiBase(null); });

const manualJob = (mode: 'options' | 'stocks' = 'options') => ({
  ...job(), id: SCAN, entry_id: null, origin: 'manual', mode, profile_id: null, summary: 'Manual run on the PC',
});

const optionsCard = () => ({
  symbol: 'AAPL', company: 'Apple', price: 190.5, direction: 'Bullish', finalStatus: 'PASS',
  stockScore: 71, contractScore: 66, rrRatio: 2.1, nextEventDays: 30, earningsDays: null, netDebitCredit: null,
  maxProfit: null, maxLoss: null, breakeven: null, alternativesCount: 2, stopCostPct: 0.3,
  contract: null, nextEventLabel: 'FOMC', unvalidatedReason: null,
  earningsVeto: false, earningsUnknown: null, isEtf: false, noLiveQuote: null,
  earningsHold: true, earningsReason: 'You will hold through earnings',
  alternatives: [{
    strike: 190, expiry: '2027-01-15', right: 'C', dte: 45, mid: 9.1, delta: 0.67, score: 70, contractConfidence: 'PASS',
    rrRatio: 1.8, reason: 'Higher delta', blockedReason: null,
  }],
  contractBlockedReason: null,
  status: 'PASS', stockConfidence: 'PASS', contractConfidence: 'CAUTION', spreadType: 'single', stopCostStatus: 'PASS',
  contractDetails: { strike: 195, mid: 3.2, delta: 0.4, theta: -0.05, ivRank: 40, iv: 0.3, ivPercentile: 45, dte: 30, expiry: null, right: 'C' },
  entry: { limit: 3.2, maxFill: 3.3, orderType: 'LIMIT' },
  exit: { invalidation: 180, premiumStop: 1.6, timeStopDays: 10, target: 210, stockStopLoss: 1.24, rrRiskBasis: null, targetSource: 'atr', targets: [{ targetPrice: 210, stockPrice: 210, estimatedOptionPrice: 6 }],
    finalStop: { price: 180, structuralPrice: 181, atrFloorPrice: null, distanceDollar: 2, atr: 3, source: 'structural', stopSource: null, structuralSource: 'swing_low', computedAt: '2026-12-01T20:00:00Z' },
  },
  legs: [{ strike: 195, qty: 1, bid: 3.1, ask: 3.3, right: 'C', expiry: null, action: 'BUY' }],
  sentiment: { conviction_pct: 60, state: 'bull', conviction_label: 'Medium', interpretation: null },
  stockBreakdown: { trend: 1, pullback: 2, trigger: 3, event: 4, volatility: 5 },
  contractBreakdown: { dteFit: 1, delta: 2, ivAttractiveness: 3, liquidity: 4, spread: 5 },
});

const stockCard = () => ({
  symbol: 'MSFT', company: null, price: 400, direction: 'Bullish', stock_status: 'PASS',
  stock_score: 80, shares: 10, dollar_risk: 100, dollar_size: 4000, confidence: 0.7, sector_rs_pct: null,
  next_event_days: null, earnings_days: null, sizing_basis: null, confidence_text: null, next_event_label: null,
  params_horizon: 'swing', params_source: null, earnings_veto: null, profile_overridden: false,
  strategy: { entry_price: 400, stop_price: 390, target_price: 430, rr_ratio: 3, atr: 5, strategy: 'pullback_ema', targets: [420, 430] },
  backtest: { n_trades: 30, win_rate: 0.6, total_return_pct: 12, max_drawdown_pct: 5, expectancy: 0.4, sharpe: 1.1, confidence: 0.8, n_time_exits: 2, hold_max_days: 10, summary_text: null, passes_gate: true },
  gate_flags: [{ gate: 'fundamentals', status: 'PASS', detail: null }],
  cell_verdict: { state: 'ok', reason: null, failed_criteria: ['a'] },
  sentiment: null,
});

const body = (mode: 'options' | 'stocks', card: unknown, extra: Record<string, unknown> = {}) => ({
  mode, origin: 'manual', id: SCAN, scan_id: SCAN, finished_at: '2026-12-01T20:00:00+00:00', card, ...extra,
});

describe('manual runs', () => {
  it('GETs /manual and accepts a run or null for each mode, including a null entry_id', async () => {
    reply = { status: 200, body: { options: manualJob(), stocks: null, income: null } };
    const r = await fetchManualRuns();
    expect(r).toEqual({ status: 'ok', data: { options: manualJob(), stocks: null, income: null } });
    expect(calls.map((c) => `${c.init?.method ?? 'GET'} ${c.url}`)).toEqual([`GET ${API}/api/scan-jobs/manual`]);
    reply = { status: 200, body: { options: null, stocks: null, income: null } };
    expect((await fetchManualRuns()).status).toBe('ok');
  });

  it('rejects wrong shapes: missing keys, a wrong mode slot, a null entry_id on a non-manual job, wrong origin', async () => {
    for (const bad of [
      { options: null }, { options: null, stocks: null }, [], 'x',
      { options: null, stocks: null, income: manualJob('stocks') },
      { options: manualJob('stocks'), stocks: null, income: null },
      { options: { ...manualJob(), entry_id: 7 }, stocks: null, income: null },
      { options: { ...manualJob(), origin: 'phone' }, stocks: null, income: null },
      { options: { ...manualJob(), origin: 'weird' }, stocks: null, income: null },
      { options: { ...manualJob(), result_unavailable: undefined }, stocks: null, income: null },
    ]) {
      reply = { status: 200, body: bad };
      expect(await fetchManualRuns()).toEqual({ status: 'unavailable' });
    }
    reply = { status: 200, body: { options: { ...job(), entry_id: null }, stocks: null, income: null } };
    expect(await fetchManualRuns()).toEqual({ status: 'unavailable' });
  });

  it('says offline / unavailable', async () => {
    reply = 'throw';
    expect(await fetchManualRuns()).toEqual({ status: 'offline' });
    reply = { status: 500, body: {} };
    expect(await fetchManualRuns()).toEqual({ status: 'unavailable' });
  });

  it('fetchManualRun GETs /manual/<mode>, checks mode and origin, and maps 404 to gone with the detail', async () => {
    reply = { status: 200, body: { ...manualJob('stocks'), candidates: [] } };
    expect((await fetchManualRun('stocks')).status).toBe('ok');
    expect(calls[0].url).toBe(`${API}/api/scan-jobs/manual/stocks`);
    reply = { status: 200, body: { ...manualJob('options'), candidates: [] } };
    expect(await fetchManualRun('stocks')).toEqual({ status: 'unavailable' });
    reply = { status: 200, body: manualJob() };
    expect(await fetchManualRun('options')).toEqual({ status: 'unavailable' });
    reply = { status: 404, body: { detail: 'No manual run' } };
    expect(await fetchManualRun('options')).toEqual({ status: 'gone', detail: 'No manual run' });
    reply = { status: 404, body: null };
    expect(await fetchManualRun('options')).toEqual({ status: 'gone', detail: null });
    calls = [];
    expect(await fetchManualRun('x' as never)).toEqual({ status: 'unavailable' });
    expect(calls).toEqual([]);
  });
});

describe('fetchCard URLs', () => {
  const sources: Array<[CardSource, string]> = [
    [{ kind: 'manual', mode: 'options', scanId: SCAN, symbol: 'AAPL' }, `/manual/options/${SCAN}/card/AAPL`],
    [{ kind: 'manual', mode: 'stocks', scanId: 'REC-20261201-AB12CD34', symbol: 'BRK.B' }, '/manual/stocks/REC-20261201-AB12CD34/card/BRK.B'],
    [{ kind: 'job', jobId: JOB_ID, symbol: 'AAPL' }, `/${JOB_ID}/card/AAPL`],
    [{ kind: 'scheduled', runId: RUN_ID, symbol: 'A^B' }, `/scheduled/${RUN_ID}/card/A%5EB`],
  ];

  it.each(sources)('builds the exact GET for %j', async (source, suffix) => {
    reply = { status: 200, body: body('options', { ...optionsCard(), symbol: source.symbol }) };
    await fetchCard(source);
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe(`${API}/api/scan-jobs${suffix}`);
    expect(calls[0].init?.method).toBeUndefined();
    expect(calls[0].init).toMatchObject({ credentials: 'include', cache: 'no-store' });
  });

  it('never sends a request for an id or symbol that fails its pattern', async () => {
    const bad: CardSource[] = [
      { kind: 'job', jobId: 'A'.repeat(32), symbol: 'AAPL' },
      { kind: 'job', jobId: `${JOB_ID}/x`, symbol: 'AAPL' },
      { kind: 'scheduled', runId: '../x', symbol: 'AAPL' },
      { kind: 'scheduled', runId: RUN_ID.toUpperCase(), symbol: 'AAPL' },
      { kind: 'manual', mode: 'options', scanId: '../x', symbol: 'AAPL' },
      { kind: 'manual', mode: 'options', scanId: 'a'.repeat(65), symbol: 'AAPL' },
      { kind: 'manual', mode: 'bonds' as never, scanId: SCAN, symbol: 'AAPL' },
      { kind: 'job', jobId: JOB_ID, symbol: 'aapl' },
      { kind: 'job', jobId: JOB_ID, symbol: 'AAPL/../x' },
      { kind: 'job', jobId: JOB_ID, symbol: '1ABC' },
      { kind: 'job', jobId: JOB_ID, symbol: '^SPX' },
      { kind: 'job', jobId: JOB_ID, symbol: 'A'.repeat(16) },
      { kind: 'job', jobId: JOB_ID, symbol: '' },
      { kind: 'other' } as unknown as CardSource,
    ];
    for (const source of bad) expect(await fetchCard(source)).toEqual({ status: 'unavailable' });
    expect(calls).toEqual([]);
  });
});

describe('fetchCard answers', () => {
  const src: CardSource = { kind: 'manual', mode: 'options', scanId: SCAN, symbol: 'AAPL' };

  it('returns an options card, every field as sent, with absent fields as null', async () => {
    reply = { status: 200, body: body('options', optionsCard()) };
    const r = await fetchCard(src);
    expect(r).toEqual({ status: 'ok', data: {
      mode: 'options', origin: 'manual', id: SCAN, scan_id: SCAN, finished_at: '2026-12-01T20:00:00+00:00', card: optionsCard(),
    } });
    const sparse = { symbol: 'AAPL' };
    reply = { status: 200, body: body('options', sparse) };
    const s = await fetchCard(src);
    expect(s.status === 'ok' && s.data.mode === 'options' && s.data.card).toMatchObject({
      symbol: 'AAPL', price: null, stockScore: null, contractDetails: null, exit: null, legs: null, sentiment: null,
    });
  });

  it('reads the order fields: earnings hold and reason, the alternatives in order, the final stop', async () => {
    const sent = optionsCard();
    const two = [sent.alternatives[0], { ...sent.alternatives[0], strike: 205, expiry: null, cell_grant: 'SECRET' }];
    reply = { status: 200, body: body('options', { ...sent, alternatives: two }) };
    const r = await fetchCard(src);
    const card = r.status === 'ok' && r.data.mode === 'options' ? r.data.card : null;
    expect(card?.earningsHold).toBe(true);
    expect(card?.earningsReason).toBe('You will hold through earnings');
    // The index is what the server is told, so nothing may be dropped or reordered.
    expect(card?.alternatives?.map((a) => [a.strike, a.expiry])).toEqual([[190, '2027-01-15'], [205, null]]);
    expect(card?.exit?.finalStop).toEqual(sent.exit.finalStop);
    expect(JSON.stringify(r)).not.toContain('SECRET');
  });

  it('keeps the blocked reasons the server sends and drops anything that is not text', async () => {
    const sent = optionsCard();
    const blocked = { ...sent.alternatives[0], strike: null, expiry: null, right: null, blockedReason: 'Server words for one.' };
    reply = { status: 200, body: body('options', {
      ...sent, contractBlockedReason: 'Server words.', alternatives: [blocked, { ...sent.alternatives[0], blockedReason: 7 }],
    }) };
    const r = await fetchCard(src);
    const card = r.status === 'ok' && r.data.mode === 'options' ? r.data.card : null;
    expect(card?.contractBlockedReason).toBe('Server words.');
    expect(card?.alternatives?.map((a) => a.blockedReason)).toEqual(['Server words for one.', null]);
    // A blocked alternative keeps its figures and is never offered for an order.
    expect(card?.alternatives?.[0].mid).toBe(9.1);
    expect(card && orderableAlternatives(card).map((a) => a.index)).toEqual([1]);
    reply = { status: 200, body: body('options', { ...sent, contractBlockedReason: { text: 'x' } }) };
    const s = await fetchCard(src);
    expect(s.status === 'ok' && s.data.mode === 'options' && s.data.card.contractBlockedReason).toBeNull();
  });

  it('reads identity_unverified only when the server sends literal true', async () => {
    reply = { status: 200, body: body('options', optionsCard(), { identity_unverified: true }) };
    const r = await fetchCard(src);
    expect(r.status === 'ok' && r.data.identity_unverified).toBe(true);
    for (const other of [undefined, null, false, 'true', 1, {}]) {
      reply = { status: 200, body: body('options', optionsCard(), { identity_unverified: other }) };
      const s = await fetchCard(src);
      expect(s.status === 'ok' && 'identity_unverified' in s.data).toBe(false);
    }
  });

  it('rejects an alternative or a final stop of the wrong shape', async () => {
    for (const bad of [
      { ...optionsCard(), alternatives: {} },
      { ...optionsCard(), alternatives: [3] },
      { ...optionsCard(), alternatives: [{ strike: '190' }] },
      { ...optionsCard(), exit: { ...optionsCard().exit, finalStop: 'x' } },
    ]) {
      reply = { status: 200, body: body('options', bad) };
      expect(await fetchCard(src)).toEqual({ status: 'unavailable' });
    }
  });

  it('returns a stocks card and a job card without scan_id', async () => {
    reply = { status: 200, body: body('stocks', stockCard(), { origin: 'phone', id: JOB_ID, scan_id: undefined }) };
    const r = await fetchCard({ kind: 'job', jobId: JOB_ID, symbol: 'MSFT' });
    expect(r).toEqual({ status: 'ok', data: {
      mode: 'stocks', origin: 'phone', id: JOB_ID, scan_id: null, finished_at: '2026-12-01T20:00:00+00:00', card: stockCard(),
    } });
  });

  it('never exposes an unknown key such as cell_grant, at any depth (it is dropped, not rejected)', async () => {
    const dirty = { ...stockCard(), cell_grant: 'SECRET', strategy: { ...stockCard().strategy, cell_grant: 'SECRET' } };
    reply = { status: 200, body: body('stocks', dirty, { cell_grant: 'SECRET' }) };
    const r = await fetchCard({ kind: 'manual', mode: 'stocks', scanId: SCAN, symbol: 'MSFT' });
    expect(r.status).toBe('ok');
    expect(JSON.stringify(r)).not.toContain('SECRET');
    expect(JSON.stringify(r)).not.toContain('cell_grant');
  });

  it('rejects wrong shapes as unavailable', async () => {
    const cases: unknown[] = [
      null, [], 'x', {},
      body('options', null), body('options', []), body('options', { price: 1 }),
      body('options', { ...optionsCard(), symbol: 'aapl' }),
      body('options', { ...optionsCard(), price: '190' }),
      body('options', { ...optionsCard(), price: Infinity === 1 ? 0 : 'NaN' }),
      body('options', { ...optionsCard(), earningsVeto: 'no' }),
      body('options', { ...optionsCard(), company: 5 }),
      body('options', { ...optionsCard(), contractDetails: 'x' }),
      body('options', { ...optionsCard(), legs: {} }),
      body('options', { ...optionsCard(), legs: [3] }),
      body('options', { ...optionsCard(), exit: { ...optionsCard().exit, targets: 'x' } }),
      body('stocks', { ...stockCard(), strategy: { ...stockCard().strategy, targets: ['x'] } }),
      body('stocks', { ...stockCard(), cell_verdict: { state: 'x', failed_criteria: [1] } }),
      body('stocks', { ...stockCard(), gate_flags: 'x' }),
      body('options', optionsCard(), { mode: 'bonds' }),
      body('options', optionsCard(), { origin: 'robot' }),
      body('options', optionsCard(), { id: 5 }),
      body('options', optionsCard(), { finished_at: 5 }),
      body('options', optionsCard(), { scan_id: 5 }),
    ];
    for (const bad of cases) {
      reply = { status: 200, body: bad };
      expect(await fetchCard(src)).toEqual({ status: 'unavailable' });
    }
  });

  it('keeps null numbers null (never a zero) and rejects booleans as numbers', async () => {
    reply = { status: 200, body: body('options', { symbol: 'AAPL', price: null }) };
    const r = await fetchCard(src);
    expect(r.status === 'ok' && r.data.card.price).toBeNull();
    reply = { status: 200, body: body('options', { symbol: 'AAPL', price: true }) };
    expect(await fetchCard(src)).toEqual({ status: 'unavailable' });
  });

  it('maps 404 to gone with the detail text, 500 to unavailable, and no answer to offline', async () => {
    reply = { status: 404, body: { detail: 'Scan replaced by a newer run' } };
    expect(await fetchCard(src)).toEqual({ status: 'gone', detail: 'Scan replaced by a newer run' });
    reply = { status: 404, body: { detail: { x: 1 } } };
    expect(await fetchCard(src)).toEqual({ status: 'gone', detail: null });
    reply = { status: 500, body: {} };
    expect(await fetchCard(src)).toEqual({ status: 'unavailable' });
    reply = 'throw';
    expect(await fetchCard(src)).toEqual({ status: 'offline' });
  });

  it('uses GET only', async () => {
    reply = { status: 200, body: body('options', optionsCard()) };
    await fetchCard(src);
    await fetchManualRuns();
    await fetchManualRun('options');
    for (const c of calls) expect(c.init?.method).toBeUndefined();
  });
});
