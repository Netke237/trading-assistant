/**
 * #1122 (938-T4): the existing Step 3 horizon controls, followed through to the
 * manual request (the page's own Run button) and to the scheduled request
 * (the saved snapshot through the schedule resolver). Expected horizon fields
 * are written by hand.
 */
import '@testing-library/jest-dom';
import React from 'react';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import Step3Page from '../page';
import { api } from '@/lib/api';
import { captureCurrentSnapshot } from '@/lib/searchProfileSnapshot';
import { resolveProfileToScanRequest } from '@/lib/scanScheduleResolve';
import { useScanStore } from '@/lib/scanStore';
import { useUniverseStore } from '@/lib/universeStore';
import { useScanParamsStore, SCAN_PARAM_DEFAULTS } from '@/lib/scanParamsStore';
import { useSettingsStore, DEFAULT_CONFIDENCE_GATE, DEFAULT_FUNDAMENTALS_GATE, DEFAULT_SPREADS } from '@/lib/settingsStore';
import { useRiskStore } from '@/lib/riskStore';

jest.mock('next/navigation', () => ({
  useRouter: () => ({ push: jest.fn() }),
  usePathname: () => '/screener/step-3-direction',
}));

jest.mock('@/lib/api', () => ({
  api: {
    postScanBody: jest.fn(),
    postStockScan: jest.fn(),
    getLastScanStatus: jest.fn(),
    getLastStockScanStatus: jest.fn(),
    getLatestScanReport: jest.fn(),
    getRegime: jest.fn(),
  },
  getLastDataRefresh: jest.fn(() => Promise.resolve({ last_refresh: null })),
  API_BASE_URL: 'http://localhost:8000',
}));

const postOptions = api.postScanBody as jest.Mock;
const postStocks = api.postStockScan as jest.Mock;
type Mode = 'options' | 'stocks';
const MODES: Mode[] = ['options', 'stocks'];

interface Expected {
  preset: string;
  min: number;
  max: number;
  horizon: 'Intraday' | 'Swing' | 'Position';
  /** The tuned params_horizon; null when the hold has none. */
  params: string | null;
}

const PRESETS: [label: string, expected: Expected][] = [
  ['Intraday', { preset: 'Intraday', min: 0, max: 2, horizon: 'Intraday', params: null }],
  ['Swing', { preset: 'Swing', min: 5, max: 15, horizon: 'Swing', params: 'Swing' }],
  ['Position', { preset: 'Position', min: 15, max: 45, horizon: 'Position', params: 'Position' }],
  ['Quarterly', { preset: 'Quarterly', min: 45, max: 60, horizon: 'Position', params: 'Quarterly' }],
  ['Semi-annual', { preset: 'SemiAnnual', min: 90, max: 105, horizon: 'Position', params: 'SemiAnnual' }],
  ['Annual', { preset: 'Annual', min: 165, max: 200, horizon: 'Position', params: 'Annual' }],
];

/** Every horizon field a request body carries, and only those it carries. */
function horizonFields(body: Record<string, unknown>) {
  const keys = ['horizon', 'horizon_preset', 'hold_min_days', 'hold_max_days', 'params_horizon', 'horizon_settings'];
  return Object.fromEntries(keys.filter((k) => k in body).map((k) => [k, body[k]]));
}

function expectedFields(mode: Mode, e: Expected) {
  const horizon_settings = {
    contract_version: 1, horizon_preset: e.preset, hold_min_days: e.min, hold_max_days: e.max,
    horizon: e.horizon, params_horizon: e.params, engine_settings: { version: 1, engine: 'Classic' },
  };
  if (mode === 'options') {
    return { horizon: e.horizon, horizon_preset: e.preset, hold_min_days: e.min, hold_max_days: e.max, horizon_settings };
  }
  return {
    horizon: e.horizon, hold_max_days: e.max,
    ...(e.params ? { params_horizon: e.params } : {}), horizon_settings,
  };
}

function openPage(mode: Mode) {
  cleanup();
  useScanStore.setState({
    context: null, scanOverrides: {}, scanState: 'IDLE', scanResult: null,
    screenerMode: mode, activeStrategy: 'pullback_ema',
  });
  render(<Step3Page />);
}

const presetButton = (label: string) => screen.getByRole('button', { name: new RegExp(`^${label}`) });
const pick = (label: string) => fireEvent.click(presetButton(label));
const minInput = () => screen.getByLabelText('Minimum days') as HTMLInputElement;
const maxInput = () => screen.getByLabelText('Maximum days') as HTMLInputElement;
const typeMin = (value: string) => fireEvent.change(minInput(), { target: { value } });
const typeMax = (value: string) => fireEvent.change(maxInput(), { target: { value } });

function expectShown(label: string, min: number, max: number) {
  expect(presetButton(label)).toHaveAttribute('aria-pressed', 'true');
  expect(minInput()).toHaveValue(min);
  expect(maxInput()).toHaveValue(max);
}

async function manualBody(mode: Mode) {
  postOptions.mockClear();
  postStocks.mockClear();
  const post = mode === 'options' ? postOptions : postStocks;
  const name = mode === 'options' ? 'Run scan' : 'Run stock scan';
  await act(async () => { fireEvent.click(screen.getByRole('button', { name })); });
  expect(post).toHaveBeenCalledTimes(1);
  return post.mock.calls[0][0];
}

function scheduledBody(mode: Mode) {
  return resolveProfileToScanRequest({
    ...captureCurrentSnapshot(mode),
    id: 'p', name: 'P', createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
  }) as unknown as Record<string, unknown>;
}

