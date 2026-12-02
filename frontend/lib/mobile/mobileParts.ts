/**
 * The parts of the phone app's data (MOBILE-P1b B4, #762): one GET each, and a
 * parser that refuses any body of another shape.
 *
 * `parse` keeps only the fields listed here. For the offline parts its result
 * is what the snapshot stores, so it must accept its own output.
 */
import type { DataSourceInfo, RiskSettings } from '@/lib/api';
import type { ConfigHealthReport } from '@/lib/configHealth';
import type {
  AlertItem, ContractGrading, MarketRegime, PortfolioPosition, WatchlistRow,
} from '@/types/domain';
import type { Status } from '@/lib/status';

export type MobilePosition = PortfolioPosition;
export type MobileWatchRow = Pick<WatchlistRow, 'symbol' | 'company' | 'price' | 'direction' | 'score' | 'status'>;
export interface MobileWatchedContract { contract_id: string; grading: ContractGrading | null }
export type MobileRegime = Pick<MarketRegime, 'overall' | 'headline' | 'metrics'>;
export interface MobileScanCandidate { symbol: string; price: number; stockScore: number; status: Status }
export interface MobileLastScan { timestamp: string; candidates: MobileScanCandidate[] }
export type MobileAlert = Pick<AlertItem, 'id' | 'kind' | 'symbol' | 'reason' | 'timestamp' | 'recId' | 'alertType'>;
export type MobileRisk = Required<Pick<RiskSettings,
  'premiumStopPct' | 'portfolioValue' | 'maxSinglePositionPct' | 'maxLossPerTradePct' | 'maxTotalExposurePct'
  | 'maxSingleStockPositionPct' | 'maxTotalStockExposurePct' | 'maxConcurrentPositions' | 'maxDailyRecommendations'>>;
/** Whether each channel is configured. The addresses are never kept. */
export interface MobileAlertDelivery { gmail: boolean; telegram: boolean }
export interface MobilePasskey { id: string; label: string; createdAt: string; lastUsedAt: string | null }

export interface PartData {
  positions: MobilePosition[];
  watchlist: MobileWatchRow[];
  watchedContracts: MobileWatchedContract[];
  regime: MobileRegime;
  lastScan: MobileLastScan;
  alerts: MobileAlert[];
  health: { status: 'ok' };
  configHealth: ConfigHealthReport;
  dataSources: DataSourceInfo[];
  risk: MobileRisk;
  alertDelivery: MobileAlertDelivery;
  passkeys: MobilePasskey[];
}

export type PartName = keyof PartData;

export const PART_NAMES: readonly PartName[] = [
  'positions', 'watchlist', 'watchedContracts', 'regime', 'lastScan', 'alerts',
  'health', 'configHealth', 'dataSources', 'risk', 'alertDelivery', 'passkeys',
];

/** The only parts kept for offline use. Everything else lives in memory. */
export const SNAPSHOT_PARTS = [
  'positions', 'watchlist', 'watchedContracts', 'regime', 'lastScan', 'alerts',
] as const;
export type SnapshotPartName = (typeof SNAPSHOT_PARTS)[number];

export const isSnapshotPart = (name: string): name is SnapshotPartName =>
  (SNAPSHOT_PARTS as readonly string[]).includes(name);

/** For "<part> as of <time>". */
export const PART_LABEL: Record<PartName, string> = {
  positions: 'Positions',
  watchlist: 'Watchlist',
  watchedContracts: 'Watched contracts',
  regime: 'Regime',
  lastScan: 'Last scan',
  alerts: 'Alerts',
  health: 'Backend',
  configHealth: 'Config health',
  dataSources: 'Data sources',
  risk: 'Risk limits',
  alertDelivery: 'Alert delivery',
  passkeys: 'Passkeys',
};

const ALERTS_KEPT = 50;

// ── checks ──────────────────────────────────────────────────────────────────

type Check<T> = (value: unknown) => T;

function refuse(what: string): never {
  throw new Error(`unexpected answer: ${what}`);
}

const object: Check<Record<string, unknown>> = (v) =>
  typeof v === 'object' && v !== null && !Array.isArray(v) ? (v as Record<string, unknown>) : refuse('object');
const text: Check<string> = (v) => (typeof v === 'string' ? v : refuse('text'));
const num: Check<number> = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : refuse('number'));
const flag: Check<boolean> = (v) => (typeof v === 'boolean' ? v : refuse('flag'));
const oneOf = <T extends string>(...allowed: T[]): Check<T> => (v) =>
  (allowed as unknown[]).includes(v) ? (v as T) : refuse(allowed.join('|'));
