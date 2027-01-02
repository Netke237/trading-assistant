/**
 * #1121 (938-T3): the manual run paths and the schedule resolver send the same
 * horizon contract. The goldens below are today's bodies, written by hand.
 */
import { createElement } from 'react';
import { render, renderHook, screen, fireEvent, cleanup, act } from '@testing-library/react';
import { RunScanButton } from '@/components/organisms/RunScanButton';
import { api } from '@/lib/api';
import { runStockScanWithContinuation } from '@/lib/stockScan';
import { resolveProfileToScanRequest } from '@/lib/scanScheduleResolve';
import { useCurrentScanReportInputs } from '@/lib/currentScanReportInputs';
import { applySearchProfile } from '@/lib/searchProfileSnapshot';
import { useScanStore } from '@/lib/scanStore';
import { useUniverseStore } from '@/lib/universeStore';
import { useScanParamsStore, SCAN_PARAM_DEFAULTS } from '@/lib/scanParamsStore';
import { useSettingsStore, DEFAULT_CONFIDENCE_GATE, DEFAULT_FUNDAMENTALS_GATE, DEFAULT_SPREADS } from '@/lib/settingsStore';
import { useRiskStore } from '@/lib/riskStore';
import { useAlertStore } from '@/lib/alertStore';
import type { HorizonKey } from '@/lib/horizonPresets';
import type { SearchProfile } from '@/types/searchProfile';

jest.mock('@/lib/api', () => ({
  api: {
    postScanBody: jest.fn(),
    postStockScan: jest.fn(),
    getLastScanStatus: jest.fn(),
    getLastStockScanStatus: jest.fn(),
  },
  getLastDataRefresh: jest.fn(() => Promise.resolve({ last_refresh: null })),
  API_BASE_URL: 'http://localhost:8000',
}));
jest.mock('next/navigation', () => ({ useRouter: () => ({ push: jest.fn() }) }));

const postOptions = api.postScanBody as jest.Mock;
const postStocks = api.postStockScan as jest.Mock;
type Mode = 'options' | 'stocks';
type Range = [HorizonKey, number, number];

const RANGES: Range[] = [
  ['Intraday', 0, 2], ['Swing', 5, 15], ['Position', 15, 45], ['Quarterly', 45, 60],
  ['SemiAnnual', 90, 105], ['Annual', 165, 200], ['Custom', 10, 30], ['Custom', 60, 185],
];

function profile(mode: Mode, [horizonPreset, holdMin, holdMax]: Range, extra: Partial<SearchProfile> = {}): SearchProfile {
  return {
    id: 'p', name: 'P', mode, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
    universe: { pick: 'SP500', customRaw: '', minPriceRaw: '', maxPriceRaw: '', minCapRaw: '', maxCapRaw: '', capUnit: 'B' },
    direction: 'Bullish', horizonPreset, holdMin, holdMax, scanOverrides: {},
    scanSettings: {
      confidenceGate: { ...DEFAULT_CONFIDENCE_GATE },
      ...(mode === 'options'
        ? { fundamentalsGate: { ...DEFAULT_FUNDAMENTALS_GATE }, shortlistMaxCandidates: 10, spreads: { ...DEFAULT_SPREADS } }
        : {}),
    },
    ...(mode === 'stocks' ? { strategy: 'pullback_ema', strategyParams: { ...SCAN_PARAM_DEFAULTS } } : {}),
    ...extra,
  };
}

function setContext(horizonPreset: string, holdMin: number, holdMax: number, horizon: string) {
  useScanStore.setState({
    context: { universe: 'SP500', direction: 'Bullish', horizon, horizonPreset: horizonPreset as HorizonKey, holdMin, holdMax },
  });
}

async function manualBody(mode: Mode) {
  postOptions.mockClear();
  postStocks.mockClear();
  if (mode === 'stocks') {
    await act(async () => { await runStockScanWithContinuation('pullback_ema'); });
    return postStocks.mock.calls[0][0];
  }
  useScanStore.setState({ screenerMode: 'options', scanState: 'IDLE' });
  render(createElement(RunScanButton));
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Run scan' })); });
  cleanup();
  return postOptions.mock.calls[0][0];
}

