import { TABS, chartHash, parseRoute, scanJobHash } from '../router';

const ID = 'a1'.repeat(16);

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

  it('registers the five tabs, each pointing at its own screen', () => {
    expect(TABS.map((t) => t.screen)).toEqual(['home', 'portfolio', 'watch', 'scan', 'more']);
    for (const tab of TABS) expect(parseRoute(tab.hash)).toEqual({ screen: tab.screen });
  });
});
