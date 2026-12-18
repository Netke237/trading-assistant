import {
  daysSinceScan, earningsGateFor, EARNINGS_VETO_MESSAGE, EARNINGS_UNKNOWN_ARM_MESSAGE,
  scanVetoDays, stockEarningsGate, scanHoldCautionDays, earningsActionsFor,
  EARNINGS_HOLD_TEXT, EARNINGS_HOLD_ARM_MESSAGE, LONG_HOLD_DAYS,
} from '@/lib/earningsGate';

/* Audit round 1, F4 — the auditor's example. Monday 2026-10-05: a Swing scan
 * sees earnings 23 days out against the 21-day reject window, so the backend
 * set earningsVeto false. Thursday 2026-10-08 the print is 20 days out. */
const MONDAY_SCAN = '2026-10-05T14:30:00';
const THURSDAY = new Date(2026, 9, 8, 10, 0, 0);
const MONDAY_LATER = new Date(2026, 9, 5, 22, 0, 0);
const STOCK = { earningsDays: 23, earningsVeto: false, earningsUnknown: false, isEtf: false };
/** A scan window with no yellow band, reject and veto both `days`. */
const win = (days: number | undefined) => ({ rejectDays: days, vetoDays: days, holdCautionDays: null });

describe('daysSinceScan', () => {
  it('counts whole calendar days, not 24-hour blocks', () => {
    expect(daysSinceScan(MONDAY_SCAN, THURSDAY)).toBe(3);
    expect(daysSinceScan(MONDAY_SCAN, MONDAY_LATER)).toBe(0);
    expect(daysSinceScan('2026-10-05T23:59:00', new Date(2026, 9, 6, 0, 1))).toBe(1);
  });

  it('is 0 for a missing or unreadable timestamp, and never negative', () => {
    expect(daysSinceScan(undefined, THURSDAY)).toBe(0);
    expect(daysSinceScan('not a date', THURSDAY)).toBe(0);
    expect(daysSinceScan('2026-10-09T10:00:00', THURSDAY)).toBe(0);
  });
});

describe('earningsGateFor — the Monday/Thursday example', () => {
  it('Monday: 23d against a 21d window is no veto', () => {
    const g = earningsGateFor(STOCK, MONDAY_SCAN, win(21), MONDAY_LATER);
    expect(g).toMatchObject({ daysNow: 23, veto: false, unknown: false, armBlockedReason: null });
  });

  it('Thursday: the same card has aged to 20d, inside the window — vetoed', () => {
    const g = earningsGateFor(STOCK, MONDAY_SCAN, win(21), THURSDAY);
    expect(g).toMatchObject({ daysNow: 20, daysAtScan: 23, ageDays: 3, veto: true });
    expect(g.armBlockedReason).toBe(EARNINGS_VETO_MESSAGE);
  });

  it('a print that may have passed since the scan reads as unknown (CAUTION for a stock), not a veto', () => {
    const g = earningsGateFor({ ...STOCK, earningsDays: 2, earningsVeto: true }, MONDAY_SCAN, win(21), THURSDAY);
    expect(g).toMatchObject({ daysNow: null, veto: false, unknown: true, passedSinceScan: true });
    expect(g.armBlockedReason).toBe(EARNINGS_UNKNOWN_ARM_MESSAGE);
  });

  it('a backend veto is kept when there is no window to re-judge against', () => {
    const g = earningsGateFor({ ...STOCK, earningsDays: 5, earningsVeto: true }, MONDAY_SCAN, win(undefined), MONDAY_LATER);
    expect(g.veto).toBe(true);
  });
});