beforeEach(() => {
  jest.clearAllMocks();
  postOptions.mockResolvedValue({ scan_id: 'o', timestamp: '2026-01-01T00:00:00', candidates: [], rejected: [] });
  postStocks.mockResolvedValue({ scan_id: 's', timestamp: '2026-01-01T00:00:00', candidates: [], rejected: [] });
  (api.getLastScanStatus as jest.Mock).mockResolvedValue({ status: 'idle', updated_at: null });
  (api.getLastStockScanStatus as jest.Mock).mockResolvedValue({ status: 'idle', updated_at: null, strategy: null });
  useUniverseStore.setState({ pick: 'SP500', customRaw: '', minPriceRaw: '', maxPriceRaw: '', minCapRaw: '', maxCapRaw: '', capUnit: 'B' });
  useScanStore.setState({ context: null, scanOverrides: {}, scanState: 'IDLE', screenerMode: 'options', activeStrategy: 'pullback_ema' });
  useScanParamsStore.setState({ ...SCAN_PARAM_DEFAULTS });
  useSettingsStore.setState({
    confidenceGate: { ...DEFAULT_CONFIDENCE_GATE }, fundamentalsGate: { ...DEFAULT_FUNDAMENTALS_GATE },
    shortlistMaxCandidates: 10, spreads: { ...DEFAULT_SPREADS },
  });
  useRiskStore.setState((s) => ({ riskStatus: 'ready', limits: { ...s.limits, portfolioValue: 100_000, maxLossPerTradePct: 0.02 } }));
  useAlertStore.setState({ toasts: [] } as never);
});

it('a profile and the same live state give identical horizon fields in both modes', async () => {
  for (const mode of ['options', 'stocks'] as const) {
    for (const range of RANGES) {
      const p = profile(mode, range);
      applySearchProfile(p);
      // A display label that disagrees with the structured choice: the
      // structured fields decide, not the label.
      const ctx = useScanStore.getState().context!;
      useScanStore.setState({ context: { ...ctx, horizon: ctx.horizon.startsWith('Swing') ? 'Position (1–6m)' : 'Swing (1–6m)' } });
      useScanStore.setState({ activeStrategy: 'pullback_ema' });
      const scheduled = resolveProfileToScanRequest(p);
      expect(scheduled.horizon_settings).toMatchObject({ horizon_preset: range[0], hold_min_days: range[1], hold_max_days: range[2] });
      expect(await manualBody(mode)).toEqual(scheduled);
    }
  }
});

// [preset, min, max, scoring horizon, stocks params_horizon, ATR target]
const GOLDENS: [HorizonKey, number, number, string, string | null, number][] = [
  ['Intraday', 0, 2, 'Intraday', null, 2.0],
  ['Swing', 5, 15, 'Swing', 'Swing', 3.0],
  ['Position', 15, 45, 'Position', 'Position', 2.5],
  ['Quarterly', 45, 60, 'Position', 'Quarterly', 2.5],
  ['SemiAnnual', 90, 105, 'Position', 'SemiAnnual', 2.5],
  ['Annual', 165, 200, 'Position', 'Annual', 2.5],
  ['Custom', 10, 30, 'Position', 'Swing', 2.5],
  ['Custom', 60, 185, 'Position', 'Annual', 2.5],
];

function todaysBody(mode: Mode, preset: string, min: number, max: number, horizon: string, params: string | null, target: number) {
  if (mode === 'options') {
    return {
      cap_filter_units_version: 1, universe: ['SP500'], direction: 'Bullish', horizon, horizon_preset: preset,
      hold_min_days: min, hold_max_days: max, overrides: { shortlist_max_candidates: 10 },
      confidence_caution_below: 50, confidence_reject_below: 35,
      confidence_atr_mult_target: target, confidence_atr_mult_stop: 1.5,
      fundamentals_enabled: true, fundamentals_caution_below: 45, fundamentals_reject_below: 30, fundamentals_de_reject: 3.0,
      spread_width: 5, short_leg_delta: 0.3, iv_rank_threshold: 50, iv_abs_threshold: 50, min_credit: 0.5, max_debit_pct: 40,
    };
  }
  return {
    universe: ['SP500'], direction: 'Bullish', horizon, strategy: 'pullback_ema', pullback_require_reversal: false,
    ...(params ? { params_horizon: params } : {}),
    bt_min_trades: 5, bt_min_win_rate: 0.45, account_size: 100_000, risk_pct: 0.02,
    shortlist_max_candidates: 10, overrides: {},
    confidence_atr_mult_target: target, confidence_atr_mult_stop: 1.5, hold_max_days: max,
  };
}

it('an old profile resolves to today\'s body plus only horizon_settings', async () => {
  for (const mode of ['options', 'stocks'] as const) {
    for (const [preset, min, max, horizon, params, target] of GOLDENS) {
      const p = profile(mode, [preset, min, max]);
      applySearchProfile(p);
      useScanStore.setState({ activeStrategy: 'pullback_ema' });
      const golden = todaysBody(mode, preset, min, max, horizon, params, target);
      const block = {
        contract_version: 1, horizon_preset: preset, hold_min_days: min, hold_max_days: max, horizon,
        // The block's params_horizon is the tuned one, in both modes.
        params_horizon: params, engine_settings: { version: 1, engine: 'Classic' },
      };
      for (const body of [resolveProfileToScanRequest(p), await manualBody(mode)]) {
        const { horizon_settings, ...legacy } = body;
        expect(legacy).toEqual(golden);
        expect(horizon_settings).toEqual(block);
      }
    }
  }
});

