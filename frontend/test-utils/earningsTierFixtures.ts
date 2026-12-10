/*
 * EARNINGS-HOLD-TIERS -- one red and one yellow card, asserted on BOTH Step 7
 * and its @contextRail checklist, so the two cannot drift in zone or wording.
 */

/** Local wall-clock timestamp of today, so the gate ages the card by 0 days. */
export function scannedToday(hour = 10): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(hour)}:00:00`;
}

/** Red: a result whose veto window covers a 105d hold, earnings in 63d. */
export const RED_EARNINGS = {
  card: { earningsDays: 63, earningsVeto: true, earningsHold: false, isEtf: false, finalStatus: 'REJECT' as const },
  eventWindow: { reject_days: 21, caution_days: 45, veto_days: 105, hold_max_days: 105 },
  reason: 'Earnings in 63d, inside your 105d hold',
};

/** Yellow: a 105d hold, reject window 21d, earnings in 63d. */
export const YELLOW_EARNINGS = {
  card: { earningsDays: 63, earningsVeto: false, earningsHold: true, isEtf: false, finalStatus: 'CAUTION' as const },
  eventWindow: { reject_days: 21, caution_days: 45, veto_days: 21, hold_caution_days: 105, hold_max_days: 105 },
  reason: 'You will hold through earnings',
};
