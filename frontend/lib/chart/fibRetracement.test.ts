import { fibLabel, fibLevelPrice, fibLevels } from './fibRetracement';

// p0 = first click (swing start, 100%), p1 = second click (swing end, 0%).
const price = (level: number) => fibLevelPrice(100, 200, level);

describe('fibLevelPrice', () => {
  it('puts 100% at the first click and 0% at the second (100 then 200)', () => {
    expect(price(0.382)).toBeCloseTo(161.8, 10);
    expect(price(0.618)).toBeCloseTo(138.2, 10);
    expect(price(1)).toBeCloseTo(100, 10);
    expect(price(0)).toBeCloseTo(200, 10);
    expect(price(1.618)).toBeCloseTo(38.2, 10);
  });

  it('prints those known prices with two decimals', () => {
    expect([0.382, 0.618, 1, 0, 1.618].map((l) => fibLabel(l, price(l)))).toEqual([
      '38.2%  161.80',
      '61.8%  138.20',
      '100%  100.00',
      '0%  200.00',
      '161.8%  38.20',
    ]);
  });
});

describe('fibLabel', () => {
  it('shows one percent decimal only when the percent is not whole', () => {
    expect(fibLabel(0.236, 176.4)).toBe('23.6%  176.40');
    expect(fibLabel(0.5, 150)).toBe('50%  150.00');
    expect(fibLabel(1, 100)).toBe('100%  100.00');
  });
});

describe('fibLevels', () => {
  it('has 7 lines with extra levels off and 9 with them on, never 261.8%', () => {
    expect(fibLevels(false)).toEqual([0, 0.236, 0.382, 0.5, 0.618, 0.786, 1]);
    expect(fibLevels(true)).toEqual([0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.272, 1.618]);
  });
});
