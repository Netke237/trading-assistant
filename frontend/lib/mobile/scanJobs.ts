/**
 * Saved scans and their jobs (MOBILE-P2-SCAN-JOBS T6). The second module that
 * may send a request method, after passkey.ts: Start and Cancel, both POST.
 * Everything goes through the one `fetch` in `request`, to /api/scan-jobs only
 * (__tests__/mobileReadOnly.static.test.ts pins the target, the method and the
 * read suffixes). Nothing is stored: a list or a result needs a connection.
 *
 * The server's answer is passed on as it is: no value is computed here. That
 * includes which run of a saved scan is the latest (MOBILE-SCHEDULED-RESULTS
 * D3): `runsByEntry` arrives already ordered, newest first.
 */
import { getApiBase } from '@/lib/apiBase';
import type { IncomeScanResult } from '@/lib/incomeScan';
import { reportUnauthorized } from './lockState';
import { FETCH_TIMEOUT_MS } from './mobileData';

export type ScanMode = 'options' | 'stocks';
/** What a saved scan or a run can be. Income has no trade card, so `CardSource` stays `ScanMode`. */
export type RunMode = ScanMode | 'income';
/** queued | running | succeeded | failed | cancelled | interrupted */
export type JobStatus = string;

export interface ScanEntry {
  id: string;
  label: string | null;
  mode: RunMode;
  profile_name: string | null;
  direction: string | null;
  horizon: string | null;
  summary: string | null;
}

export interface StatusCounts { PASS: number; CAUTION: number; REJECT: number }

/** Who started the run: a job from the phone, the PC's scan schedule, or a manual run on the PC. */
export type RunOrigin = 'phone' | 'schedule' | 'manual';

/** A phone job or a scheduled run (MOBILE-SCHEDULED-RESULTS); both have this shape. */
export interface ScanJob {
  /** 32 lowercase hex for a phone job, a canonical lowercase uuid for a scheduled run. */
  id: string;
  origin: RunOrigin;
  /** null only for a manual run on the PC (it belongs to no saved scan). */
  entry_id: string | null;
  profile_name: string | null;
  mode: RunMode;
  status: JobStatus;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  /** One of the server's fixed codes, never free text. */
  error: string | null;
  /** null when the stored result cannot be trusted (`result_unavailable`): never a zero. */
  candidate_count: number | null;
  status_counts: StatusCounts | null;
  regime: string | null;
  summary: string | null;
  /** The server's judgement: the result finished on an earlier New York trading day. */
  stale: boolean;
  /**
   * The server's judgement: a stored scheduled result whose values no longer mean
   * what the phone says they mean (plan D5), so no count, regime or card is shown.
   * Always false for a phone job.
   */
  result_unavailable: boolean;
}

/** The compact candidate the server projects from the stored result. Every field may be null. */
export interface ScanCandidate {
  symbol: string;
  price: number | null;
  score: number | null;
  status: string | null;
  regime_alignment: string | null;
  iv_rank: number | null;
  event_days: number | null;
  event_label: string | null;
  event_veto: boolean | null;
  reward_risk: number | null;
  /**
   * The list line, worked out by the server from the stored scan only
   * (MOBILE-ORDER-BLOCK-REASONS T4). Null (or missing, from an older server) when
   * the result is not one the order path trusts: the card then says to open it.
   */
  order_hint?: OrderHint | null;
}

/** "Order: <text>" on a list card; `text` is the server's words, printed as sent. */
export interface OrderHint {
  state: 'blocked' | 'confirm' | 'open_card' | 'not_phone';
  code: string | null;
  text: string;
}

/** The PC's last manual run of each mode; null where none has run. */
export interface ManualRuns { options: ScanJob | null; stocks: ScanJob | null; income: ScanJob | null }

/** Where a trade card comes from (MOBILE-SCAN-RESULTS-812). */
export type CardSource =
  | { kind: 'manual'; mode: ScanMode; scanId: string; symbol: string }
  | { kind: 'job'; jobId: string; symbol: string }
  | { kind: 'scheduled'; runId: string; symbol: string };

type N = number | null;
type T = string | null;
type B = boolean | null;

export interface CardSentiment { conviction_pct: N; state: T; conviction_label: T; interpretation: T }

