import { isMobilePath } from '../isMobilePath';

describe('isMobilePath', () => {
  it.each(['/m', '/m/', '/m/anything'])('is true for %s', (path) => {
    expect(isMobilePath(path)).toBe(true);
  });

  it.each(['/', '/dashboard', '/mx', '/more', '/watchlist', '/settings/m', ''])('is false for "%s"', (path) => {
    expect(isMobilePath(path)).toBe(false);
  });

  it('is false when there is no router context', () => {
    expect(isMobilePath(null)).toBe(false);
  });
});
