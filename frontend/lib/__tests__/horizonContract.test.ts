/**
 * The frozen horizon contract (#938): one resolver turns a profile's or the live
 * scan's horizon choice into every horizon field a request carries. The known
 * answers live in the golden the backend pytest also reads.
 */
import fs from 'fs';
import path from 'path';
import {
  DEFAULT_ENGINE_SETTINGS,
  ENGINE_SETTINGS_VERSION,
  HORIZON_CONTRACT_VERSION,
  HorizonInputError,
  horizonSettingsWire,
  isHorizonKey,
  resolveHorizon,
} from '../horizonPresets';

const GOLDEN = path.resolve(__dirname, '../../../backend/tests/fixtures/horizon_contract_cases.json');

type Input = Parameters<typeof resolveHorizon>[0];

interface Golden {
  valid: {
    name: string;
    input: Input;
    options_params_horizon: string;
    wire: ReturnType<typeof horizonSettingsWire>;
  }[];
  invalid: { name: string; input: Input; error: string }[];
}

const golden = JSON.parse(fs.readFileSync(GOLDEN, 'utf8')) as Golden;

/** JSON has no NaN: the golden writes it as the string "NaN". */
const revive = (input: Input): Input => ({
  ...input,
  holdMin: input.holdMin === 'NaN' ? NaN : input.holdMin,
  holdMax: input.holdMax === 'NaN' ? NaN : input.holdMax,
});

const of = (horizonPreset: unknown, holdMin: unknown, holdMax: unknown, engineSettings?: unknown) =>
  resolveHorizon({ horizonPreset, holdMin, holdMax, engineSettings });

function codeOf(run: () => unknown): string {
  try {
    run();
  } catch (err) {
    expect(err).toBeInstanceOf(HorizonInputError);
    return (err as HorizonInputError).code;
  }
  throw new Error('expected a HorizonInputError, but the input resolved');
}