export interface OptionsAlternative {
  strike: N; expiry: T; right: T; dte: N; mid: N; delta: N; score: N; contractConfidence: T; rrRatio: N; reason: T;
  /** The server's sentence when this contract is blocked. */
  blockedReason: T;
}

export interface OptionsCard {
  symbol: string; company: T; price: N; direction: T; finalStatus: T;
  stockScore: N; contractScore: N; rrRatio: N; nextEventDays: N; earningsDays: N; netDebitCredit: N;
  maxProfit: N; maxLoss: N; breakeven: N; alternativesCount: N; stopCostPct: N;
  contract: T; nextEventLabel: T; unvalidatedReason: T;
  earningsVeto: B; earningsUnknown: B; isEtf: B; noLiveQuote: B;
  /** The position would be held through earnings (yellow), and the server's sentence for red or yellow. */
  earningsHold: B; earningsReason: T;
  /** The server's sentence when the card's own contract is blocked. */
  contractBlockedReason: T;
  status: T; stockConfidence: T; contractConfidence: T; spreadType: T; stopCostStatus: T;
  contractDetails: {
    strike: N; mid: N; delta: N; theta: N; ivRank: N; iv: N; ivPercentile: N; dte: N; expiry: T; right: T;
  } | null;
  entry: { limit: N; maxFill: N; orderType: T } | null;
  exit: {
    invalidation: N; premiumStop: N; timeStopDays: N; target: N; stockStopLoss: N; rrRiskBasis: T; targetSource: T;
    targets: Array<{ targetPrice: N; stockPrice: N; estimatedOptionPrice: N }> | null;
    finalStop: {
      price: N; structuralPrice: N; atrFloorPrice: N; distanceDollar: N; atr: N;
      source: T; stopSource: T; structuralSource: T; computedAt: T;
    } | null;
  } | null;
  /** In the server's order: the index of one is what a paper order names. */
  alternatives: OptionsAlternative[] | null;
  legs: Array<{ strike: N; qty: N; bid: N; ask: N; right: T; expiry: T; action: T }> | null;
  sentiment: CardSentiment | null;
  stockBreakdown: { trend: N; pullback: N; trigger: N; event: N; volatility: N } | null;
  contractBreakdown: { dteFit: N; delta: N; ivAttractiveness: N; liquidity: N; spread: N } | null;
}

export interface StockCard {
  symbol: string; company: T; price: N; direction: T; stock_status: T;
  stock_score: N; shares: N; dollar_risk: N; dollar_size: N; confidence: N; sector_rs_pct: N;
  next_event_days: N; earnings_days: N;
  sizing_basis: T; confidence_text: T; next_event_label: T; params_horizon: T; params_source: T;
  earnings_veto: B; profile_overridden: B;
  strategy: {
    entry_price: N; stop_price: N; target_price: N; rr_ratio: N; atr: N; strategy: T; targets: number[] | null;
  } | null;
  backtest: {
    n_trades: N; win_rate: N; total_return_pct: N; max_drawdown_pct: N; expectancy: N; sharpe: N;
    confidence: N; n_time_exits: N; hold_max_days: N; summary_text: T; passes_gate: B;
  } | null;
  gate_flags: Array<{ gate: T; status: T; detail: T }> | null;
  cell_verdict: { state: T; reason: T; failed_criteria: string[] | null } | null;
  sentiment: CardSentiment | null;
}

/** The server's read-only trade card; every field but the symbol may be null. A union on `mode`. */
export type TradeCardView = {
  origin: RunOrigin;
  id: string;
  /** Only a manual card carries the scan id. */
  scan_id: string | null;
  finished_at: string | null;
  /** True only when the server marks the card's contracts as unverified (#936, #1105). */
  identity_unverified?: boolean;
} & ({ mode: 'options'; card: OptionsCard } | { mode: 'stocks'; card: StockCard });

export interface ScanJobDetail extends ScanJob {
  candidates: ScanCandidate[];
  /** An Income run only (its `candidates` is []): null when the result is not shown. */
  income?: IncomeScanResult | null;
}
export interface ScanJobList {
  jobs: ScanJob[];
  lastByEntry: Record<string, ScanJob>;
  /** Per saved scan: its last phone job and its latest scheduled run, newest first (server-ordered). */
  runsByEntry: Record<string, ScanJob[]>;
}