describe('earningsGateFor — F8: arming an unfireable card', () => {
  it('a single stock with unknown earnings cannot be armed', () => {
    const g = earningsGateFor({ earningsDays: null, earningsUnknown: true, isEtf: false }, MONDAY_SCAN, win(21), MONDAY_LATER);
    expect(g).toMatchObject({ veto: false, unknown: true });
    expect(g.armBlockedReason).toBe(EARNINGS_UNKNOWN_ARM_MESSAGE);
  });

  it('a pre-deploy card without isEtf is a stock (the safe direction)', () => {
    const g = earningsGateFor({ earningsDays: null, earningsUnknown: true }, MONDAY_SCAN, win(21), MONDAY_LATER);
    expect(g.armBlockedReason).toBe(EARNINGS_UNKNOWN_ARM_MESSAGE);
  });

  it('an ETF with unknown earnings may be armed', () => {
    const g = earningsGateFor({ earningsDays: null, earningsUnknown: true, isEtf: true }, MONDAY_SCAN, win(21), MONDAY_LATER);
    expect(g.armBlockedReason).toBeNull();
  });
});

/* STOCKS-HORIZON-P0B B7 — the veto window covers the hold: Step 7 and its rail
 * judge earnings against `event_window.veto_days`, or, on a result persisted
 * before B5, against max(reject_days, the scan's hold) -- the hold from
 * ScanContext through sanitizeHoldDays, never the preset table. */
describe('P0B B7 — scanVetoDays and the veto window', () => {
  const POSITION = { reject_days: 30, caution_days: 60 };
  const CUSTOM_60_185 = { horizonPreset: 'Custom', holdMin: 60, holdMax: 185 };
  const CUSTOM_60_85 = { horizonPreset: 'Custom', holdMin: 60, holdMax: 85 };

  it('earningsGateFor with veto_days 60 and an aged distance of 40 vetoes', () => {
    // Scanned Monday at 43d; Thursday it has aged to 40d. reject 30 alone would pass it.
    const card = { earningsDays: 43, earningsVeto: false, earningsUnknown: false, isEtf: false };
    const window = scanVetoDays({ ...POSITION, veto_days: 60 }, null);
    expect(window).toBe(60);
    const g = earningsGateFor(card, MONDAY_SCAN, { rejectDays: 30, vetoDays: window, holdCautionDays: null }, THURSDAY);
    expect(g).toMatchObject({ daysNow: 40, veto: true });
    expect(earningsGateFor(card, MONDAY_SCAN, win(POSITION.reject_days), THURSDAY).veto).toBe(false);
  });

  it('uses veto_days when present, whatever the context says', () => {
    expect(scanVetoDays({ ...POSITION, veto_days: 60 }, CUSTOM_60_185)).toBe(60);
  });

  it('falls back to max(reject_days, the scan hold) when veto_days is absent: Custom 60-85 -> 85', () => {
    expect(scanVetoDays(POSITION, CUSTOM_60_85)).toBe(85);
    expect(scanVetoDays({ ...POSITION, veto_days: null }, CUSTOM_60_85)).toBe(85);
  });

  it('a fallback hold of 90d or more leaves the red threshold at reject_days', () => {
    expect(LONG_HOLD_DAYS).toBe(90);
    expect(scanVetoDays(POSITION, CUSTOM_60_185)).toBe(30);
    expect(scanVetoDays(POSITION, { holdMin: 60, holdMax: 89 })).toBe(89);
    expect(scanVetoDays(POSITION, { holdMin: 60, holdMax: 90 })).toBe(30);
    // rounded as the request rounds it
    expect(scanVetoDays(POSITION, { holdMin: 60, holdMax: 89.5 })).toBe(30);
  });

  it('keeps reject_days when it is the wider of the two (Swing 5-15 against reject 21)', () => {
    expect(scanVetoDays({ reject_days: 21, caution_days: 45 }, { holdMin: 5, holdMax: 15 })).toBe(21);
  });

  it('sanitizes the hold the same way the scan request does (rounded, never below holdMin)', () => {
    expect(scanVetoDays(POSITION, { holdMin: 60, holdMax: 44.6 })).toBe(60);
    expect(scanVetoDays(POSITION, { holdMin: 0, holdMax: 59.6 })).toBe(60);
  });

  it("keeps today's reject_days when there is no hold, and nothing when there is no window", () => {
    expect(scanVetoDays(POSITION, null)).toBe(30);
    expect(scanVetoDays(POSITION, undefined)).toBe(30);
    expect(scanVetoDays(undefined, CUSTOM_60_185)).toBeUndefined();
  });
});

