/*
 * Single source of truth for the holding-horizon presets.
 *
 * The button expresses a HOLDING PERIOD. The contract DTE window is derived from
 * it as `hold * DTE_HOLDING_MULTIPLIER`. The backend performs the authoritative
 * derivation (and the expiry selection) and returns the enforced window in
 * ScanResult.dte_window — the preview below is for display only, before a scan
 * has run.
 */

export type HorizonKey =
  | 'Intraday' | 'Swing' | 'Position'
  | 'Quarterly' | 'SemiAnnual' | 'Annual'
  | 'Custom';

/** The three horizons the backend scorer understands. */
export type ScoringHorizon = 'Intraday' | 'Swing' | 'Position';

export interface HorizonPreset {
  key:            HorizonKey;
  label:          string;
  hint:           string;
  holdMin:        number;
  holdMax:        number;
  scoringHorizon: ScoringHorizon;
}

/** Kept in sync with backend/config/contract_rules.yaml: dte_holding_multiplier.
 *  Display-only — the backend is authoritative and echoes the enforced window
 *  back in ScanResult.dte_window. If the two ever drift, only the preview text
 *  shown before a scan runs is affected, not enforcement. */
export const DTE_HOLDING_MULTIPLIER = 2.0;
export const DTE_EXIT_BUFFER_DAYS = 21;
export const DTE_MIN_WINDOW_SPAN_DAYS = 35;

export const HORIZON_PRESETS: HorizonPreset[] = [
  { key: 'Intraday',   label: 'Intraday',    hint: '0–2 days',     holdMin: 0,   holdMax: 2,   scoringHorizon: 'Intraday' },
  { key: 'Swing',      label: 'Swing',       hint: '5–15 days',    holdMin: 5,   holdMax: 15,  scoringHorizon: 'Swing'    },
  { key: 'Position',   label: 'Position',    hint: '15–45 days',   holdMin: 15,  holdMax: 45,  scoringHorizon: 'Position' },
  { key: 'Quarterly',  label: 'Quarterly',   hint: '45–60 days',   holdMin: 45,  holdMax: 60,  scoringHorizon: 'Position' },
  { key: 'SemiAnnual', label: 'Semi-annual', hint: '90–105 days',  holdMin: 90,  holdMax: 105, scoringHorizon: 'Position' },
  { key: 'Annual',     label: 'Annual',      hint: '165–200 days', holdMin: 165, holdMax: 200, scoringHorizon: 'Position' },
  { key: 'Custom',     label: 'Custom',      hint: 'Set range',    holdMin: 5,   holdMax: 15,  scoringHorizon: 'Swing'    },
];

export function presetByKey(key: HorizonKey): HorizonPreset {
  const found = HORIZON_PRESETS.find((p) => p.key === key);
  return found ?? HORIZON_PRESETS[1];   // Swing
}

/** Custom has no fixed scoring horizon — derive it from the upper hold bound. */
export function scoringHorizonForHold(holdMax: number): ScoringHorizon {
  if (holdMax <= 4)  return 'Intraday';
  if (holdMax <= 20) return 'Swing';
  return 'Position';
}

/**
 * Which row of PARAM_DEFAULTS_PER_HORIZON (frontend/lib/executionParamDefaults.ts)
 * to read for a given horizon selection. Custom has no fixed row of its own — it
 * must resolve to whichever scoring horizon the current hold-days range actually
 * falls into, same boundaries as scoringHorizonForHold. Every other key passes
 * through unchanged, preserving its own distinct table row (e.g. Quarterly stays
 * Quarterly, even though it happens to share values with Position today).
 */
export function resolveParamsHorizon(hz: HorizonKey, holdMax: number): HorizonKey {
  return hz === 'Custom' ? scoringHorizonForHold(holdMax) : hz;
}

/** A holding period with its own backend strategy parameters (STOCKS-HORIZON-T1).
 *  Same names and order as backend app/services/horizon_profiles.py TUNED_HORIZONS. */
export type TunedHorizon = 'Swing' | 'Position' | 'Quarterly' | 'SemiAnnual' | 'Annual';
export const TUNED_HORIZONS: readonly TunedHorizon[] = ['Swing', 'Position', 'Quarterly', 'SemiAnnual', 'Annual'];

/**
 * Which tuned horizon's strategy parameters a stock scan reads (the request's
 * `params_horizon`). A tuned preset is itself; Intraday has none; Custom has
 * none when its hold scores as Intraday, else the tuned horizon whose preset
 * holdMax is nearest `holdMax` (a tie goes to the shorter horizon). Mirrors
 * backend horizon_profiles.tuned_params_horizon. Deliberately separate from
 * resolveParamsHorizon, which feeds the options parameter table.
 */