export type ScanResult<T> =
  | { status: 'ok'; data: T }
  /** No answer within the timeout, or none at all. */
  | { status: 'offline' }
  /** An answer that is an error, or not the expected shape. */
  | { status: 'unavailable' };

/** A card or manual run the server says is gone (404): replaced scan, no run, unavailable. */
export type GoneResult = { status: 'gone'; detail: string | null };
export type CardResult<T> = ScanResult<T> | GoneResult;

export type WriteResult =
  | { status: 'ok' }
  | { status: 'offline' }
  | { status: 'unavailable' }
  /** The saved scan already has a queued or running job. */
  | { status: 'conflict'; existingId: string | null };

const JOB_ID = /^[0-9a-f]{32}$/;
/** A manual scan id: options `YYYYMMDD-xxxxxxxx`, stocks `REC-YYYYMMDD-XXXXXXXX`. */
const SCAN_ID = /^[A-Za-z0-9._-]{1,64}$/;
/** A ticker exactly as the server accepts one in a card URL (upper case only). */
const CARD_SYMBOL = /^[A-Z][A-Z0-9.\-^]{0,14}$/;
/** A scheduled run's id, exactly as the server makes it: str(uuid4()). */
const RUN_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export const isLive = (status: JobStatus): boolean => status === 'queued' || status === 'running';

interface Reply { status: number; ok: boolean; body: unknown }

/** One request, bounded in time even if `fetch` never settles. Never rejects; null = no answer. */
async function request(suffix: string, write?: { body?: unknown }): Promise<Reply | null> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timedOut = new Promise<null>((resolve) => {
    timer = setTimeout(() => {
      controller.abort();
      resolve(null);
    }, FETCH_TIMEOUT_MS);
  });
  const exchange = async (): Promise<Reply | null> => {
    try {
      const response = await fetch(`${getApiBase()}/api/scan-jobs${suffix}`, {
        credentials: 'include',
        cache: 'no-store',
        signal: controller.signal,
        ...(write ? {
          method: 'POST',
          ...(write.body === undefined ? {} : {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(write.body),
          }),
        } : {}),
      });
      if (response.status === 401) reportUnauthorized();
      const body: unknown = await response.json().catch(() => null);
      return { status: response.status, ok: response.ok, body };
    } catch {
      return null;
    }
  };
  try {
    return await Promise.race([exchange(), timedOut]);
  } finally {
    clearTimeout(timer);
  }
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);

const isRunMode = (v: unknown): v is RunMode => v === 'options' || v === 'stocks' || v === 'income';

const isEntry = (v: unknown): v is ScanEntry => isRecord(v) && typeof v.id === 'string' && isRunMode(v.mode);

const isJob = (v: unknown): v is ScanJob => isRecord(v) && typeof v.id === 'string'
  // Only a manual run on the PC has no saved scan.
  && (typeof v.entry_id === 'string' || (v.entry_id === null && v.origin === 'manual'))
  && typeof v.status === 'string'
  && isRunMode(v.mode)
  && (v.origin === 'phone' || v.origin === 'schedule' || v.origin === 'manual')
  // A missing flag must never be read as a trusted result (plan D5).
  && typeof v.result_unavailable === 'boolean';

const isStrings = (v: unknown): boolean => Array.isArray(v) && v.every((x) => typeof x === 'string');
const isRecords = (v: unknown): boolean => Array.isArray(v) && v.every(isRecord);

/** The top-level parts of an Income result that IncomeResult walks; the values in them are not checked. */
const isIncome = (v: unknown): boolean => isRecord(v)
  && typeof v.label === 'string' && typeof v.nothing_sent_text === 'string'
  && isRecord(v.market_safety) && isStrings(v.market_safety.reasons)
  && isStrings(v.config_warnings)
  && [v.candidates, v.paused, v.waiting, v.dropped].every(isRecords);

/** A run with its candidates; a wrong-shaped `income` is null, which reads "Result unavailable". */
function jobDetail(v: unknown): ScanJobDetail | null {
  if (!isJob(v) || !Array.isArray((v as { candidates?: unknown }).candidates)) return null;
  const detail = v as ScanJobDetail;
  return detail.income && !isIncome(detail.income) ? { ...detail, income: null } : detail;
}

function read<T>(reply: Reply | null, parse: (body: unknown) => T | null): ScanResult<T> {
  if (!reply) return { status: 'offline' };
  if (!reply.ok) return { status: 'unavailable' };
  const data = parse(reply.body);
  return data === null ? { status: 'unavailable' } : { status: 'ok', data };
}