describe('P0B B7 — stockEarningsGate (the stocks adapter)', () => {
  it('vetoes a card the stock scan flagged', () => {
    expect(stockEarningsGate({ earnings_days: 40, earnings_veto: true }, MONDAY_SCAN, win(60), MONDAY_LATER).veto).toBe(true);
  });

  it('ages earnings_days by the scan age and judges it against the scan veto window', () => {
    // 63d at the scan, outside the 60d window; three days later 60d is still out, 61 at scan -> 58 is in.
    expect(stockEarningsGate({ earnings_days: 63, earnings_veto: false }, MONDAY_SCAN, win(60), THURSDAY).veto).toBe(false);
    expect(stockEarningsGate({ earnings_days: 61, earnings_veto: false }, MONDAY_SCAN, win(60), THURSDAY).veto).toBe(true);
  });

  it('unknown earnings is never a block on stocks', () => {
    for (const c of [
      { earnings_days: null, earnings_veto: false },
      {},
      // aged below zero: the print may have passed, the next date is unknown
      { earnings_days: 2, earnings_veto: true },
    ]) {
      const g = stockEarningsGate(c, MONDAY_SCAN, win(60), THURSDAY);
      expect(g.veto).toBe(false);
      expect(g.armBlockedReason).toBeNull();
    }
    expect(stockEarningsGate(null, MONDAY_SCAN, win(60), THURSDAY).veto).toBe(false);
  });

  it('a pre-deploy result without veto_days still honours the card flag', () => {
    expect(stockEarningsGate({ earnings_days: 40, earnings_veto: true }, MONDAY_SCAN, win(undefined), MONDAY_LATER).veto).toBe(true);
    expect(stockEarningsGate({ earnings_days: 40, earnings_veto: false }, MONDAY_SCAN, win(undefined), MONDAY_LATER).veto).toBe(false);
  });
});

/* EARNINGS-HOLD-TIERS E4 — red / yellow / none, and one sentence per zone. */
const TIERS = { rejectDays: 21, vetoDays: 21, holdCautionDays: 105 };
const card = (earningsDays: number | null) => ({ earningsDays, earningsUnknown: false, isEtf: false });
const red = (d: number) => `Earnings in ${d}d, inside the 21d reject window`;

