/**
 * Audit round 1, F4 (Kenneth 2026-10-03: age it client-side) and F8.
 *
 * `earningsDays` and `earningsVeto` are computed by the backend ONCE, at scan
 * time, against that day's date. The scan result is persisted (scanStore
 * `partialize`), so a card reopened on a later day still carried Monday's
 * distance: a Swing card with earnings 23 days out on Monday (outside the
 * 21-day reject window) still read "23 days" on Thursday, when the print was
 * 20 days out and INSIDE the window, and Place Limit sent it.
 *
 * This ages the distance by the scan's age in WHOLE CALENDAR DAYS
 * (`earningsDays - daysSinceScan`) and judges it against the same window the
 * scan applied (`EarningsWindow`). Step 7's buttons and its `@contextRail`
 * checklist both read this one helper, so the two cannot disagree on a card.
 *
 * EARNINGS-HOLD-TIERS: two zones.
 *
 *  - aged distance < 0: the print may already have passed, so the NEXT date is
 *    unknown -- `unknown` (D4: a single stock is CAUTION and cannot be armed).
 *  - red (`veto`): aged distance < vetoDays. No send, no arm, no fire; pin and
 *    track only with an override. vetoDays is max(reject, hold) for a hold
 *    under 90 days and reject alone from 90 -- see `scanVetoDays`.
 *  - yellow (`hold`): vetoDays <= aged distance < holdCautionDays (holds of 90
 *    days or more only). Everything works except arm.
 *  - a card the backend already flagged stays in at least that zone unless its
 *    aged distance went negative (then it is unknown, above): ageing only
 *    shortens the distance, so it can never clear a flag on its own.
 *
 * NOT COVERED (stated, Phase B): this guards Step 7 only. The backend's own
 * send paths (`POST /api/portfolio`, `/broker/option-order`) do not re-check
 * earnings against today; only the auto-trade fire does (`_apply_event_veto`).
 */
import type { TradeCardData } from '@/types/domain';
import type { PositionCardData } from '@/types/stockDomain';
import { sanitizeHoldDays } from '@/lib/horizonPresets';

/** The sentence every vetoed control on Step 7 carries. */
export const EARNINGS_VETO_MESSAGE = 'Earnings inside the reject window — no send';
/** F8 — why a single stock with no known earnings date cannot be armed: the
 *  auto-trader's own fire-time lookup would refuse every fire of it. */
export const EARNINGS_UNKNOWN_ARM_MESSAGE =
  'Earnings date unknown — auto-trade will not fire a single stock; send it manually after checking the calendar';
/** The yellow zone's sentence (the backend's `EARNINGS_HOLD_TEXT`). */
export const EARNINGS_HOLD_TEXT = 'You will hold through earnings';
/** Why a yellow card cannot be armed or fired. */
export const EARNINGS_HOLD_ARM_MESSAGE = 'Holding through earnings — auto-trade will not fire';
/** A hold of at least this many days splits the earnings gate into red and
 *  yellow (the backend's `LONG_HOLD_DAYS`). */
export const LONG_HOLD_DAYS = 90;

const MS_PER_DAY = 86_400_000;

/** Whole calendar days from the scan's LOCAL date to today's local date.
 *  0 when the timestamp is missing or unreadable (nothing to age by). Never
 *  negative: a clock behind the scan does not lengthen the distance. */
export function daysSinceScan(scanTimestamp: string | null | undefined, now: Date = new Date()): number {
  if (!scanTimestamp) return 0;
  const scanned = new Date(scanTimestamp);
  if (Number.isNaN(scanned.getTime())) return 0;
  const startOf = (d: Date) => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
  return Math.max(0, Math.round((startOf(now) - startOf(scanned)) / MS_PER_DAY));
}

/** The three numbers of the window the scan applied. All keys are required so
 *  a caller cannot silently drop one; the values may be absent. */
