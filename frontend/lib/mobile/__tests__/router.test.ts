import { TABS, chartHash, parseRoute, scanJobHash, scanRunHash } from '../router';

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
