/** Level maths of the Fibonacci retracement drawing. Levels are fractions: 0.618 is 61.8%. */
const DEFAULT_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1] as const;
const EXTRA_LEVELS = [1.272, 1.618] as const;
/** The 50% and 61.8% levels: drawn thicker, and the zone highlight band lies between them. */
export const FIB_ZONE_LOW = 0.5;
export const FIB_ZONE_HIGH = 0.618;

/** The price of a level: 100% is the first click (`p0Price`), 0% the second (`p1Price`). */
export function fibLevelPrice(p0Price: number, p1Price: number, level: number): number {
  return p1Price + (p0Price - p1Price) * level;
}

export function fibLevels(extraLevels: boolean): number[] {
  return extraLevels ? [...DEFAULT_LEVELS, ...EXTRA_LEVELS] : [...DEFAULT_LEVELS];
}

/** `61.8%  138.20`; the percent has one decimal only when it is not whole. */
export function fibLabel(level: number, price: number): string {
  const percent = Math.round(level * 1000) / 10;
  return `${percent.toFixed(Number.isInteger(percent) ? 0 : 1)}%  ${price.toFixed(2)}`;
}