export async function fetchEntries(): Promise<ScanResult<ScanEntry[]>> {
  return read(await request('/entries'), (b) => (Array.isArray(b) && b.every(isEntry) ? b : null));
}

export async function fetchJobs(): Promise<ScanResult<ScanJobList>> {
  return read(await request(''), (b) => {
    if (!isRecord(b) || !Array.isArray(b.jobs) || !b.jobs.every(isJob)) return null;
    const last = b.lastByEntry;
    if (!isRecord(last) || !Object.values(last).every(isJob)) return null;
    const runs = b.runsByEntry;
    if (!isRecord(runs) || !Object.values(runs).every((r) => Array.isArray(r) && r.every(isJob))) return null;
    return {
      jobs: b.jobs as ScanJob[],
      lastByEntry: last as Record<string, ScanJob>,
      runsByEntry: runs as Record<string, ScanJob[]>,
    };
  });
}

export async function fetchJob(id: string): Promise<ScanResult<ScanJobDetail>> {
  if (!JOB_ID.test(id)) return { status: 'unavailable' };
  return read(await request(`/${id}`), jobDetail);
}

/** One scheduled run and its results (MOBILE-SCHEDULED-RESULTS): a GET, never a write. */
export async function fetchScheduledRun(id: string): Promise<ScanResult<ScanJobDetail>> {
  if (!RUN_ID.test(id)) return { status: 'unavailable' };
  return read(await request(`/scheduled/${id}`), jobDetail);
}

/** Like `read`, but a 404 is "gone", with the server's detail text if it sent one. */
function readOrGone<T>(reply: Reply | null, parse: (body: unknown) => T | null): CardResult<T> {
  if (reply?.status === 404) {
    const detail = isRecord(reply.body) && typeof reply.body.detail === 'string' ? reply.body.detail : null;
    return { status: 'gone', detail };
  }
  return read(reply, parse);
}

/** The PC's last manual run of each mode: a GET, never a write. */
export async function fetchManualRuns(): Promise<ScanResult<ManualRuns>> {
  return read(await request('/manual'), (b) => {
    if (!isRecord(b)) return null;
    const ok = (v: unknown, mode: RunMode) => v === null || (isJob(v) && v.origin === 'manual' && v.mode === mode);
    if (!ok(b.options, 'options') || !ok(b.stocks, 'stocks') || !ok(b.income, 'income')) return null;
    return { options: b.options as ScanJob | null, stocks: b.stocks as ScanJob | null, income: b.income as ScanJob | null };
  });
}

/** The PC's last manual run of one mode and its candidates (404 = none has run). */
export async function fetchManualRun(mode: RunMode): Promise<CardResult<ScanJobDetail>> {
  if (!isRunMode(mode)) return { status: 'unavailable' };
  return readOrGone(await request(`/manual/${mode}`), (b) => {
    const detail = jobDetail(b);
    return detail && detail.origin === 'manual' && detail.mode === mode ? detail : null;
  });
}

class BadShape extends Error {}

type Spec = { n?: readonly string[]; t?: readonly string[]; b?: readonly string[] };

/** Copies only the named keys. A missing or null value is null; a value of the wrong type is a bad shape. */
function pick(v: unknown, spec: Spec): Record<string, unknown> {
  if (!isRecord(v)) throw new BadShape();
  const out: Record<string, unknown> = {};
  const take = (keys: readonly string[] | undefined, type: string, ok: (x: unknown) => boolean) => {
    for (const k of keys ?? []) {
      const x = v[k];
      if (x === undefined || x === null) out[k] = null;
      else if (typeof x === type && ok(x)) out[k] = x;
      else throw new BadShape();
    }
  };
  take(spec.n, 'number', (x) => Number.isFinite(x));
  take(spec.t, 'string', () => true);
  take(spec.b, 'boolean', () => true);
  return out;
}

/** An optional sub-object: null when absent, a bad shape when present but not an object. */
function sub(v: Record<string, unknown>, key: string, spec: Spec): Record<string, unknown> | null {
  const x = v[key];
  return x === undefined || x === null ? null : pick(x, spec);
}

