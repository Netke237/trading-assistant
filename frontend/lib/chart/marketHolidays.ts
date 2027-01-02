/**
 * Canonical full-day observed NYSE/NASDAQ market holidays (2026–2029).
 *
 * Verified exact against `backend/app/services/history_gap_detector.py:get_nyse_holidays_for_year`.
 * Early-close half days (e.g. day after Thanksgiving, Christmas Eve) are intentionally omitted
 * to match `backend/app/services/market_session.py`.
 *
 * Note: Under NYSE Rule 7.2, when January 1 falls on a Saturday (2028-01-01),
 * Friday December 31 is NOT an exchange holiday.
 *
 * Expiry test in `marketHolidays.test.ts` fails when `US_MARKET_HOLIDAY_MAX_YEAR < currentYear + 2`
 * so the 2-year `1W` future reach cap is always covered.
 */
export const US_MARKET_HOLIDAY_MAX_YEAR = 2029;

export const US_MARKET_HOLIDAYS: ReadonlySet<string> = new Set([
  // 2026
  '2026-01-01', // New Year's Day
  '2026-01-19', // Martin Luther King Jr. Day
  '2026-02-16', // Presidents' Day
  '2026-04-03', // Good Friday
  '2026-05-25', // Memorial Day
  '2026-06-19', // Juneteenth National Independence Day
  '2026-07-03', // Independence Day (observed; July 4 is Saturday)
  '2026-09-07', // Labor Day
  '2026-11-26', // Thanksgiving Day
  '2026-12-25', // Christmas Day

  // 2027
  '2027-01-01', // New Year's Day
  '2027-01-18', // Martin Luther King Jr. Day
  '2027-02-15', // Presidents' Day
  '2027-03-26', // Good Friday
  '2027-05-31', // Memorial Day
  '2027-06-18', // Juneteenth National Independence Day (observed; June 19 is Saturday)
  '2027-07-05', // Independence Day (observed; July 4 is Sunday)
  '2027-09-06', // Labor Day
  '2027-11-25', // Thanksgiving Day
  '2027-12-24', // Christmas Day (observed; Dec 25 is Saturday)

  // 2028 (no Jan 1 holiday: 2028-01-01 is Saturday, NYSE Rule 7.2)
  '2028-01-17', // Martin Luther King Jr. Day
  '2028-02-21', // Presidents' Day
  '2028-04-14', // Good Friday
  '2028-05-29', // Memorial Day
  '2028-06-19', // Juneteenth National Independence Day
  '2028-07-04', // Independence Day
  '2028-09-04', // Labor Day
  '2028-11-23', // Thanksgiving Day
  '2028-12-25', // Christmas Day

  // 2029
  '2029-01-01', // New Year's Day
  '2029-01-15', // Martin Luther King Jr. Day
  '2029-02-19', // Presidents' Day
  '2029-03-30', // Good Friday
  '2029-05-28', // Memorial Day
  '2029-06-19', // Juneteenth National Independence Day
  '2029-07-04', // Independence Day
  '2029-09-03', // Labor Day
  '2029-11-22', // Thanksgiving Day
  '2029-12-25', // Christmas Day
]);

const YMD_PATTERN = /^(\d{4})-(\d{2})-(\d{2})$/;

/** Returns true when `ymd` (`YYYY-MM-DD`) is a full-day observed US market holiday. */
export function isUsMarketHoliday(ymd: string): boolean {
  return US_MARKET_HOLIDAYS.has(ymd);
}

/** Returns true when `ymd` (`YYYY-MM-DD`) is a weekday and not a full-day US market holiday. */
export function isUsTradingDay(ymd: string): boolean {
  const match = YMD_PATTERN.exec(ymd);
  if (!match) return false;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const dt = new Date(Date.UTC(year, month - 1, day));
  if (
    dt.getUTCFullYear() !== year ||
    dt.getUTCMonth() + 1 !== month ||
    dt.getUTCDate() !== day
  ) {
    return false;
  }
  const dow = dt.getUTCDay();
  if (dow === 0 || dow === 6) return false;
  return !US_MARKET_HOLIDAYS.has(ymd);
}
