/*
 * Rebuild a ScanContext from the request a scan result records
 * (ScanResult.request_context, STEP3-PARAM-REACH).
 *
 * A result restored from GET /api/scan/last into a browser with no persisted
 * ScanContext used to leave `context` null, and Steps 5-7 then read the
 * defaults: Bullish (so Step 6 fetched CALLS for a bearish scan's puts), Swing,
 * and no hold days (so Step 6 graded without the scan's DTE widening). The
 * result now says what it was produced from, and this turns that into the
 * same ScanContext Step 3's syncToStore would have written.
 */
import type { Direction } from '@/types/domain';
import { isValidUniverse } from './universeResolution';
import type { ScanContext, ScanRequestContext } from './scanStore';
import { HORIZON_PRESETS, horizonDisplayString, sanitizeHoldDays, type HorizonKey, type ScoringHorizon } from './horizonPresets';

const SCORING: readonly ScoringHorizon[] = ['Intraday', 'Swing', 'Position'];

/** Caption used when a record names no usable universe. */
const DEFAULT_UNIVERSE = 'SP500';

export function universeCaptionFromRequest(u: unknown): string {
  if (!Array.isArray(u) || u.length === 0) return DEFAULT_UNIVERSE;
  if (u.length === 1 && typeof u[0] === 'string' && isValidUniverse(u[0]) && u[0] !== 'Custom' && u[0] !== 'Watchlist') {
    return u[0];
  }
  return 'Custom';
}

function isWholeDay(v: unknown): v is number {
  return typeof v === 'number' && Number.isInteger(v) && v >= 0;
}

/** null when the record is missing or unusable -- the caller then leaves the
 *  context as it is (null), exactly as before the scan recorded it. */
export function contextFromScanRequest(rc: ScanRequestContext | null | undefined): ScanContext | null {
  if (!rc || typeof rc !== 'object') return null;
  if (rc.direction !== 'Bullish' && rc.direction !== 'Bearish') return null;
  if (!SCORING.includes(rc.horizon as ScoringHorizon)) return null;
  const scoring = rc.horizon as ScoringHorizon;

  // Hold days are required: Step 6 widens its DTE grading by them, so a
  // context with invented hold days would grade differently from a scan that
  // had none. Every UI scan sends them (RunScanButton, schedules replay it).
  if (!(isWholeDay(rc.hold_min_days) && isWholeDay(rc.hold_max_days)
        && rc.hold_max_days >= rc.hold_min_days)) return null;
  // So is a known preset key: Step 7 sends it to recompute-plan and
  // first-passage as horizon_preset, and a guessed one would reprice at a
  // horizon the scan never used. Every UI scan sends one.
  if (!HORIZON_PRESETS.some((p) => p.key === rc.horizon_preset)) return null;
  const horizonPreset = rc.horizon_preset as HorizonKey;
  const holdMin = rc.hold_min_days;
  const holdMax = rc.hold_max_days;

  // A caption of what the saved scan covered. Since UNIVERSE-PICK-STATE no
  // scan reader uses context.universe (they read universeStore.pick), so
  // restoring it can no longer move a later scan, and it need not claim SP500
  // for a scan that was not SP500: one recorded preset key is reported as is;
  // an explicit symbol list is reported as 'Custom'; anything else falls back.
  const universe = universeCaptionFromRequest(rc.universe);

  return {
    universe,
    direction: rc.direction as Direction,
    horizon: horizonDisplayString(scoring, holdMin, holdMax),
    horizonPreset,
    holdMin,
    holdMax,
  };
}

/** False when a context and a recorded request disagree on anything Steps
 *  5-7 read from the context: direction, preset, or hold days. The universe
 *  is deliberately not compared: context.universe is only a caption, the scan
 *  universe is universeStore.pick (UNIVERSE-PICK-STATE). Used to keep a
 *  result restored from the backend from sitting under a context it was not
 *  produced for -- the rule setContext enforces by clearing the result. A
 *  result without a record (from before 2026-10-02) cannot be checked and
 *  counts as matching, which is how it was treated before. */
export function resultMatchesContext(
  rc: ScanRequestContext | null | undefined,
  ctx: Pick<ScanContext, 'direction' | 'horizonPreset' | 'holdMin' | 'holdMax'> | null | undefined,
): boolean {
  if (!rc || !ctx) return true;
  if (rc.direction !== ctx.direction) return false;
  if (rc.horizon_preset != null && ctx.horizonPreset != null && rc.horizon_preset !== ctx.horizonPreset) return false;
  // Against the SANITISED context hold days: that is what every options scan
  // posts (resolveOptionsScanRequest), and a persisted context can hold
  // unrounded or inverted values (see sanitizeHoldDays).
  const hold = sanitizeHoldDays(ctx.holdMin, ctx.holdMax);
  if (rc.hold_min_days != null && rc.hold_min_days !== hold.hold_min_days) return false;
  if (rc.hold_max_days != null && rc.hold_max_days !== hold.hold_max_days) return false;
  return true;
}
