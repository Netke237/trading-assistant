import { openTotals } from '@/lib/portfolioTotals';
import { PARTS, PART_NAMES, SNAPSHOT_PARTS, type PartName } from '@/lib/mobile/mobileParts';
import { PATHS, wire, wirePosition } from '../../../__mocks__/mobileDataFakes';

const read = (name: PartName, body: unknown): unknown => {
  const stored = PARTS[name].parse(body);
  return PARTS[name].view ? PARTS[name].view!(stored) : stored;
};

it('has one GET path per part', () => {
  expect(Object.fromEntries(PART_NAMES.map((n) => [n, PARTS[n].path]))).toEqual(PATHS);
});

it('keeps only the listed parts for offline use', () => {
  expect([...SNAPSHOT_PARTS].sort()).toEqual(
    ['alerts', 'lastScan', 'positions', 'regime', 'watchedContracts', 'watchlist']);
});

it.each(PART_NAMES)('%s accepts the backend body', (name) => {
  expect(() => read(name, wire[name])).not.toThrow();
});

it.each(PART_NAMES)('%s refuses null, an error object and a wrong shape', (name) => {
  for (const body of [null, undefined, '<html>', 42, { detail: 'Internal Server Error' }, [{}]]) {
    expect(() => PARTS[name].parse(body)).toThrow();
  }
});

it.each(SNAPSHOT_PARTS)('%s: what is stored parses again to the same', (name) => {
  const stored = PARTS[name].parse(wire[name]);
  expect(PARTS[name].parse(JSON.parse(JSON.stringify(stored)))).toEqual(stored);
});

describe('positions', () => {
  it('maps the wire row so that the shared totals count the contracts', () => {
    const rows = read('positions', [wirePosition()]) as Parameters<typeof openTotals>[0];
    expect(rows[0]).toMatchObject({ contracts: 3, expiry: '2027-01-15', stop: 180, currentPrice: 6, pnlDollar: 300 });
    const totals = openTotals(rows);
    expect(totals).toMatchObject({ openPnL: 300, deployed: 1800, costBasis: 1500, quoted: 1, unquoted: 0 });
  });

  it('keeps the no-quote flag, and treats a non-positive stop as unset', () => {
    const [row] = read('positions', [
      wirePosition({ quoteUnavailable: true, currentPrice: 0, pnlDollar: 0, pnlPct: 0, stop: 0 }),
    ]) as Array<{ quoteUnavailable: boolean; stop: number | null }>;
    expect(row.quoteUnavailable).toBe(true);
    expect(row.stop).toBeNull();
  });

  it.each(['recId', 'symbol', 'contract', 'direction', 'entryPrice', 'qty', 'currentPrice', 'pnlDollar',
    'pnlPct', 'quoteUnavailable'])('refuses the whole list when one row lacks %s', (field) => {
    expect(() => PARTS.positions.parse([wirePosition(), wirePosition({ [field]: undefined })])).toThrow();
  });
});

it('accepts an empty list for the list parts', () => {
  for (const name of ['positions', 'watchlist', 'watchedContracts', 'alerts', 'dataSources', 'passkeys'] as const) {
    expect(read(name, [])).toEqual([]);
  }
});

it('keeps the last 50 alerts', () => {
  const many = Array.from({ length: 60 }, (_, i) => ({ ...wire.alerts[0], id: `a${i}` }));
  const kept = read('alerts', many) as Array<{ id: string }>;
  expect(kept).toHaveLength(50);
  expect(kept[0].id).toBe('a10');
  expect(kept[49].id).toBe('a59');
});

it('keeps from the last scan only its time and the four row numbers', () => {
  expect(read('lastScan', wire.lastScan)).toEqual({
    timestamp: wire.lastScan.timestamp,
    candidates: [{ symbol: 'AAPL', price: 205.5, stockScore: 82, status: 'PASS' }],
  });
  expect(() => PARTS.lastScan.parse({ ...wire.lastScan, timestamp: 'yesterday' })).toThrow();
});

describe('alert delivery', () => {
  it('keeps only whether each channel is configured', () => {
    const out = read('alertDelivery', wire.alertDelivery);
    expect(out).toEqual({ gmail: true, telegram: false });
    expect(JSON.stringify(out)).not.toMatch(/example\.test|123456789/);
  });

  it.each([
    ['disabled', { enabled: false, to: 'a@example.test' }, false],
    ['enabled without a recipient', { enabled: true, to: '' }, false],
    ['enabled with a null recipient', { enabled: true, to: null }, false],
    ['enabled with a recipient', { enabled: true, to: 'a@example.test' }, true],
  ])('reads a %s channel', (_label, gmail, configured) => {
    expect(read('alertDelivery', { gmail, telegram: { enabled: true, chat_id: '1', bot_token: 'secret' } }))
      .toEqual({ gmail: configured, telegram: true });
  });
});

it('refuses risk limits with any limit missing', () => {
  for (const key of ['portfolioValue', 'maxSinglePositionPct', 'maxTotalExposurePct', 'maxDailyRecommendations']) {
    expect(() => PARTS.risk.parse({ ...wire.risk, [key]: undefined })).toThrow();
  }
});

it('refuses a config health report that claims green falsely', () => {
  const clean = wire.configHealth;
  const error = { file: 'risk_rules', path: 'x', message: 'bad', blocks: 'y' };
  expect(() => PARTS.configHealth.parse({ ...clean, errors: [error] })).toThrow();
  expect(() => PARTS.configHealth.parse({ ...clean, checked: [] })).toThrow();
  expect(() => PARTS.configHealth.parse({ ...clean, ok: false, errors: [error] })).not.toThrow();
});

it('refuses a health answer that is not ok', () => {
  expect(() => PARTS.health.parse({ status: 'starting' })).toThrow();
});