export interface EarningsWindow {
  /** `event_window.reject_days` (stocks: `reject_days`). Only picks the red sentence. */
  rejectDays: number | null | undefined;
  /** Red below this: `scanVetoDays` (stocks: `veto_days`). */
  vetoDays: number | null | undefined;
  /** Yellow from `vetoDays` up to below this: `scanHoldCautionDays`
   *  (stocks: `hold_caution_days`). Null = no yellow band. */
  holdCautionDays: number | null | undefined;
}

export type EarningsZone = 'red' | 'yellow' | 'none';

export interface EarningsGate {
  /** Days to earnings as of TODAY (scan value minus the scan's age), or null
   *  when no date is known (including when it aged below zero). */
  daysNow: number | null;
  /** The scan-time value, for display beside an aged one. */
  daysAtScan: number | null;
  /** Calendar days since the scan. */
  ageDays: number;
  /** The red zone as of today: no send, arm or fire (pin and track only with
   *  an override). */
  veto: boolean;
  zone: EarningsZone;
  /** The yellow zone: the position would be held through earnings. */
  hold: boolean;
  /** The sentence to show for red or yellow; null otherwise. */
  reason: string | null;
  /** No known next date: the card says so, or the aged distance went below 0. */
  unknown: boolean;
  /** True only when the aged distance went below zero. */
  passedSinceScan: boolean;
  /** Why the Arm (and Fire now) must be refused, or null. Red, yellow, or (F8)
   *  an unknown date on a single stock. An ETF with an unknown date may be armed. */
  armBlockedReason: string | null;
}

/** The red sentence, chosen from the numbers (mirrors the backend's
 *  `_earnings_reason`). Null when the numbers in hand cannot make a true one. */
function redSentence(days: number | null, window: EarningsWindow): string | null {
  const { rejectDays, vetoDays } = window;
  if (days == null || rejectDays == null) return null;
  if (days < rejectDays) return `Earnings in ${days}d, inside the ${rejectDays}d reject window`;
  if (vetoDays != null && days < vetoDays) return `Earnings in ${days}d, inside your ${vetoDays}d hold`;
  return null;
}

export function earningsGateFor(
  card: Pick<TradeCardData,
    'earningsDays' | 'earningsVeto' | 'earningsUnknown' | 'isEtf' | 'earningsHold' | 'earningsReason'
  > | null | undefined,
  scanTimestamp: string | null | undefined,
  window: EarningsWindow,
  now: Date = new Date(),
): EarningsGate {
  const ageDays = daysSinceScan(scanTimestamp, now);
  const daysAtScan = card?.earningsDays ?? null;
  const aged = daysAtScan != null ? daysAtScan - ageDays : null;
  const passedSinceScan = aged != null && aged < 0;
  const daysNow = aged != null && aged >= 0 ? aged : null;
  const unknown = card?.earningsUnknown === true || passedSinceScan;
  const { vetoDays, holdCautionDays } = window;
  const veto = !passedSinceScan && (
    card?.earningsVeto === true
    || (daysNow != null && vetoDays != null && daysNow < vetoDays)
  );
  const hold = !passedSinceScan && !veto && (
    card?.earningsHold === true
    || (daysNow != null && holdCautionDays != null && daysNow < holdCautionDays)
  );
  const zone: EarningsZone = veto ? 'red' : hold ? 'yellow' : 'none';
  // The server's sentence is a fallback only.
  const reason = veto ? redSentence(daysNow, window) ?? card?.earningsReason ?? EARNINGS_VETO_MESSAGE
    : hold ? EARNINGS_HOLD_TEXT
    : null;
  const armBlockedReason = veto ? EARNINGS_VETO_MESSAGE
    : hold ? EARNINGS_HOLD_ARM_MESSAGE
    : unknown && card?.isEtf !== true ? EARNINGS_UNKNOWN_ARM_MESSAGE
    : null;
  return {
    daysNow, daysAtScan, ageDays, veto, zone, hold, reason, unknown, passedSinceScan, armBlockedReason,
  };
}

export interface EarningsActions {
  canPin: boolean;
  canTrack: boolean;
  canPlace: boolean;
  canArm: boolean;
}

/** What the earnings gate leaves enabled (options). An override opens pin and
 *  track on a red card and nothing else. Other gates still apply on top. */