export function tunedParamsHorizon(hz: HorizonKey, holdMax: number): TunedHorizon | null {
  if ((TUNED_HORIZONS as readonly string[]).includes(hz)) return hz as TunedHorizon;
  if (hz !== 'Custom' || scoringHorizonForHold(holdMax) === 'Intraday') return null;
  let best: TunedHorizon = TUNED_HORIZONS[0];
  for (const h of TUNED_HORIZONS.slice(1)) {
    if (Math.abs(holdMax - presetByKey(h).holdMax) < Math.abs(holdMax - presetByKey(best).holdMax)) best = h;
  }
  return best;
}

/**
 * Display-only preview of the window the backend will enforce.
 * Mirrors backend/app/scoring/dte_window.py exactly.
 */
export function previewDteWindow(holdMin: number, holdMax: number): [number, number] {
  const lo = Math.max(1, Math.round(holdMin * DTE_HOLDING_MULTIPLIER), holdMax + DTE_EXIT_BUFFER_DAYS);
  const hi = Math.max(lo + DTE_MIN_WINDOW_SPAN_DAYS, Math.round(holdMax * DTE_HOLDING_MULTIPLIER));
  return [lo, hi];
}

/**
 * The derived display string kept on ScanContext.horizon for backward
 * compatibility with the ~19 read sites (including stock-mode) that expect a
 * string starting with one of 'Intraday' | 'Swing' | 'Position'.
 */
export function horizonDisplayString(scoringHorizon: ScoringHorizon, holdMin: number, holdMax: number): string {
  return `${scoringHorizon} (${holdMin}–${holdMax}d)`;
}

/** Upgrade a v9 stringly-typed horizon ("Custom (60–185d)") to structured state. */
export function migrateLegacyHorizon(horizon: string | undefined): {
  horizonPreset: HorizonKey; holdMin: number; holdMax: number;
} {
  if (horizon?.startsWith('Custom')) {
    const m = horizon.match(/(\d+)\s*[–-]\s*(\d+)/);
    if (m) return { horizonPreset: 'Custom', holdMin: Number(m[1]), holdMax: Number(m[2]) };
    return { horizonPreset: 'Custom', holdMin: 5, holdMax: 15 };
  }
  for (const p of HORIZON_PRESETS) {
    if (p.key !== 'Custom' && horizon?.startsWith(p.key)) {
      return { horizonPreset: p.key, holdMin: p.holdMin, holdMax: p.holdMax };
    }
  }
  const swing = presetByKey('Swing');
  return { horizonPreset: 'Swing', holdMin: swing.holdMin, holdMax: swing.holdMax };
}

/**
 * Round and order-clamp hold days right before they leave the browser (postScan /
 * getContracts). The Step 3 range inputs already round on every keystroke, but a
 * value read straight from a persisted store (e.g. a stale entry written before
 * that input-level rounding existed) could still carry a non-integer or inverted
 * pair — hold_min_days/hold_max_days are strict ints on both backend endpoints,
 * so an unrounded value here would 422 instead of just displaying wrong.
 */
export function sanitizeHoldDays(holdMin: number, holdMax: number): { hold_min_days: number; hold_max_days: number } {
  const lo = Math.max(0, Math.round(holdMin));
  const hi = Math.max(lo, Math.round(holdMax));
  return { hold_min_days: lo, hold_max_days: hi };
}

/** The scoring horizon behind a display label like "Position (45–60d)".
 *
 * The same ternary is written inline in five places today (step-4-ranking,
 * step-5-vol-events, the step-7 context rail, cardToRow, ScanLog). This is the
 * shared version — new callers use it; the existing five are deliberately left
 * alone rather than refactored as a side effect of an unrelated feature. */
export function scoringHorizonFromLabel(label: string | null | undefined): ScoringHorizon {
  if (label?.startsWith('Intraday')) return 'Intraday';
  if (label?.startsWith('Position')) return 'Position';
  return 'Swing';
}

/*
 * The horizon contract (#938): the horizon choice and the engine settings of a
 * run, checked once and frozen. The wire block is mirrored by the backend; both
 * sides test against backend/tests/fixtures/horizon_contract_cases.json.
 */

export type EngineKind = 'Classic' | 'Enhanced' | 'Comparison';

export const ENGINE_SETTINGS_VERSION = 1;
export const HORIZON_CONTRACT_VERSION = 1;

export interface EngineSettings {
  readonly version: number;
  readonly engine:  EngineKind;
}

/** What a profile with no engine settings runs. */
export const DEFAULT_ENGINE_SETTINGS: EngineSettings = Object.freeze({
  version: ENGINE_SETTINGS_VERSION,
  engine:  'Classic',
});