/** Both request paths carry exactly the expected horizon fields. */
async function expectBothRequests(mode: Mode, expected: Expected) {
  expect(horizonFields(scheduledBody(mode))).toStrictEqual(expectedFields(mode, expected));
  expect(horizonFields(await manualBody(mode))).toStrictEqual(expectedFields(mode, expected));
}

beforeEach(() => {
  jest.clearAllMocks();
  postOptions.mockResolvedValue({ scan_id: 'o', timestamp: '2026-01-01T00:00:00', candidates: [], rejected: [] });
  postStocks.mockResolvedValue({ scan_id: 's', timestamp: '2026-01-01T00:00:00', candidates: [], rejected: [] });
  (api.getLastScanStatus as jest.Mock).mockResolvedValue({ status: 'idle', updated_at: null });
  (api.getLastStockScanStatus as jest.Mock).mockResolvedValue({ status: 'idle', updated_at: null, strategy: null });
  (api.getLatestScanReport as jest.Mock).mockReturnValue(new Promise(() => {}));
  (api.getRegime as jest.Mock).mockResolvedValue({ overall: 'PASS', omm: { state: 'Bull' } });
  useUniverseStore.setState({ pick: 'SP500', customRaw: '', minPriceRaw: '', maxPriceRaw: '', minCapRaw: '', maxCapRaw: '', capUnit: 'B' });
  useScanParamsStore.setState({ ...SCAN_PARAM_DEFAULTS });
  useSettingsStore.setState({
    confidenceGate: { ...DEFAULT_CONFIDENCE_GATE }, fundamentalsGate: { ...DEFAULT_FUNDAMENTALS_GATE },
    shortlistMaxCandidates: 10, spreads: { ...DEFAULT_SPREADS },
  });
  useRiskStore.setState((s) => ({ riskStatus: 'ready', limits: { ...s.limits, portfolioValue: 100_000, maxLossPerTradePct: 0.02 } }));
});

it('each preset button gives the manual and the scheduled request the same horizon fields', async () => {
  for (const mode of MODES) {
    openPage(mode);
    for (const [label, expected] of PRESETS) {
      pick(label);
      expectShown(label, expected.min, expected.max);
      await expectBothRequests(mode, expected);
    }
  }
});

it('Custom keeps the previous range, then the typed range, and is range-derived', async () => {
  for (const mode of MODES) {
    openPage(mode);
    pick('Semi-annual');
    pick('Custom');
    expectShown('Custom', 90, 105);
    await expectBothRequests(mode, { preset: 'Custom', min: 90, max: 105, horizon: 'Position', params: 'SemiAnnual' });

    typeMin('60');
    typeMax('185');
    expectShown('Custom', 60, 185);
    await expectBothRequests(mode, { preset: 'Custom', min: 60, max: 185, horizon: 'Position', params: 'Annual' });
  }
});

it('the range inputs clamp, and both resolvers agree on the clamped range', async () => {
  // [typed into, value, min, max, scoring horizon, tuned params], in order from Swing 5–15.
  const steps: [typeof typeMin, string, number, number, Expected['horizon'], string | null][] = [
    [typeMin, '40', 15, 15, 'Swing', 'Swing'],     // a minimum stops at the maximum
    [typeMax, '20.6', 15, 21, 'Position', 'Swing'], // whole days only
    [typeMax, '3', 15, 15, 'Swing', 'Swing'],      // a maximum stops at the minimum
    [typeMin, '-3', 0, 15, 'Swing', 'Swing'],      // never below zero
    [typeMax, '3.4', 0, 3, 'Intraday', null],
  ];
  for (const mode of MODES) {
    openPage(mode);
    pick('Swing');
    pick('Custom');
    for (const [type, value, min, max, horizon, params] of steps) {
      type(value);
      expectShown('Custom', min, max);
      await expectBothRequests(mode, { preset: 'Custom', min, max, horizon, params });
    }
  }
});

it('Reset to defaults clears the overrides and leaves the contract unchanged', async () => {
  for (const mode of MODES) {
    openPage(mode);
    const [label, expected] = PRESETS[3]; // Quarterly: not the page's starting horizon
    pick(label);
    expect(Object.keys(useScanStore.getState().scanOverrides).length).toBeGreaterThan(0);
    const context = useScanStore.getState().context;
    await expectBothRequests(mode, expected);

    fireEvent.click(screen.getByRole('button', { name: /^Execution Parameters/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Reset to defaults' }));

    expect(useScanStore.getState().scanOverrides).toEqual({});
    expect(useScanStore.getState().context).toEqual(context);
    expectShown(label, expected.min, expected.max);
    await expectBothRequests(mode, expected);
  }
});

it('a preset after Custom restores its fixed range', async () => {
  for (const mode of MODES) {
    openPage(mode);
    pick('Swing');
    pick('Custom');
    typeMax('185');
    typeMin('60');
    expectShown('Custom', 60, 185);

    const [label, expected] = PRESETS[2]; // Position
    pick(label);
    expectShown(label, 15, 45);
    expect(minInput()).toBeDisabled();
    expect(maxInput()).toBeDisabled();
    await expectBothRequests(mode, expected);
  }
});

it('Intraday sends no params_horizon and Classic only', async () => {
  for (const mode of MODES) {
    openPage(mode);
    pick('Intraday');
    for (const body of [scheduledBody(mode), await manualBody(mode)]) {
      expect(body).not.toHaveProperty('params_horizon');
      expect(body.horizon_settings).toMatchObject({
        horizon_preset: 'Intraday', params_horizon: null, engine_settings: { version: 1, engine: 'Classic' },
      });
    }
  }
});
