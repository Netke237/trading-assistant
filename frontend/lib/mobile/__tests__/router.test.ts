import {
  TABS, cardHash, chartHash, orderHash, orderListHash, orderStatusHash, parseRoute, scanJobHash, scanManualHash, scanRunHash,
} from '../router';
import type { OrderRef } from '../phoneOrders';
import type { CardSource } from '../scanJobs';

const ID = 'a1'.repeat(16);
/** A scheduled run's id: canonical lowercase uuid text. */
const RUN = '0f1e2d3c-4b5a-4697-8a8b-9c0d1e2f3a4b';

describe('parseRoute', () => {
  it.each(['home', 'portfolio', 'watch', 'scan', 'more', 'enrol'] as const)('reads #/%s', (screen) => {
    expect(parseRoute(`#/${screen}`)).toEqual({ screen });
  });

  it('reads a chart symbol, upper-cased and URL-decoded', () => {
    expect(parseRoute('#/chart/AAPL')).toEqual({ screen: 'chart', symbol: 'AAPL' });
    expect(parseRoute('#/chart/brk.b')).toEqual({ screen: 'chart', symbol: 'BRK.B' });
    expect(parseRoute('#/chart/%5ESPX')).toEqual({ screen: 'chart', symbol: '^SPX' });
  });

  it.each([
    '', '#', '#/', '#/nope', '#/chart', '#/chart/', '#/chart/%E0%A4%A', '#/chart/a%2Fb', '#/chart/A?x=1', '#/home/extra',
    '#/scan/', '#/scan/abc', `#/scan/${ID.toUpperCase()}`, `#/scan/${ID}0`, `#/scan/${ID.slice(1)}`,
    `#/scan/${ID}/x`, '#/scan/%2e%2e', `#/scan/${ID}?x=1`,
    // Scheduled runs (MOBILE-SCHEDULED-RESULTS): only the canonical lowercase uuid, nothing around it.
    '#/scan/scheduled', '#/scan/scheduled/', `#/scan/${RUN}`, `#/scan/scheduled/${RUN.toUpperCase()}`,
    `#/scan/scheduled/${RUN.slice(1)}`, `#/scan/scheduled/${RUN}0`, `#/scan/scheduled/${RUN.replace(/-/g, '')}`,
    `#/scan/scheduled/${ID}`, `#/scan/scheduled/${RUN}/x`, `#/scan/scheduled/${RUN}/`, `#/scan/scheduled/${RUN}?x=1`,
    `#/scan/Scheduled/${RUN}`, `#/scan/sched/${RUN}`, `#/scan/${ID}/${RUN}`, `#/scheduled/${RUN}`,
    `#/home/scheduled/${RUN}`, `#/scan/scheduled/%30f1e2d3c-4b5a-4697-8a8b-9c0d1e2f3a4b`,
  ])(
    'falls back to home for "%s"',
    (hash) => { expect(parseRoute(hash)).toEqual({ screen: 'home' }); },
  );

  it('builds a chart hash it can read back', () => {
    expect(parseRoute(chartHash('^SPX'))).toEqual({ screen: 'chart', symbol: '^SPX' });
  });

  it('reads a scan job only by its 32 lowercase hex id', () => {
    expect(parseRoute(`#/scan/${ID}`)).toEqual({ screen: 'scan-job', jobId: ID });
    expect(parseRoute(scanJobHash(ID))).toEqual({ screen: 'scan-job', jobId: ID });
  });

  it('reads a scheduled run only by its canonical lowercase uuid, and builds that hash', () => {
    expect(parseRoute(`#/scan/scheduled/${RUN}`)).toEqual({ screen: 'scan-run', runId: RUN });
    expect(scanRunHash(RUN)).toBe(`#/scan/scheduled/${RUN}`);
    expect(parseRoute(scanRunHash(RUN))).toEqual({ screen: 'scan-run', runId: RUN });
  });

  it('registers the five tabs, each pointing at its own screen', () => {
    expect(TABS.map((t) => t.screen)).toEqual(['home', 'portfolio', 'watch', 'scan', 'more']);
    for (const tab of TABS) expect(parseRoute(tab.hash)).toEqual({ screen: tab.screen });
  });
});