/** An optional list of sub-objects, or of plain values checked by `each`. */
function list<R>(v: Record<string, unknown>, key: string, each: (x: unknown) => R): R[] | null {
  const x = v[key];
  if (x === undefined || x === null) return null;
  if (!Array.isArray(x)) throw new BadShape();
  return x.map(each);
}

const SENTIMENT: Spec = { n: ['conviction_pct'], t: ['state', 'conviction_label', 'interpretation'] };

/** A server sentence: anything that is not text is dropped, the card is still shown. */
const sentence = (v: unknown): string | null => (typeof v === 'string' ? v : null);

function optionsCard(c: unknown): OptionsCard {
  const top = pick(c, {
    n: ['price', 'stockScore', 'contractScore', 'rrRatio', 'nextEventDays', 'earningsDays', 'netDebitCredit',
      'maxProfit', 'maxLoss', 'breakeven', 'alternativesCount', 'stopCostPct'],
    t: ['symbol', 'company', 'direction', 'finalStatus', 'contract', 'nextEventLabel', 'unvalidatedReason', 'status',
      'stockConfidence', 'contractConfidence', 'spreadType', 'stopCostStatus', 'earningsReason'],
    b: ['earningsVeto', 'earningsHold', 'earningsUnknown', 'isEtf', 'noLiveQuote'],
  });
  const r = c as Record<string, unknown>;
  const ex = sub(r, 'exit', {
    n: ['invalidation', 'premiumStop', 'timeStopDays', 'target', 'stockStopLoss'], t: ['rrRiskBasis', 'targetSource'],
  });
  if (ex) {
    ex.targets = list(r.exit as Record<string, unknown>, 'targets', (t) => pick(t, {
      n: ['targetPrice', 'stockPrice', 'estimatedOptionPrice'],
    }));
    ex.finalStop = sub(r.exit as Record<string, unknown>, 'finalStop', {
      n: ['price', 'structuralPrice', 'atrFloorPrice', 'distanceDollar', 'atr'],
      t: ['source', 'stopSource', 'structuralSource', 'computedAt'],
    });
  }
  return {
    ...top,
    contractBlockedReason: sentence(r.contractBlockedReason),
    contractDetails: sub(r, 'contractDetails', {
      n: ['strike', 'mid', 'delta', 'theta', 'ivRank', 'iv', 'ivPercentile', 'dte'], t: ['expiry', 'right'],
    }),
    entry: sub(r, 'entry', { n: ['limit', 'maxFill'], t: ['orderType'] }),
    exit: ex,
    alternatives: list(r, 'alternatives', (a) => ({
      ...pick(a, {
        n: ['strike', 'dte', 'mid', 'delta', 'score', 'rrRatio'], t: ['expiry', 'right', 'reason', 'contractConfidence'],
      }),
      blockedReason: sentence((a as Record<string, unknown>).blockedReason),
    })),
    legs: list(r, 'legs', (l) => pick(l, { n: ['strike', 'qty', 'bid', 'ask'], t: ['right', 'expiry', 'action'] })),
    sentiment: sub(r, 'sentiment', SENTIMENT),
    stockBreakdown: sub(r, 'stockBreakdown', { n: ['trend', 'pullback', 'trigger', 'event', 'volatility'] }),
    contractBreakdown: sub(r, 'contractBreakdown', {
      n: ['dteFit', 'delta', 'ivAttractiveness', 'liquidity', 'spread'],
    }),
  } as unknown as OptionsCard;
}

function stockCard(c: unknown): StockCard {
  const top = pick(c, {
    n: ['price', 'stock_score', 'shares', 'dollar_risk', 'dollar_size', 'confidence', 'sector_rs_pct',
      'next_event_days', 'earnings_days'],
    t: ['symbol', 'company', 'direction', 'stock_status', 'sizing_basis', 'confidence_text', 'next_event_label',
      'params_horizon', 'params_source'],
    b: ['earnings_veto', 'profile_overridden'],
  });
  const r = c as Record<string, unknown>;
  const strategy = sub(r, 'strategy', {
    n: ['entry_price', 'stop_price', 'target_price', 'rr_ratio', 'atr'], t: ['strategy'],
  });
  if (strategy) {
    strategy.targets = list(r.strategy as Record<string, unknown>, 'targets', (x) => {
      if (typeof x !== 'number' || !Number.isFinite(x)) throw new BadShape();
      return x;
    });
  }
  const cell = sub(r, 'cell_verdict', { t: ['state', 'reason'] });
  if (cell) {
    cell.failed_criteria = list(r.cell_verdict as Record<string, unknown>, 'failed_criteria', (x) => {
      if (typeof x !== 'string') throw new BadShape();
      return x;
    });
  }
  return {
    ...top,
    strategy,
    backtest: sub(r, 'backtest', {
      n: ['n_trades', 'win_rate', 'total_return_pct', 'max_drawdown_pct', 'expectancy', 'sharpe', 'confidence',
        'n_time_exits', 'hold_max_days'],
      t: ['summary_text'], b: ['passes_gate'],
    }),
    gate_flags: list(r, 'gate_flags', (f) => pick(f, { t: ['gate', 'status', 'detail'] })),
    cell_verdict: cell,
    sentiment: sub(r, 'sentiment', SENTIMENT),
  } as unknown as StockCard;
}