/** Absent counts as null. */
const nullable = <T>(check: Check<T>): Check<T | null> => (v) => (v === null || v === undefined ? null : check(v));
const list = <T>(check: Check<T>): Check<T[]> => (v) => (Array.isArray(v) ? v.map((x) => check(x)) : refuse('list'));

const status = oneOf<Status>('PASS', 'CAUTION', 'REJECT', 'PENDING', 'NO_DATA');
const direction = oneOf('Bullish', 'Bearish');

// ── parts ───────────────────────────────────────────────────────────────────

/** A position as GET /api/portfolio sends it, cut to what the phone shows. */
const position = (v: unknown) => {
  const p = object(v);
  return {
    recId: text(p.recId),
    symbol: text(p.symbol),
    contract: text(p.contract),
    direction: direction(p.direction),
    entryPrice: num(p.entryPrice),
    qty: num(p.qty),
    entryDate: text(p.entryDate),
    stop: nullable(num)(p.stop),
    structuralStop: nullable(num)(p.structuralStop),
    currentPrice: num(p.currentPrice),
    currentStockPrice: nullable(num)(p.currentStockPrice),
    entryStockPrice: nullable(num)(p.entryStockPrice),
    pnlDollar: num(p.pnlDollar),
    pnlPct: num(p.pnlPct),
    quoteUnavailable: flag(p.quoteUnavailable),
    delta: nullable(num)(p.delta),
    theta: nullable(num)(p.theta),
    dteTotal: nullable(num)(p.dteTotal),
    dteRemaining: nullable(num)(p.dteRemaining),
    targets: list(object)(p.targets ?? []),
  };
};

/** The desktop's row shape, so that lib/portfolioTotals.ts applies unchanged. */
function toPosition(p: ReturnType<typeof position>): MobilePosition {
  const stop = (v: number | null) => (v !== null && v > 0 ? v : null);
  return {
    recId: p.recId,
    symbol: p.symbol,
    contract: p.contract,
    direction: p.direction,
    entryPrice: p.entryPrice,
    entryStockPrice: p.contract.endsWith('|STOCK') ? p.entryPrice : p.entryStockPrice,
    contracts: p.qty,
    entryDate: p.entryDate,
    expiry: p.contract.split('|')[2] ?? '',
    stop: stop(p.stop),
    structuralStop: stop(p.structuralStop),
    currentPrice: p.currentPrice,
    currentStockPrice: p.currentStockPrice ?? undefined,
    pnlDollar: p.pnlDollar,
    pnlPct: p.pnlPct,
    quoteUnavailable: p.quoteUnavailable,
    delta: p.delta ?? undefined,
    theta: p.theta ?? undefined,
    dteTotal: p.dteTotal ?? 0,
    dteRemaining: p.dteRemaining ?? 0,
    targets: p.targets as unknown as MobilePosition['targets'],
    status: 'PENDING',
  };
}

const watchRow: Check<MobileWatchRow> = (v) => {
  const r = object(v);
  return {
    symbol: text(r.symbol),
    company: text(r.company),
    price: num(r.price),
    direction: direction(r.direction),
    score: num(r.score),
    status: status(r.status),
  };
};

const grading: Check<ContractGrading> = (v) => {
  const g = object(v);
  const rules = nullable(object)(g.contract_rules);
  if (rules) Object.values(rules).forEach(num);
  return {
    contract_rules: rules as Record<string, number> | null,
    hold_min_days: nullable(num)(g.hold_min_days),
    hold_max_days: nullable(num)(g.hold_max_days),
    stock_score: nullable(num)(g.stock_score),
  };
};

const watchedContract: Check<MobileWatchedContract> = (v) => {
  const c = object(v);
  return { contract_id: text(c.contract_id), grading: nullable(grading)(c.grading) };
};

const regime: Check<MobileRegime> = (v) => {
  const r = object(v);
  return {
    overall: status(r.overall),
    headline: text(r.headline),
    metrics: list((x) => {
      const m = object(x);
      const trend = nullable(oneOf('up', 'flat', 'down'))(m.trend);
      return { label: text(m.label), value: text(m.value), status: status(m.status), ...(trend ? { trend } : {}) };
    })(r.metrics),
  };
};

/** "No scan" (`null`) is refused like any other non-answer. */
const lastScan: Check<MobileLastScan> = (v) => {
  const s = object(v);
  const timestamp = text(s.timestamp);
  if (!Number.isFinite(Date.parse(timestamp))) refuse('scan time');
  return {
    timestamp,
    candidates: list((x) => {
      const c = object(x);
      return { symbol: text(c.symbol), price: num(c.price), stockScore: num(c.stockScore), status: status(c.status) };
    })(s.candidates),
  };
};