it('a pending-engine profile can be neither applied nor scheduled; an off-range or unknown-preset profile keeps today\'s body with no block', () => {
  const refused: [Range, Partial<SearchProfile>][] = [
    [['Swing', 5, 15], { engineSettings: { version: 1, engine: 'Enhanced' } }],
    [['Swing', 5, 15], { engineSettings: { version: 1, engine: 'Comparison' } }],
    [['Swing', 5, 15], { engineSettings: { version: 2, engine: 'Classic' } }],
    // An unreadable horizon must not hide a pending engine.
    [['Position', 60, 185], { engineSettings: { version: 1, engine: 'Enhanced' } }],
  ];
  const stores = () => [useUniverseStore.getState(), useScanStore.getState(), useSettingsStore.getState(), useScanParamsStore.getState()];
  for (const mode of ['options', 'stocks'] as const) {
    for (const [range, extra] of refused) {
      const p = profile(mode, range, extra);
      const before = stores();
      expect(() => applySearchProfile({ ...p, universe: { ...p.universe, pick: 'NDX100' } })).toThrow(expect.objectContaining({ name: 'HorizonInputError' }));
      expect(stores()).toStrictEqual(before);
      expect(() => resolveProfileToScanRequest(p)).toThrow(expect.objectContaining({ name: 'HorizonInputError' }));
    }
  }
  // [range, scoring horizon, stocks params_horizon, ATR target]
  const legacy: [Range, string, string | null, number][] = [
    [['Position', 60, 185], 'Position', 'Position', 2.5],
    [['Monthly' as HorizonKey, 5, 15], 'Swing', null, 3.0],
  ];
  for (const mode of ['options', 'stocks'] as const) {
    for (const [[preset, min, max], horizon, params, target] of legacy) {
      const p = profile(mode, [preset, min, max]);
      applySearchProfile(p);
      expect(useScanStore.getState().context).toEqual({
        universe: 'SP500', direction: 'Bullish', horizon: `${horizon} (${min}–${max}d)`,
        horizonPreset: preset, holdMin: min, holdMax: max,
      });
      const body = resolveProfileToScanRequest(p);
      expect(body).toEqual(todaysBody(mode, preset, min, max, horizon, params, target));
      expect(body).not.toHaveProperty('horizon_settings');
    }
  }
});

it('the current-controls inputs carry the block for a readable context', () => {
  setContext('Position', 15, 45, 'Position (15–45d)');
  for (const category of ['options', 'stocks'] as const) {
    const { result } = renderHook(() => useCurrentScanReportInputs(category));
    expect(result.current?.horizon_settings).toMatchObject({ horizon_preset: 'Position', hold_min_days: 15, hold_max_days: 45 });
  }
});

it('a stocks scan with no context sends no hold, params_horizon or block', async () => {
  const body = await manualBody('stocks');
  const { hold_max_days: _hold, ...golden } = todaysBody('stocks', 'Swing', 5, 15, 'Swing', null, 3.0) as Record<string, unknown>;
  expect(body).toEqual(golden);
  expect(body.hold_max_days).toBeUndefined();
  expect(body).not.toHaveProperty('params_horizon');
  expect(body).not.toHaveProperty('horizon_settings');
});

it('an unreadable live horizon keeps today\'s legacy body with no block and no new message', async () => {
  // [context preset, min, max, label] → today's [mode body fields]
  const cases = [
    { ctx: ['Monthly', 5, 15], options: ['Monthly', 5, 15, 'Swing', null, 3.0], stocks: [15, 'Swing', null, 3.0] },
    { ctx: ['Swing', 5, 16], options: ['Swing', 5, 16, 'Swing', null, 3.0], stocks: [16, 'Swing', 'Swing', 3.0] },
    { ctx: ['Custom', 4.5, 20.4], options: ['Custom', 5, 20, 'Position', null, 2.5], stocks: [20, 'Swing', 'Swing', 3.0] },
  ] as const;
  for (const c of cases) {
    // The stocks path still reads the label, as today.
    setContext(c.ctx[0], c.ctx[1], c.ctx[2], 'Swing (5–15d)');
    const [preset, min, max, horizon, , target] = c.options;
    const options = await manualBody('options');
    expect(options).toEqual(todaysBody('options', preset, min, max, horizon, null, target));
    expect(options).not.toHaveProperty('horizon_settings');

    const [holdMax, label, params, stockTarget] = c.stocks;
    useScanStore.setState({ activeStrategy: 'pullback_ema' });
    const stocks = await manualBody('stocks');
    expect(stocks).toEqual(todaysBody('stocks', preset, min, holdMax, label, params, stockTarget));
    expect(stocks).not.toHaveProperty('horizon_settings');
    expect(useScanStore.getState().stockScanError).toBeNull();
  }
  expect(useAlertStore.getState().toasts).toEqual([]);
});