describe('EARNINGS-HOLD-TIERS — the zone table', () => {
  it.each([
    [0, 'red', red(0)],
    [20, 'red', red(20)],
    [21, 'yellow', 'You will hold through earnings'],
    [63, 'yellow', 'You will hold through earnings'],
    [104, 'yellow', 'You will hold through earnings'],
    [105, 'none', null],
    [200, 'none', null],
  ])('long hold, d=%i is %s', (d, zone, reason) => {
    const g = earningsGateFor(card(d), MONDAY_SCAN, TIERS, MONDAY_LATER);
    expect(g).toMatchObject({ zone, reason, veto: zone === 'red', hold: zone === 'yellow' });
  });

  it.each([
    [20, 'red', red(20)],
    [21, 'red', 'Earnings in 21d, inside your 60d hold'],
    [59, 'red', 'Earnings in 59d, inside your 60d hold'],
    [60, 'none', null],
  ])('short hold (veto 60), d=%i is %s', (d, zone, reason) => {
    const g = earningsGateFor(card(d), MONDAY_SCAN,
      { rejectDays: 21, vetoDays: 60, holdCautionDays: null }, MONDAY_LATER);
    expect(g).toMatchObject({ zone, reason });
  });

  it('no known date is no zone', () => {
    expect(earningsGateFor(card(null), MONDAY_SCAN, TIERS, MONDAY_LATER))
      .toMatchObject({ zone: 'none', hold: false, reason: null });
    expect(earningsGateFor(null, MONDAY_SCAN, TIERS, MONDAY_LATER).zone).toBe('none');
  });

  it('yellow refuses the arm with its own text; red keeps the veto message', () => {
    expect(EARNINGS_HOLD_TEXT).toBe('You will hold through earnings');
    expect(EARNINGS_HOLD_ARM_MESSAGE).toBe('Holding through earnings — auto-trade will not fire');
    expect(earningsGateFor(card(63), MONDAY_SCAN, TIERS, MONDAY_LATER).armBlockedReason).toBe(EARNINGS_HOLD_ARM_MESSAGE);
    expect(earningsGateFor(card(5), MONDAY_SCAN, TIERS, MONDAY_LATER).armBlockedReason).toBe(EARNINGS_VETO_MESSAGE);
    expect(earningsGateFor(card(105), MONDAY_SCAN, TIERS, MONDAY_LATER).armBlockedReason).toBeNull();
  });

  it('ageing takes a yellow card across into red, with the aged day count in the sentence', () => {
    const yellowAtScan = { ...card(23), earningsHold: true };
    expect(earningsGateFor(yellowAtScan, MONDAY_SCAN, TIERS, MONDAY_LATER).zone).toBe('yellow');
    expect(earningsGateFor(yellowAtScan, MONDAY_SCAN, TIERS, THURSDAY))
      .toMatchObject({ zone: 'red', hold: false, daysNow: 20, reason: red(20) });
  });

  it('ageing takes a card from outside the hold into yellow', () => {
    expect(earningsGateFor(card(107), MONDAY_SCAN, TIERS, MONDAY_LATER).zone).toBe('none');
    expect(earningsGateFor(card(107), MONDAY_SCAN, TIERS, THURSDAY).zone).toBe('yellow');
  });

  it('a print that may have passed since the scan is no zone, whatever the card says', () => {
    for (const flags of [{ earningsVeto: true }, { earningsHold: true }]) {
      expect(earningsGateFor({ ...card(2), ...flags }, MONDAY_SCAN, TIERS, THURSDAY))
        .toMatchObject({ zone: 'none', hold: false, veto: false, reason: null, passedSinceScan: true, unknown: true });
    }
  });

  it('the Step-3 override case: reject 7, hold 105, d=63 is yellow and d=5 is red', () => {
    const w = { rejectDays: 7, vetoDays: 7, holdCautionDays: 105 };
    expect(earningsGateFor(card(63), MONDAY_SCAN, w, MONDAY_LATER).zone).toBe('yellow');
    expect(earningsGateFor(card(5), MONDAY_SCAN, w, MONDAY_LATER))
      .toMatchObject({ zone: 'red', reason: 'Earnings in 5d, inside the 7d reject window' });
  });

  it('an old result (veto_days 105, reject 21, earningsVeto, d 63) reads "inside your 105d hold"', () => {
    const eventWindow = { reject_days: 21, caution_days: 45, veto_days: 105 };
    const context = { holdMin: 90, holdMax: 105 };
    const g = earningsGateFor(
      { ...card(63), earningsVeto: true, earningsReason: 'something else' }, MONDAY_SCAN,
      {
        rejectDays: eventWindow.reject_days,
        vetoDays: scanVetoDays(eventWindow, context),
        holdCautionDays: scanHoldCautionDays(eventWindow, context),
      },
      MONDAY_LATER,
    );
    expect(g).toMatchObject({ zone: 'red', reason: 'Earnings in 63d, inside your 105d hold' });
    expect(g.reason).not.toContain('21');
  });

  it('the server sentence is only the fallback when the numbers cannot make one', () => {
    const flagged = { ...card(40), earningsVeto: true, earningsReason: 'Server sentence' };
    expect(earningsGateFor(flagged, MONDAY_SCAN, win(undefined), MONDAY_LATER).reason).toBe('Server sentence');
    expect(earningsGateFor({ ...flagged, earningsReason: null }, MONDAY_SCAN, win(undefined), MONDAY_LATER).reason)
      .toBe(EARNINGS_VETO_MESSAGE);
    // no reject number (a stored stock result): a 21 cannot be told apart from a hold
    expect(earningsGateFor(card(10), MONDAY_SCAN,
      { rejectDays: undefined, vetoDays: 21, holdCautionDays: null }, MONDAY_LATER).reason).toBe(EARNINGS_VETO_MESSAGE);
  });
});