describe('manual runs and trade cards', () => {
  const SCAN = '20261201-ab12cd34';
  const home = { screen: 'home' };

  it('reads #/scan/manual/<mode> and builds it', () => {
    expect(parseRoute('#/scan/manual/options')).toEqual({ screen: 'scan-manual', mode: 'options' });
    expect(parseRoute('#/scan/manual/stocks')).toEqual({ screen: 'scan-manual', mode: 'stocks' });
    expect(scanManualHash('stocks')).toBe('#/scan/manual/stocks');
    expect(parseRoute(scanManualHash('options'))).toEqual({ screen: 'scan-manual', mode: 'options' });
  });

  it('reads #/scan/manual/income, which has no trade card', () => {
    expect(parseRoute('#/scan/manual/income')).toEqual({ screen: 'scan-manual', mode: 'income' });
    expect(parseRoute(scanManualHash('income'))).toEqual({ screen: 'scan-manual', mode: 'income' });
    for (const hash of ['#/scan/manual/income/', `#/scan/manual/income/${SCAN}`, `#/scan/manual/income/${SCAN}/AAPL`]) {
      expect(parseRoute(hash)).toEqual(home);
    }
  });

  const sources: CardSource[] = [
    { kind: 'manual', mode: 'options', scanId: SCAN, symbol: 'AAPL' },
    { kind: 'manual', mode: 'stocks', scanId: 'REC-20261201-AB12CD34', symbol: 'BRK.B' },
    { kind: 'job', jobId: ID, symbol: 'AAPL' },
    { kind: 'scheduled', runId: RUN, symbol: 'A^B' },
  ];

  it.each(sources)('round-trips the card hash of %j', (source) => {
    expect(parseRoute(cardHash(source))).toEqual({ screen: 'scan-card', source });
  });

  it('builds exact card hashes, encoding the symbol', () => {
    expect(cardHash(sources[0])).toBe(`#/scan/manual/options/${SCAN}/AAPL`);
    expect(cardHash(sources[2])).toBe(`#/scan/${ID}/AAPL`);
    expect(cardHash(sources[3])).toBe(`#/scan/scheduled/${RUN}/A%5EB`);
  });

  it('keeps the list routes as they were', () => {
    expect(parseRoute(`#/scan/${ID}`)).toEqual({ screen: 'scan-job', jobId: ID });
    expect(parseRoute(`#/scan/scheduled/${RUN}`)).toEqual({ screen: 'scan-run', runId: RUN });
  });

  it.each([
    '#/scan/manual', '#/scan/manual/', '#/scan/manual/bonds', '#/scan/manual/options/', '#/scan/manual/options/x y/AAPL',
    `#/scan/manual/options/${SCAN}`, `#/scan/manual/options/${SCAN}/aapl`, `#/scan/manual/options/${SCAN}/AAPL/x`,
    `#/scan/manual/options/${'a'.repeat(65)}/AAPL`, `#/scan/manual/options/${SCAN}/1ABC`, `#/scan/manual/options/${SCAN}/%E0`,
    `#/scan/manual/options/${SCAN}/${'A'.repeat(16)}`, `#/scan/manual/options/${SCAN}/`,
    `#/scan/${ID}/`, `#/scan/${ID}/aapl`, `#/scan/${ID}/AAPL/x`, `#/scan/${ID.toUpperCase()}/AAPL`, `#/scan/${'a'.repeat(31)}/AAPL`,
    `#/scan/scheduled/${RUN}/`, `#/scan/scheduled/${RUN}/aapl`, `#/scan/scheduled/${RUN}/AAPL/x`,
    `#/scan/scheduled/${RUN.toUpperCase()}/AAPL`, '#/scan/scheduled/AAPL', '#/scan/scheduled/x/AAPL',
    '#/scan/manual/options/..%2F/AAPL',
  ])('sends %s to Home', (hash) => {
    expect(parseRoute(hash)).toEqual(home);
  });
});

describe('phone order routes (MOBILE-P3-PAPER-TRADE T6)', () => {
  const SCAN = '20261201-ab12cd34';
  const REC = 'REC-1765450000000-AB12';
  const refs: OrderRef[] = [
    { origin: 'manual', id: SCAN, symbol: 'AAPL' },
    { origin: 'phone', id: ID, symbol: 'BRK.B' },
    { origin: 'schedule', id: RUN, symbol: 'A^B' },
  ];

  it.each(refs)('round-trips every step of %j', (ref) => {
    for (const step of ['card', 'exit', 'contract', 'review'] as const) {
      expect(parseRoute(orderHash(ref, step))).toEqual({ screen: 'order', order: ref, step });
    }
  });

  it('builds the hashes of the plan', () => {
    expect(orderHash(refs[1])).toBe(`#/order/phone/${ID}/BRK.B`);
    expect(orderHash(refs[2], 'exit')).toBe(`#/order/schedule/${RUN}/A%5EB/exit`);
    expect(orderStatusHash(REC)).toBe(`#/order/status/${REC}`);
    expect(parseRoute(orderStatusHash(REC))).toEqual({ screen: 'order-status', recId: REC });
  });

  it('has a list of the phone orders', () => {
    expect(orderListHash()).toBe('#/order/list');
    expect(parseRoute('#/order/list')).toEqual({ screen: 'order-list' });
    expect(parseRoute('#/order/list/x')).toEqual({ screen: 'home' });
  });

  it.each([
    '#/order', '#/order/', '#/order/phone', `#/order/phone/${ID}`, `#/order/phone/${ID}/aapl`,
    `#/order/phone/${RUN}/AAPL`, `#/order/schedule/${ID}/AAPL`, `#/order/manual/x y/AAPL`,
    `#/order/other/${ID}/AAPL`, `#/order/phone/${ID}/AAPL/x`, `#/order/phone/${ID}/AAPL/card`,
    `#/order/phone/${ID}/AAPL/exit/x`, '#/order/status', '#/order/status/REC-1-AB12', `#/order/status/${REC}/x`,
  ])('sends %s to Home', (hash) => {
    expect(parseRoute(hash)).toEqual({ screen: 'home' });
  });
});