export function earningsActionsFor(gate: EarningsGate, overrideActive: boolean): EarningsActions {
  const pinOrTrack = gate.zone !== 'red' || overrideActive;
  return {
    canPin: pinOrTrack,
    canTrack: pinOrTrack,
    canPlace: gate.zone !== 'red',
    // Both zones set a reason, and so does an unknown date on a single stock.
    canArm: gate.armBlockedReason === null,
  };
}

type HoldContext = { holdMin?: number | null; holdMax?: number | null } | null | undefined;

/** The scan's hold: `ScanContext.holdMax` through `sanitizeHoldDays` exactly as
 *  the scan request sent it -- never the preset table, whose Custom row is a
 *  fixed 15 while the user's range can be 60-185. `setContext` clears the
 *  result when the horizon changes, so the context in hand is the one that
 *  produced the result shown. */
function scanHold(context: HoldContext): number | null {
  const holdMax = context?.holdMax;
  if (holdMax == null || !Number.isFinite(holdMax)) return null;
  return sanitizeHoldDays(context?.holdMin ?? 0, holdMax).hold_max_days;
}

/**
 * STOCKS-HORIZON-P0B B7 — the RED threshold Step 7 and its `@contextRail` judge
 * earnings against.
 *
 *  - `event_window.veto_days` when the scan echoed it (B5);
 *  - else, on a result persisted before B5: `max(reject_days, the scan's hold)`
 *    for a hold under `LONG_HOLD_DAYS`, `reject_days` alone from there
 *    (EARNINGS-HOLD-TIERS);
 *  - else (no hold either) today's `reject_days`;
 *  - undefined when the scan echoed no window at all.
 */
export function scanVetoDays(
  eventWindow: { reject_days: number; caution_days?: number; veto_days?: number | null } | null | undefined,
  context: HoldContext,
): number | undefined {
  if (eventWindow == null) return undefined;
  if (eventWindow.veto_days != null) return eventWindow.veto_days;
  const hold = scanHold(context);
  if (hold == null || hold >= LONG_HOLD_DAYS) return eventWindow.reject_days;
  return Math.max(eventWindow.reject_days, hold);
}

/**
 * EARNINGS-HOLD-TIERS — the end of the yellow band: the echoed
 * `hold_caution_days`, else the scan's hold when it is at least
 * `LONG_HOLD_DAYS` and longer than the red threshold, else null (no band).
 */
export function scanHoldCautionDays(
  eventWindow: {
    reject_days: number; veto_days?: number | null; hold_caution_days?: number | null;
  } | null | undefined,
  context: HoldContext,
): number | null {
  if (eventWindow == null) return null;
  if (eventWindow.hold_caution_days != null) return eventWindow.hold_caution_days;
  const hold = scanHold(context);
  const veto = scanVetoDays(eventWindow, context)!;
  return hold != null && hold >= LONG_HOLD_DAYS && hold > veto ? hold : null;
}

/**
 * STOCKS-HORIZON-P0B B7 — the stocks adapter over `earningsGateFor`'s ageing.
 * A stock card carries `earnings_days` / `earnings_veto` / `earnings_hold` and
 * the stock scan echoes `reject_days`, `veto_days` and `hold_caution_days`.
 * Unknown earnings is NEVER a block on stocks (B6: the options unknown-date
 * rule was not extended to stocks), so the card is mapped with
 * `earningsUnknown: false` and `isEtf: true`: an unknown or passed date never
 * sets a zone. Only `veto` blocks a stock send.
 */
export function stockEarningsGate(
  card: Pick<PositionCardData, 'earnings_days' | 'earnings_veto' | 'earnings_hold'> | null | undefined,
  scanTimestamp: string | null | undefined,
  window: EarningsWindow,
  now: Date = new Date(),
): EarningsGate {
  return earningsGateFor(
    card ? {
      earningsDays: card.earnings_days ?? null,
      earningsVeto: card.earnings_veto === true,
      earningsHold: card.earnings_hold === true,
      earningsUnknown: false,
      isEtf: true,
    } : null,
    scanTimestamp, window, now,
  );
}
