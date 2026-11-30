import { DEFAULT_CONFIDENCE_GATE, migrateSettings, useSettingsStore } from '@/lib/settingsStore';
import { buildStockScanRequestBody, type ResolvedStockScanContext } from '@/lib/resolveStockScanRequest';
import { SCAN_PARAM_DEFAULTS } from '@/lib/scanParamsStore';
import { useRiskStore } from '@/lib/riskStore';
beforeEach(() => { useRiskStore.setState({ riskStatus: 'ready' }); });

/*
 * STOCKS-HORIZON-T2 (T2-E, decision Q5): the per-symbol confidence thresholds are an OPTIONAL filter
 * for Stocks, default OFF; the pooled cell verdict decides PASS. The enough-data check is the
 * backend's and stays on. Persisted-store change: version bump + migrate.
 */
const ctx = (gate: typeof DEFAULT_CONFIDENCE_GATE): ResolvedStockScanContext => ({
  universe: ['SP500'], direction: 'Bullish', horizon: 'Swing', strategy: 'pullback_ema',
  params: { ...SCAN_PARAM_DEFAULTS }, paramsHorizon: null, requireReversal: false, scanOverrides: {},
  confidenceGate: gate, accountSize: 50_000, riskPct: 0.01, holdMinDays: 5, holdMaxDays: 15,
});

describe('Stocks confidence filter', () => {
  it('is off by default', () => {
    expect(DEFAULT_CONFIDENCE_GATE.stocksFilterEnabled).toBe(false);
    expect(useSettingsStore.getState().confidenceGate.stocksFilterEnabled).toBe(false);
  });

  it('off: the Stocks scan sends no confidence thresholds even though the gate is enabled (Options keeps it)', () => {
    const body = buildStockScanRequestBody(ctx({ ...DEFAULT_CONFIDENCE_GATE, enabled: true, stocksFilterEnabled: false }));
    expect(body.confidence_caution_below).toBeUndefined();
    expect(body.confidence_reject_below).toBeUndefined();
  });

  it('on and enabled: sends the thresholds', () => {
    const body = buildStockScanRequestBody(ctx({ ...DEFAULT_CONFIDENCE_GATE, enabled: true, stocksFilterEnabled: true, cautionBelow: 55, rejectBelow: 30 }));
    expect(body.confidence_caution_below).toBe(55);
    expect(body.confidence_reject_below).toBe(30);
  });

  it('on but the gate disabled: sends nothing', () => {
    const body = buildStockScanRequestBody(ctx({ ...DEFAULT_CONFIDENCE_GATE, enabled: false, stocksFilterEnabled: true }));
    expect(body.confidence_caution_below).toBeUndefined();
  });

  it('a gate saved before this field (no stocksFilterEnabled) behaves as off', () => {
    const { stocksFilterEnabled: _omit, ...legacy } = DEFAULT_CONFIDENCE_GATE;
    void _omit;
    const body = buildStockScanRequestBody(ctx(legacy as typeof DEFAULT_CONFIDENCE_GATE));
    expect(body.confidence_caution_below).toBeUndefined();
  });

  it('the ATR barriers are still sent: they shape the backtest, not the filter', () => {
    const body = buildStockScanRequestBody(ctx(DEFAULT_CONFIDENCE_GATE));
    expect(typeof body.confidence_atr_mult_target).toBe('number');
  });
});

describe('persisted settings store', () => {
  it('is persisted at version 25', () => {
    expect(useSettingsStore.persist.getOptions().version).toBe(25);
  });

  it('migrates a v24 gate: turns the Stocks filter off and keeps the user thresholds', () => {
    const v24 = { confidenceGate: { enabled: true, cautionBelow: 61, rejectBelow: 22, atrMult: DEFAULT_CONFIDENCE_GATE.atrMult } };
    const next = migrateSettings(v24, 24);
    expect(next.confidenceGate).toMatchObject({ enabled: true, cautionBelow: 61, rejectBelow: 22, stocksFilterEnabled: false });
  });

  it('migrating a version below 25 never leaves the filter on', () => {
    const next = migrateSettings({ confidenceGate: { ...DEFAULT_CONFIDENCE_GATE, stocksFilterEnabled: true } }, 24);
    expect(next.confidenceGate.stocksFilterEnabled).toBe(false);
  });

  it('a v25 state is left as saved', () => {
    const v25 = { confidenceGate: { ...DEFAULT_CONFIDENCE_GATE, stocksFilterEnabled: true } };
    expect(migrateSettings(v25, 25).confidenceGate.stocksFilterEnabled).toBe(true);
  });
});