describe('EARNINGS-HOLD-TIERS — scanHoldCautionDays', () => {
  const W = { reject_days: 21, caution_days: 45 };

  it('uses the echo first', () => {
    expect(scanHoldCautionDays({ ...W, veto_days: 21, hold_caution_days: 120 }, { holdMin: 90, holdMax: 105 })).toBe(120);
  });

  it('derives from the scan hold when there is no echo', () => {
    expect(scanHoldCautionDays(W, { holdMin: 90, holdMax: 105 })).toBe(105);
    expect(scanHoldCautionDays({ ...W, hold_caution_days: null }, { holdMin: 90, holdMax: 105 })).toBe(105);
    expect(scanHoldCautionDays(W, { holdMin: 0, holdMax: 89.5 })).toBe(90);
  });

  it('is null under 90d, with no hold, with no window, or when the red threshold already covers the hold', () => {
    expect(scanHoldCautionDays(W, { holdMin: 60, holdMax: 89 })).toBeNull();
    expect(scanHoldCautionDays(W, null)).toBeNull();
    expect(scanHoldCautionDays(undefined, { holdMin: 90, holdMax: 105 })).toBeNull();
    expect(scanHoldCautionDays({ ...W, veto_days: 105 }, { holdMin: 90, holdMax: 105 })).toBeNull();
    expect(scanHoldCautionDays({ reject_days: 120 }, { holdMin: 90, holdMax: 105 })).toBeNull();
  });
});

describe('EARNINGS-HOLD-TIERS — stockEarningsGate', () => {
  it('yellow is a hold, not a veto', () => {
    const g = stockEarningsGate({ earnings_days: 63, earnings_veto: false, earnings_hold: true }, MONDAY_SCAN, TIERS, MONDAY_LATER);
    expect(g).toMatchObject({ zone: 'yellow', hold: true, veto: false, reason: EARNINGS_HOLD_TEXT });
  });

  it('honours the card hold flag when the result has no window', () => {
    expect(stockEarningsGate({ earnings_days: 63, earnings_hold: true }, MONDAY_SCAN, win(undefined), MONDAY_LATER).zone)
      .toBe('yellow');
  });
});

describe('EARNINGS-HOLD-TIERS — earningsActionsFor', () => {
  const gate = (d: number) => earningsGateFor(card(d), MONDAY_SCAN, TIERS, MONDAY_LATER);
  const ALL = { canPin: true, canTrack: true, canPlace: true, canArm: true };

  it('red: nothing without an override; the override opens only pin and track', () => {
    expect(earningsActionsFor(gate(5), false)).toEqual({ canPin: false, canTrack: false, canPlace: false, canArm: false });
    expect(earningsActionsFor(gate(5), true)).toEqual({ canPin: true, canTrack: true, canPlace: false, canArm: false });
  });

  it('yellow: everything but arm, override or not', () => {
    for (const o of [false, true]) {
      expect(earningsActionsFor(gate(63), o)).toEqual({ ...ALL, canArm: false });
    }
  });

  it('no zone: everything', () => {
    expect(earningsActionsFor(gate(200), false)).toEqual(ALL);
  });

  it('no zone but an unknown date on a single stock still cannot be armed (F8)', () => {
    const g = earningsGateFor({ earningsDays: null, earningsUnknown: true }, MONDAY_SCAN, TIERS, MONDAY_LATER);
    expect(earningsActionsFor(g, false)).toEqual({ ...ALL, canArm: false });
  });
});
