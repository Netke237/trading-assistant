import { migrateSearchProfiles, parseLegacySearchProfiles } from '../searchProfilesStore';

const baseProfile = {
  id: 'saved',
  name: 'Saved',
  mode: 'options' as const,
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
  universe: {
    pick: 'SP500' as const,
    customRaw: '',
    minPriceRaw: '',
    maxPriceRaw: '',
    minCapRaw: '',
    maxCapRaw: '',
    capUnit: 'B' as const,
  },
  direction: 'Bullish' as const,
  horizonPreset: 'Swing' as const,
  holdMin: 5,
  holdMax: 15,
  scanOverrides: {},
  scanSettings: {
    confidenceGate: {
      enabled: true,
      cautionBelow: 50,
      rejectBelow: 35,
      atrMult: {
        intraday: { target: 2.0, stop: 1.5 },
        swing: { target: 3.0, stop: 1.5 },
        position: { target: 2.5, stop: 1.5 },
      },
    },
  },
};

describe('AREA3 target migration through the legacy parse', () => {
  const payload = (version: number, scanOverrides: Record<string, number>) =>
    JSON.stringify({ version, state: { profiles: [{ ...baseProfile, scanOverrides }] } });

  it.each([1, 2, 3])('migrates v%i preserving other values and reports the dropped targets', (version) => {
    const raw = payload(version, {
      rr_bullish_target_pct: 0.12, rr_bearish_target_pct: 0.08,
      rr_bullish_invalidation_pct: 0.04, rr_target_r_multiple: 3, fast_ema: 11,
    });
    const parsed = parseLegacySearchProfiles(raw);
    expect(parsed.unrepresentable).toBeUndefined();
    expect(parsed.items[0]).toMatchObject({
      id: 'saved', name: 'Saved', scanOverrides: { rr_bullish_invalidation_pct: 0.04, rr_target_r_multiple: 3, fast_ema: 11 },
    });
    const overrides = parsed.items[0].scanOverrides;
    expect(overrides).not.toHaveProperty('rr_bullish_target_pct');
    expect(overrides).not.toHaveProperty('rr_bearish_target_pct');
    expect(migrateSearchProfiles(JSON.parse(raw).state, version).legacyTargetPctDropped).toBe(true);
  });

  it('default percentages need no notice', () => {
    const raw = payload(3, { rr_bullish_target_pct: 0.08, rr_bearish_target_pct: 0.08 });
    expect(migrateSearchProfiles(JSON.parse(raw).state, 3).legacyTargetPctDropped).toBe(false);
  });

  it('a v5 payload is not migrated again', () => {
    const raw = payload(5, { rr_bullish_target_pct: 0.12 });
    expect(migrateSearchProfiles(JSON.parse(raw).state, 5).legacyTargetPctDropped).toBe(false);
  });
});