describe('resolveHorizon', () => {
  it('resolves each of the six presets to its own identity and Classic bucket', () => {
    const rows = [
      ['Intraday',   0,   2,   'Intraday', 'Intraday',   null],
      ['Swing',      5,   15,  'Swing',    'Swing',      'Swing'],
      ['Position',   15,  45,  'Position', 'Position',   'Position'],
      ['Quarterly',  45,  60,  'Position', 'Quarterly',  'Quarterly'],
      ['SemiAnnual', 90,  105, 'Position', 'SemiAnnual', 'SemiAnnual'],
      ['Annual',     165, 200, 'Position', 'Annual',     'Annual'],
    ] as const;
    for (const [preset, holdMin, holdMax, scoringHorizon, optionsParamsHorizon, tuned] of rows) {
      expect(of(preset, holdMin, holdMax)).toEqual({
        contractVersion: 1,
        preset,
        holdMin,
        holdMax,
        scoringHorizon,
        optionsParamsHorizon,
        tunedParamsHorizon: tuned,
        engine: { version: 1, engine: 'Classic' },
      });
    }
  });

  it('keeps SemiAnnual as SemiAnnual while Classic scores Position', () => {
    const r = of('SemiAnnual', 90, 105);
    expect(r.preset).toBe('SemiAnnual');
    expect(r.scoringHorizon).toBe('Position');
    expect(horizonSettingsWire(r)).toMatchObject({
      horizon_preset: 'SemiAnnual', horizon: 'Position', params_horizon: 'SemiAnnual',
    });
  });

  it('derives Custom from its range', () => {
    const rows = [
      [60, 185, 'Position', 'Position', 'Annual'],
      [10, 30,  'Position', 'Position', 'Swing'],
      [0,  4,   'Intraday', 'Intraday', null],
      [5,  20,  'Swing',    'Swing',    'Swing'],
      [5,  21,  'Position', 'Position', 'Swing'],
    ] as const;
    for (const [holdMin, holdMax, scoringHorizon, optionsParamsHorizon, tuned] of rows) {
      expect(of('Custom', holdMin, holdMax)).toMatchObject({
        preset: 'Custom', holdMin, holdMax, scoringHorizon, optionsParamsHorizon, tunedParamsHorizon: tuned,
      });
    }
  });

  it('refuses unknown presets, unreadable holds and a fixed preset off its range', () => {
    for (const preset of ['Monthly', '', 'swing', undefined, null]) {
      expect(codeOf(() => of(preset, 5, 15))).toBe('unknown_preset');
    }
    const holds: [unknown, unknown][] = [
      [5, NaN], [NaN, 15], [5, Infinity], [-1, 10], [20, 10], [0, 4.5], [4.5, 10], ['5', 15], [5, undefined], [null, 15],
    ];
    for (const [holdMin, holdMax] of holds) {
      expect(codeOf(() => of('Custom', holdMin, holdMax))).toBe('invalid_hold');
    }
    expect(codeOf(() => of('Swing', 5, 16))).toBe('preset_hold_mismatch');
    expect(codeOf(() => of('Swing', 6, 15))).toBe('preset_hold_mismatch');
    expect(isHorizonKey('SemiAnnual')).toBe(true);
    expect(isHorizonKey('Custom')).toBe(true);
    for (const value of ['Semi-annual', 'Monthly', '', 5, null, undefined]) {
      expect(isHorizonKey(value)).toBe(false);
    }
  });

  it('defaults a missing engine block to Classic version 1', () => {
    expect(ENGINE_SETTINGS_VERSION).toBe(1);
    expect(HORIZON_CONTRACT_VERSION).toBe(1);
    expect(DEFAULT_ENGINE_SETTINGS).toEqual({ version: 1, engine: 'Classic' });
    expect(Object.isFrozen(DEFAULT_ENGINE_SETTINGS)).toBe(true);
    const missing = resolveHorizon({ horizonPreset: 'Swing', holdMin: 5, holdMax: 15 });
    expect(missing.engine).toEqual({ version: 1, engine: 'Classic' });
    expect(of('Swing', 5, 15, { version: 1, engine: 'Classic' })).toEqual(missing);
  });

  it('holds Enhanced and Comparison as pending and refuses to resolve them', () => {
    for (const engine of ['Enhanced', 'Comparison']) {
      expect(codeOf(() => of('Swing', 5, 15, { version: 1, engine }))).toBe('engine_pending');
    }
  });

  it('refuses an unknown engine-settings version', () => {
    const blocks: unknown[] = [
      { version: 2, engine: 'Classic' },
      { version: 2, engine: 'Enhanced' },
      { version: '1', engine: 'Classic' },
      { engine: 'Classic' },
      { version: 1 },
      { version: 1, engine: 'Turbo' },
      { version: 1, engine: 'Classic', extra: true },
      null,
      'Classic',
      [],
    ];
    for (const block of blocks) {
      expect(codeOf(() => of('Swing', 5, 15, block))).toBe('engine_version_unknown');
    }
  });

  it('returns a deep-frozen contract that later edits of the input cannot change', () => {
    const profile = {
      horizonPreset: 'Custom', holdMin: 60, holdMax: 185,
      engineSettings: { version: 1, engine: 'Classic' },
    };
    const r = resolveHorizon(profile);
    const before = JSON.parse(JSON.stringify(r)) as unknown;

    expect(() => { (r as { holdMax: number }).holdMax = 1; }).toThrow(TypeError);
    expect(() => { (r.engine as { engine: string }).engine = 'Enhanced'; }).toThrow(TypeError);

    profile.horizonPreset = 'Swing';
    profile.holdMin = 5;
    profile.holdMax = 15;
    profile.engineSettings.engine = 'Enhanced';
    expect(r).toEqual(before);
  });

  it('matches every case in the shared golden, and the wire block is snake_case', () => {
    expect(golden.valid.length).toBeGreaterThan(0);
    expect(golden.invalid.length).toBeGreaterThan(0);
    for (const c of golden.valid) {
      const r = resolveHorizon(c.input);
      expect([c.name, r.optionsParamsHorizon]).toEqual([c.name, c.options_params_horizon]);
      // toStrictEqual on the whole block: a camelCase, missing or extra key fails.
      expect([c.name, horizonSettingsWire(r)]).toStrictEqual([c.name, c.wire]);
    }
    for (const c of golden.invalid) {
      expect([c.name, codeOf(() => resolveHorizon(revive(c.input)))]).toEqual([c.name, c.error]);
    }
  });
});