export interface ResolvedHorizon {
  readonly contractVersion:      number;
  readonly preset:               HorizonKey;
  readonly holdMin:              number;
  readonly holdMax:              number;
  readonly scoringHorizon:       ScoringHorizon;
  /** Row of the options parameter defaults table; it has no wire field. */
  readonly optionsParamsHorizon: HorizonKey;
  readonly tunedParamsHorizon:   TunedHorizon | null;
  readonly engine:               EngineSettings;
}

export type HorizonInputErrorCode =
  | 'unknown_preset' | 'invalid_hold' | 'preset_hold_mismatch'
  | 'engine_pending' | 'engine_version_unknown';

export class HorizonInputError extends Error {
  readonly code: HorizonInputErrorCode;

  constructor(code: HorizonInputErrorCode, message: string) {
    super(message);
    this.name = 'HorizonInputError';
    this.code = code;
  }
}

export function isHorizonKey(value: unknown): value is HorizonKey {
  return HORIZON_PRESETS.some((p) => p.key === value);
}

function isHoldDays(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0;
}

/** A missing block is Classic. Only a well-formed version-1 Classic block can run. */
export function resolveEngineSettings(block: unknown): EngineSettings {
  if (block === undefined) return DEFAULT_ENGINE_SETTINGS;
  if (typeof block === 'object' && block !== null) {
    const { version, engine, ...extra } = block as Record<string, unknown>;
    if (version === ENGINE_SETTINGS_VERSION && Object.keys(extra).length === 0) {
      if (engine === 'Classic') return DEFAULT_ENGINE_SETTINGS;
      if (engine === 'Enhanced' || engine === 'Comparison') {
        throw new HorizonInputError('engine_pending', `The ${engine} engine is not available yet. Only Classic can run.`);
      }
    }
  }
  throw new HorizonInputError('engine_version_unknown', 'These engine settings cannot be read by this version of the app.');
}

/**
 * Check a horizon choice and derive every horizon field a request carries.
 * Throws HorizonInputError instead of falling back or rounding. A SearchProfile
 * and a ScanContext both fit the input.
 */
export function resolveHorizon(input: {
  horizonPreset:   unknown;
  holdMin:         unknown;
  holdMax:         unknown;
  engineSettings?: unknown;
}): ResolvedHorizon {
  const { horizonPreset: preset, holdMin, holdMax } = input;
  if (!isHorizonKey(preset)) {
    throw new HorizonInputError('unknown_preset', 'The holding horizon is not one this app knows.');
  }
  if (!isHoldDays(holdMin) || !isHoldDays(holdMax) || holdMin > holdMax) {
    throw new HorizonInputError('invalid_hold', 'The holding period must be whole days, from 0 up, with the minimum not above the maximum.');
  }
  const fixed = presetByKey(preset);
  if (preset !== 'Custom' && (holdMin !== fixed.holdMin || holdMax !== fixed.holdMax)) {
    throw new HorizonInputError('preset_hold_mismatch', `The ${fixed.label} horizon holds ${fixed.hint}.`);
  }
  const optionsParamsHorizon = resolveParamsHorizon(preset, holdMax);
  return Object.freeze({
    contractVersion: HORIZON_CONTRACT_VERSION,
    preset,
    holdMin,
    holdMax,
    scoringHorizon: presetByKey(optionsParamsHorizon).scoringHorizon,
    optionsParamsHorizon,
    tunedParamsHorizon: tunedParamsHorizon(preset, holdMax),
    engine: resolveEngineSettings(input.engineSettings),
  });
}

/** resolveHorizon for the request paths: `undefined` when the horizon cannot
 *  be read, and they then send their legacy fields with no block. A pending or
 *  unknown engine still throws, whatever the horizon fields hold. */
export function readHorizon(input: Parameters<typeof resolveHorizon>[0]): ResolvedHorizon | undefined {
  resolveEngineSettings(input.engineSettings);
  try {
    return resolveHorizon(input);
  } catch (err) {
    if (err instanceof HorizonInputError) return undefined;
    throw err;
  }
}

export type HorizonSettingsWire = ReturnType<typeof horizonSettingsWire>;

/** The `horizon_settings` request block for a resolved horizon. */
export function horizonSettingsWire(r: ResolvedHorizon) {
  return {
    contract_version: r.contractVersion,
    horizon_preset:   r.preset,
    hold_min_days:    r.holdMin,
    hold_max_days:    r.holdMax,
    horizon:          r.scoringHorizon,
    params_horizon:   r.tunedParamsHorizon,
    engine_settings:  { version: r.engine.version, engine: r.engine.engine },
  };
}
