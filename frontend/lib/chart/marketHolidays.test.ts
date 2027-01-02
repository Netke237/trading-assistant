import {
  US_MARKET_HOLIDAYS,
  US_MARKET_HOLIDAY_MAX_YEAR,
  isUsMarketHoliday,
  isUsTradingDay,
} from './marketHolidays';

describe('marketHolidays', () => {
  it('matches exact NYSE full-day observed holidays for 2026', () => {
    const expected2026 = [
      '2026-01-01', // New Year's Day
      '2026-01-19', // MLK Jr. Day
      '2026-02-16', // Presidents' Day
      '2026-04-03', // Good Friday
      '2026-05-25', // Memorial Day
      '2026-06-19', // Juneteenth
      '2026-07-03', // Independence Day (observed; July 4 is Saturday)
      '2026-09-07', // Labor Day
      '2026-11-26', // Thanksgiving Day
      '2026-12-25', // Christmas Day
    ];

    const actual2026 = [...US_MARKET_HOLIDAYS].filter((d) => d.startsWith('2026-')).sort();
    expect(actual2026).toEqual(expected2026);
  });

  it('matches exact NYSE full-day observed holidays for 2027', () => {
    const expected2027 = [
      '2027-01-01', // New Year's Day
      '2027-01-18', // MLK Jr. Day
      '2027-02-15', // Presidents' Day
      '2027-03-26', // Good Friday
      '2027-05-31', // Memorial Day
      '2027-06-18', // Juneteenth (observed; June 19 is Saturday)
      '2027-07-05', // Independence Day (observed; July 4 is Sunday)
      '2027-09-06', // Labor Day
      '2027-11-25', // Thanksgiving Day
      '2027-12-24', // Christmas Day (observed; Dec 25 is Saturday)
    ];

    const actual2027 = [...US_MARKET_HOLIDAYS].filter((d) => d.startsWith('2027-')).sort();
    expect(actual2027).toEqual(expected2027);
  });

  it('matches exact NYSE full-day observed holidays for 2028 (including Rule 7.2 Jan 1 Saturday)', () => {
    const expected2028 = [
      '2028-01-17', // MLK Jr. Day (no Jan 1 holiday: 2028-01-01 is Saturday, NYSE Rule 7.2)
      '2028-02-21', // Presidents' Day
      '2028-04-14', // Good Friday
      '2028-05-29', // Memorial Day
      '2028-06-19', // Juneteenth
      '2028-07-04', // Independence Day
      '2028-09-04', // Labor Day
      '2028-11-23', // Thanksgiving Day
      '2028-12-25', // Christmas Day
    ];

    const actual2028 = [...US_MARKET_HOLIDAYS].filter((d) => d.startsWith('2028-')).sort();
    expect(actual2028).toEqual(expected2028);
    expect(isUsMarketHoliday('2027-12-31')).toBe(false);
    expect(isUsMarketHoliday('2028-01-01')).toBe(false);
    expect(isUsMarketHoliday('2028-01-03')).toBe(false);
  });

  it('matches exact NYSE full-day observed holidays for 2029', () => {
    const expected2029 = [
      '2029-01-01',
      '2029-01-15',
      '2029-02-19',
      '2029-03-30',
      '2029-05-28',
      '2029-06-19',
      '2029-07-04',
      '2029-09-03',
      '2029-11-22',
      '2029-12-25',
    ];

    const actual2029 = [...US_MARKET_HOLIDAYS].filter((d) => d.startsWith('2029-')).sort();
    expect(actual2029).toEqual(expected2029);
  });

  it('omits early-close half days (kept as trading days)', () => {
    expect(isUsMarketHoliday('2026-11-27')).toBe(false); // Day after Thanksgiving
    expect(isUsTradingDay('2026-11-27')).toBe(true);
    expect(isUsMarketHoliday('2026-12-24')).toBe(false); // Christmas Eve
    expect(isUsTradingDay('2026-12-24')).toBe(true);
    expect(isUsMarketHoliday('2027-11-26')).toBe(false); // Day after Thanksgiving
    expect(isUsTradingDay('2027-11-26')).toBe(true);
  });

  it('identifies holidays, weekends, and regular trading days accurately', () => {
    expect(isUsMarketHoliday('2026-11-26')).toBe(true);
    expect(isUsTradingDay('2026-11-26')).toBe(false);

    expect(isUsMarketHoliday('2026-12-19')).toBe(false); // Saturday
    expect(isUsTradingDay('2026-12-19')).toBe(false);
    expect(isUsMarketHoliday('2026-12-20')).toBe(false); // Sunday
    expect(isUsTradingDay('2026-12-20')).toBe(false);

    expect(isUsTradingDay('2026-12-18')).toBe(true); // Friday
    expect(isUsTradingDay('2026-12-21')).toBe(true); // Monday
  });

  it('covers at least current UTC year + 2 for the 1W two-year future reach cap', () => {
    const minRequiredYear = new Date().getUTCFullYear() + 2;
    expect(US_MARKET_HOLIDAY_MAX_YEAR).toBeGreaterThanOrEqual(minRequiredYear);
  });
});
