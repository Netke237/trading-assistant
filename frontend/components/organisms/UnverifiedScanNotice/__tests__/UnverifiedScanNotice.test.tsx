import '@testing-library/jest-dom';
import { act, render, screen } from '@testing-library/react';
import ScreenerLayout from '../../../../app/(frame)/screener/layout';
import { useScanStore } from '@/lib/scanStore';

/* #936 — a scan saved before contracts were checked says so on Options steps
 * 4-7. Rendered through the screener layout, which is where it is mounted. */

let pathname = '/screener/step-4-ranking';
jest.mock('next/navigation', () => ({ usePathname: () => pathname }));
jest.mock('@/components/organisms/ScreenerStepGate', () => ({ ScreenerStepGate: () => null }));
jest.mock('@/components/organisms/StepNavBar', () => ({ StepNavBar: () => null }));
jest.mock('@/components/organisms/NewerScanNotice', () => ({ NewerScanNotice: () => null }));

const HEADING = 'Unverified scan — saved before contracts were checked';
const BODY = 'Its contracts are shown for reference only and cannot be quoted, tracked, pinned, sent or armed. Run a new scan to trade.';

function show(slug: string, { mode = 'options', scan = {} as object | null } = {}) {
  pathname = `/screener/${slug}`;
  act(() => {
    useScanStore.setState({
      screenerMode: mode,
      scanResult: scan && { scan_id: 'x', timestamp: '', candidates: [], rejected: [], ...scan },
    } as never);
  });
  render(<ScreenerLayout>{null}</ScreenerLayout>);
}

it.each(['step-4-ranking', 'step-5-vol-events', 'step-6-contracts', 'step-7-trade-card'])(
  'shows on %s when the scan was not checked', (slug) => {
    show(slug);
    expect(screen.getByText(HEADING)).toBeInTheDocument();
    expect(screen.getByText(BODY)).toBeInTheDocument();
  });

it.each([
  ['a checked scan', 'step-4-ranking', { scan: { identity_checked: true } }],
  ['no scan', 'step-4-ranking', { scan: null }],
  ['step 3', 'step-3-direction', {}],
  ['stocks mode', 'step-7-position-card', { mode: 'stocks' }],
  ['stocks mode on a shared slug', 'step-4-ranking', { mode: 'stocks' }],
])('stays away for %s', (_name, slug, opts) => {
  show(slug, opts);
  expect(screen.queryByText(HEADING)).not.toBeInTheDocument();
});
