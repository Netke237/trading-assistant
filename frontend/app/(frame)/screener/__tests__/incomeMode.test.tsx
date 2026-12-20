/**
 * INCOME-SCANNER-T1 (#919): the fourth screener mode, and proof the other three are unchanged.
 */
import { render, screen, fireEvent } from '@testing-library/react';
import {
  getSteps, SCREENER_STEPS_OPTIONS, SCREENER_STEPS_STOCKS, SCREENER_STEPS_PREBREAKOUT,
  SCREENER_STEPS_INCOME, currentStepFromPath,
} from '@/components/organisms/Stepper';
import { useScanStore } from '@/lib/scanStore';

jest.mock('next/navigation', () => ({
  usePathname: () => '/screener/step-1-income',
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
}));
jest.mock('@/components/organisms/StepNavBar', () => ({ StepNavBar: () => null }));
jest.mock('@/components/organisms/ScreenerStepGate', () => ({
  ScreenerStepGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
import Layout from '../layout';

test('Income has one screen and no steps 5-7', () => {
  expect(getSteps('income')).toBe(SCREENER_STEPS_INCOME);
  expect(SCREENER_STEPS_INCOME.map((s) => s.slug)).toEqual(['step-1-income']);
  expect(currentStepFromPath('/screener/step-1-income', SCREENER_STEPS_INCOME)).toBe(1);
});

test('Options, Stocks and Pre-Breakout step lists are exactly as before', () => {
  expect(getSteps('options')).toBe(SCREENER_STEPS_OPTIONS);
  expect(getSteps('stocks')).toBe(SCREENER_STEPS_STOCKS);
  expect(getSteps('prebreakout')).toBe(SCREENER_STEPS_PREBREAKOUT);
  expect(SCREENER_STEPS_OPTIONS.map((s) => s.slug)).toEqual([
    'step-1-regime', 'step-2-universe', 'step-3-direction', 'step-4-ranking',
    'step-5-vol-events', 'step-6-contracts', 'step-7-trade-card',
  ]);
  expect(SCREENER_STEPS_STOCKS.map((s) => s.slug)).toEqual([
    'step-1-regime', 'step-2-universe', 'step-3-direction', 'step-4-stocks',
    'step-6-backtest', 'step-7-position-card',
  ]);
  expect(SCREENER_STEPS_PREBREAKOUT.map((s) => s.slug)).toEqual([
    'step-1-regime', 'step-2-universe', 'step-3-direction', 'step-4-prebreakout',
  ]);
});

test('the mode toggle has four modes and switching still works for each', () => {
  render(<Layout><div /></Layout>);
  for (const [name, mode] of [
    ['Options', 'options'], ['Stocks', 'stocks'], ['Pre-Breakout', 'prebreakout'], ['Income', 'income'],
  ] as const) {
    fireEvent.click(screen.getByRole('button', { name }));
    expect(useScanStore.getState().screenerMode).toBe(mode);
  }
});