const alert: Check<MobileAlert> = (v) => {
  const a = object(v);
  return {
    id: text(a.id),
    kind: oneOf('Info', 'Action', 'Critical')(a.kind),
    symbol: text(a.symbol),
    reason: text(a.reason),
    timestamp: text(a.timestamp),
    recId: text(a.recId),
    alertType: text(a.alertType) as MobileAlert['alertType'],
  };
};

/**
 * As strict as lib/configHealth.ts `parseConfigHealth` on what decides "green".
 * Not imported: that module pulls in a desktop store.
 */
const configHealth: Check<ConfigHealthReport> = (v) => {
  const r = object(v);
  const finding = (x: unknown) => {
    const e = object(x);
    return { file: text(e.file), path: text(e.path), message: text(e.message) };
  };
  const report: ConfigHealthReport = {
    ok: flag(r.ok),
    checked: list(text)(r.checked),
    not_checked: list(text)(r.not_checked),
    pid: num(r.pid),
    errors: list((x) => ({ ...finding(x), blocks: text(object(x).blocks) }))(r.errors),
    warnings: list(finding)(r.warnings),
    stale: list(finding)(r.stale),
    delivery: list((x) => {
      const d = object(x);
      return {
        channel: text(d.channel),
        state: oneOf('failing', 'unverified', 'unreadable')(d.state),
        reason: text(d.reason),
        at: num(d.at),
      };
    })(r.delivery),
  };
  const clean = !report.errors.length && !report.warnings.length && !report.stale.length;
  if (report.ok !== clean) refuse('ok contradicts the findings');
  if (report.ok && !report.checked.length) refuse('ok with nothing checked');
  return report;
};

const dataSource: Check<DataSourceInfo> = (v) => {
  const s = object(v);
  return {
    id: text(s.id),
    label: text(s.label),
    status: oneOf('connected', 'degraded', 'down', 'unconfigured')(s.status),
    provides: list(text)(s.provides),
    detail: nullable(text)(s.detail),
  };
};

const risk: Check<MobileRisk> = (v) => {
  const r = object(v);
  return {
    premiumStopPct: num(r.premiumStopPct),
    portfolioValue: num(r.portfolioValue),
    maxSinglePositionPct: num(r.maxSinglePositionPct),
    maxLossPerTradePct: num(r.maxLossPerTradePct),
    maxTotalExposurePct: num(r.maxTotalExposurePct),
    maxSingleStockPositionPct: num(r.maxSingleStockPositionPct),
    maxTotalStockExposurePct: num(r.maxTotalStockExposurePct),
    maxConcurrentPositions: num(r.maxConcurrentPositions),
    maxDailyRecommendations: num(r.maxDailyRecommendations),
  };
};

/**
 * GET /settings/notifications. "Configured" = enabled with a recipient saved;
 * the server does not say whether a password or bot token is set.
 */
const alertDelivery: Check<MobileAlertDelivery> = (v) => {
  const body = object(v);
  const configured = (channel: unknown, recipient: 'to' | 'chat_id') => {
    const c = object(channel);
    const to = nullable(text)(c[recipient]);
    return flag(c.enabled) && !!to?.trim();
  };
  return { gmail: configured(body.gmail, 'to'), telegram: configured(body.telegram, 'chat_id') };
};

const passkey: Check<MobilePasskey> = (v) => {
  const k = object(v);
  return {
    id: text(k.id),
    label: text(k.label),
    createdAt: text(k.createdAt),
    lastUsedAt: nullable(text)(k.lastUsedAt),
  };
};

interface Part {
  path: string;
  parse: Check<unknown>;
  /** What the screens get, when it differs from what `parse` returns. */
  view?: (stored: unknown) => unknown;
}

export const PARTS: Record<PartName, Part> = {
  positions: {
    path: '/api/portfolio',
    parse: list(position),
    view: (stored) => (stored as ReturnType<typeof position>[]).map(toPosition),
  },
  watchlist: { path: '/api/watchlist', parse: list(watchRow) },
  watchedContracts: { path: '/api/watched-contracts/detail', parse: list(watchedContract) },
  regime: { path: '/api/regime', parse: regime },
  lastScan: { path: '/api/scan/last', parse: lastScan },
  alerts: { path: '/api/alerts', parse: (v) => list(alert)(v).slice(-ALERTS_KEPT) },
  health: { path: '/health', parse: (v) => ({ status: oneOf('ok')(object(v).status) }) },
  configHealth: { path: '/api/config/health', parse: configHealth },
  dataSources: { path: '/api/data-sources', parse: list(dataSource) },
  risk: { path: '/settings/risk', parse: risk },
  alertDelivery: { path: '/settings/notifications', parse: alertDelivery },
  passkeys: { path: '/api/mobile-auth/passkeys', parse: list(passkey) },
};
