import { TABS, chartHash, parseRoute } from '../router';

describe('parseRoute', () => {
  it.each(['home', 'portfolio', 'watch', 'more', 'enrol'] as const)('reads #/%s', (screen) => {
    expect(parseRoute(`#/${screen}`)).toEqual({ screen });
  });

  it('reads a chart symbol, upper-cased and URL-decoded', () => {
    expect(parseRoute('#/chart/AAPL')).toEqual({ screen: 'chart', symbol: 'AAPL' });
    expect(parseRoute('#/chart/brk.b')).toEqual({ screen: 'chart', symbol: 'BRK.B' });
    expect(parseRoute('#/chart/%5ESPX')).toEqual({ screen: 'chart', symbol: '^SPX' });
  });

  it.each(['', '#', '#/', '#/nope', '#/chart', '#/chart/', '#/chart/%E0%A4%A', '#/chart/a%2Fb', '#/chart/A?x=1', '#/home/extra'])(
    'falls back to home for "%s"',
    (hash) => { expect(parseRoute(hash)).toEqual({ screen: 'home' }); },
  );

  it('builds a chart hash it can read back', () => {
    expect(parseRoute(chartHash('^SPX'))).toEqual({ screen: 'chart', symbol: '^SPX' });
  });

  it('registers the four tabs, each pointing at its own screen', () => {
    expect(TABS.map((t) => t.screen)).toEqual(['home', 'portfolio', 'watch', 'more']);
    for (const tab of TABS) expect(parseRoute(tab.hash)).toEqual({ screen: tab.screen });
  });
});
