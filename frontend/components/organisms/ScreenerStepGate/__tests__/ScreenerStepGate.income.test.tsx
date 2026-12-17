import '@testing-library/jest-dom';
import { render, screen, waitFor } from '@testing-library/react';
import { ScreenerStepGate } from '@/components/organisms/ScreenerStepGate';
import { useScanStore } from '@/lib/scanStore';

const mockReplace = jest.fn();
let mockPathname = '/screener/step-3-direction';

jest.mock('next/navigation', () => ({
  useRouter: () => ({ replace: mockReplace }),
  usePathname: () => mockPathname,
}));

const seed = (mode: string) =>
  localStorage.setItem('bamendjou-scan-store', JSON.stringify({ state: { screenerMode: mode }, version: 11 }));

describe('ScreenerStepGate in Income mode (INCOME-SCANNER-T1)', () => {
  beforeEach(() => { mockReplace.mockClear(); localStorage.clear(); });

  it('bounces an Options step to the Income screen', async () => {
    mockPathname = '/screener/step-5-vol-events';
    seed('income');
    await useScanStore.persist.rehydrate();
    render(<ScreenerStepGate><div>vol events page</div></ScreenerStepGate>);
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith('/screener/step-1-income'));
    expect(screen.queryByText('vol events page')).not.toBeInTheDocument();
  });

  it('shows the Income screen without redirect', async () => {
    mockPathname = '/screener/step-1-income';
    seed('income');
    await useScanStore.persist.rehydrate();
    render(<ScreenerStepGate><div>income page</div></ScreenerStepGate>);
    expect(screen.getByText('income page')).toBeInTheDocument();
    expect(mockReplace).not.toHaveBeenCalled();
  });

  it('bounces the Income screen out of Options mode to Options step 4', async () => {
    mockPathname = '/screener/step-1-income';
    seed('options');
    await useScanStore.persist.rehydrate();
    render(<ScreenerStepGate><div>income page</div></ScreenerStepGate>);
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith('/screener/step-4-ranking'));
  });
});