/**
 * The card body as the server sends it, rebuilt from the named keys only: an extra key (a
 * `cell_grant`, say) is dropped here and can never reach a screen. null = wrong shape.
 */
function parseCard(b: unknown): TradeCardView | null {
  if (!isRecord(b) || typeof b.id !== 'string') return null;
  const origin = b.origin;
  if (origin !== 'phone' && origin !== 'schedule' && origin !== 'manual') return null;
  if (b.mode !== 'options' && b.mode !== 'stocks') return null;
  if (b.finished_at !== null && b.finished_at !== undefined && typeof b.finished_at !== 'string') return null;
  if (b.scan_id !== null && b.scan_id !== undefined && typeof b.scan_id !== 'string') return null;
  try {
    if (!isRecord(b.card) || typeof b.card.symbol !== 'string' || !CARD_SYMBOL.test(b.card.symbol)) return null;
    const head = { origin: origin as RunOrigin, id: b.id, scan_id: (b.scan_id as string | null | undefined) ?? null,
      finished_at: (b.finished_at as string | null | undefined) ?? null,
      ...(b.identity_unverified === true ? { identity_unverified: true } : {}) };
    return b.mode === 'options'
      ? { ...head, mode: 'options', card: optionsCard(b.card) }
      : { ...head, mode: 'stocks', card: stockCard(b.card) };
  } catch (e) {
    if (e instanceof BadShape) return null;
    throw e;
  }
}

/** One candidate's read-only trade card (404 = replaced scan, no run or unavailable: "gone"). */
export async function fetchCard(source: CardSource): Promise<CardResult<TradeCardView>> {
  if (!CARD_SYMBOL.test(source.symbol)) return { status: 'unavailable' };
  const symbol = encodeURIComponent(source.symbol);
  switch (source.kind) {
    case 'manual':
      if ((source.mode !== 'options' && source.mode !== 'stocks') || !SCAN_ID.test(source.scanId)) {
        return { status: 'unavailable' };
      }
      return readOrGone(await request(`/manual/${source.mode}/${source.scanId}/card/${symbol}`), parseCard);
    case 'job':
      if (!JOB_ID.test(source.jobId)) return { status: 'unavailable' };
      return readOrGone(await request(`/${source.jobId}/card/${symbol}`), parseCard);
    case 'scheduled':
      if (!RUN_ID.test(source.runId)) return { status: 'unavailable' };
      return readOrGone(await request(`/scheduled/${source.runId}/card/${symbol}`), parseCard);
    default:
      return { status: 'unavailable' };
  }
}

function written(reply: Reply | null): WriteResult {
  if (!reply) return { status: 'offline' };
  return reply.ok ? { status: 'ok' } : { status: 'unavailable' };
}

/** Starts the saved scan: one POST with its entry id. */
export async function startJob(entryId: string): Promise<WriteResult> {
  const reply = await request('', { body: { entry_id: entryId } });
  if (reply?.status === 409) {
    const detail = isRecord(reply.body) && isRecord(reply.body.detail) ? reply.body.detail : null;
    return { status: 'conflict', existingId: typeof detail?.existing_id === 'string' ? detail.existing_id : null };
  }
  return written(reply);
}

/** Cancels a queued or running job: one POST, no body. */
export async function cancelJob(id: string): Promise<WriteResult> {
  if (!JOB_ID.test(id)) return { status: 'unavailable' };
  return written(await request(`/${id}/cancel`, {}));
}
