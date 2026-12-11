import '@testing-library/jest-dom';
import { render, screen, act, cleanup } from '@testing-library/react';
import Step5Page from '../page';
import Step4Page from '../../step-4-ranking/page';
import Step6Page from '../../step-6-contracts/page';
import TradeCardContextRail from '../../../@contextRail/screener/step-7-trade-card/page';
import { useScanStore } from '@/lib/scanStore';
import { useTradeCardUiStore } from '@/lib/tradeCardUiStore';
import { useIvThresholdsStore } from '@/lib/ivThresholdsStore';
import { useEventThresholdsStore } from '@/lib/eventThresholdsStore';
import { earningsGateFor, scanVetoDays, scanHoldCautionDays } from '@/lib/earningsGate';
import { api } from '@/lib/api';
import { EVENT_SHIPPED, IV_SHIPPED, echoStoredThresholds } from '@/lib/testFixtures/thresholds';
import { RED_EARNINGS, YELLOW_EARNINGS, scannedToday } from '../../../../../test-utils/earningsTierFixtures';
import { expectPageCopy, gateOf, sideVerdict } from '../testSupport/pageContract';
import type { TradeCardData } from '@/types/domain';

/*
 * EARNINGS-HOLD-TIERS E6 -- one card, five surfaces. Step 5, Step 7's gate, the
 * Step 7 rail, Step 4 and Step 6 must agree on zone, day count and sentence.
 */

jest.mock('next/navigation', () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => '/screener',
}));
jest.mock('@/lib/api', () => ({
  api: {
    getIvThresholds: jest.fn(), getEventThresholds: jest.fn(),
    getCandles: jest.fn(), getContracts: jest.fn(),
  },
}));
jest.mock('@/components/organisms/ScreenerStepGate', () => ({
  ScreenerStepGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
jest.mock('@/components/organisms/ContextRail/QuickLook', () => ({ RailQuickLook: () => null }));
jest.mock('@/components/organisms/CandlestickChart', () => ({ CandlestickChart: () => null }));
jest.mock('@/components/organisms/SavedScanReportInspector', () => ({ SavedScanReportInspector: () => null }));

function makeCard(over: Partial<TradeCardData> = {}): TradeCardData {
  return {
    symbol: 'TST', company: 'Test Co', price: 100, direction: 'Bullish', status: 'PASS',
    stockScore: 80, stockConfidence: 'PASS',
    stockBreakdown: { trend: 80, pullback: 80, trigger: 80, event: 80, volatility: 80 },
    contract: 'TST|100|2027-04-16|C', contractScore: 70, contractConfidence: 'PASS',
    contractBreakdown: { dteFit: 80, delta: 65, ivAttractiveness: 55, liquidity: 75, spread: 90 },
    contractDetails: { strike: 100, expiry: '2027-04-16', right: 'C', mid: 2.5, delta: 0.45, theta: -0.05, ivRank: 10, ivPercentile: 10, dte: 130 },
    entry: { limit: 2.5, maxFill: 2.63, orderType: 'Limit' },
    exit: { invalidation: 90, premiumStop: 1.5, timeStopDays: 10, target: 120, targets: [], rrRiskBasis: 'full_premium' },
    rrRatio: 3, rrModel: 'Heston repriced', finalStatus: 'PASS',
    nextEventLabel: 'Earnings',
    ...over,
  } as unknown as TradeCardData;
}

const ROW = {
  id: 'TST|100|2027-04-16|C', symbol: 'TST', strike: 100, expiry: '2027-04-16', right: 'C',
  dte: 130, dteTotal: 130, price: 2.5, delta: 0.45, theta: -0.05, ivRank: 10, iv: 30, ivPercentile: 10,
  spread: 0.1, volume: 100, score: 72, contractConfidence: 'PASS',
};

function daysAgo(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() - n);
  const pad = (v: number) => String(v).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T10:00:00`;
}

const CONTEXT = { direction: 'Bullish', horizon: 'Position (90-105d)', holdMin: 90, holdMax: 105 };

interface Case {
  name: string;
  card: Partial<TradeCardData>;
  eventWindow: Record<string, number>;
  timestamp: string;
  zone: 'red' | 'yellow' | 'none';
  daysNow: number;
  reason: string | null;
  side: 'PASS' | 'CAUTION' | 'REJECT';
}

const CASES: Case[] = [
  {
    name: 'yellow',
    card: { ...YELLOW_EARNINGS.card, nextEventDays: 63 },
    eventWindow: YELLOW_EARNINGS.eventWindow,
    timestamp: scannedToday(),
    zone: 'yellow', daysNow: 63, reason: YELLOW_EARNINGS.reason, side: 'CAUTION',
  },
  {
    name: 'aged: yellow at the scan, red today',
    card: { earningsDays: 30, earningsHold: true, earningsVeto: false, earningsReason: 'You will hold through earnings', nextEventDays: 30 },
    eventWindow: YELLOW_EARNINGS.eventWindow,
    timestamp: daysAgo(15),
    zone: 'red', daysNow: 15, reason: 'Earnings in 15d, inside the 21d reject window', side: 'REJECT',
  },
  {
    name: 'old-style result: veto_days 105, reject_days 21, earningsVeto, d 63',
    card: { earningsDays: 63, earningsVeto: true, nextEventDays: 63 },
    eventWindow: { reject_days: 21, caution_days: 45, veto_days: 105 },
    timestamp: scannedToday(),
    zone: 'red', daysNow: 63, reason: RED_EARNINGS.reason, side: 'REJECT',
  },
  {
    name: 'none: past the hold',
    card: { earningsDays: 120, earningsVeto: false, earningsHold: false, nextEventDays: 120 },
    eventWindow: YELLOW_EARNINGS.eventWindow,
    timestamp: scannedToday(),
    zone: 'none', daysNow: 120, reason: null, side: 'PASS',
  },
];

function seed(c: Case): TradeCardData {
  const card = makeCard(c.card);
  act(() => {
    useScanStore.setState({
      scanResult: {
        scan_id: 's', timestamp: c.timestamp, rejected: [], candidates: [card], event_window: c.eventWindow,
      },
      previousRun: undefined, context: CONTEXT, combinedRegime: 'PASS', selectedSymbol: 'TST',
      scanOverrides: {}, pickedContracts: {},
    } as any);
    useIvThresholdsStore.setState({ thresholds: IV_SHIPPED, status: 'ready', error: null, overrides: {} });
    useEventThresholdsStore.setState({ thresholds: EVENT_SHIPPED, status: 'ready', error: null });
    useTradeCardUiStore.setState({ activeCard: { card, rrPending: false } });
  });
  return card;
}

beforeEach(() => {
  echoStoredThresholds(api as unknown as Parameters<typeof echoStoredThresholds>[0]);
  (api.getCandles as jest.Mock).mockResolvedValue([]);
  (api.getContracts as jest.Mock).mockResolvedValue([ROW]);
});

const flag = () => document.querySelector('[data-earnings-flag]');

describe.each(CASES)('$name', (c) => {
  it("Step 7's gate gives the expected verdict", () => {
    const card = seed(c);
    const context = useScanStore.getState().context;
    const gate = earningsGateFor(card, c.timestamp, {
      rejectDays: c.eventWindow.reject_days,
      vetoDays: scanVetoDays(c.eventWindow as any, context),
      holdCautionDays: scanHoldCautionDays(c.eventWindow as any, context),
    });
    expect([gate.zone, gate.daysNow, gate.reason]).toEqual([c.zone, c.daysNow, c.reason]);
  });

  it('the Step 7 rail agrees', () => {
    seed(c);
    render(<TradeCardContextRail />);
    const row = document.querySelector('[data-gate-label="Earnings outside reject window"]')!;
    expect(row.getAttribute('data-status')).toBe(c.side);
    if (c.reason) expect(screen.getByText(c.reason)).toBeInTheDocument();
  });

  it('Step 5 shows the same verdict, day count and sentence', () => {
    seed(c);
    render(<Step5Page />);
    expect(sideVerdict('TST', 'event')).toBe(c.side);
    expect(gateOf('TST')).toBe(c.side);
    const line = document.querySelector('[data-cell="earnings-reason"]');
    if (c.reason === null) {
      expect(line).toBeNull();
    } else {
      expect(line!.getAttribute('data-zone')).toBe(c.zone);
      expect(line!.getAttribute('data-days')).toBe(String(c.daysNow));
      expect(line!.textContent).toBe(`Earnings: ${c.reason}`);
    }
    expectPageCopy();
  });

  it('Step 4 flags it the same way', () => {
    seed(c);
    render(<Step4Page />);
    if (c.reason === null) {
      expect(flag()).toBeNull();
    } else {
      expect(flag()!.getAttribute('data-zone')).toBe(c.zone);
      expect(flag()!.getAttribute('data-days')).toBe(String(c.daysNow));
      expect(flag()!.getAttribute('title')).toBe(c.reason);
    }
  });

  it('Step 6 flags it the same way', async () => {
    seed(c);
    render(<Step6Page />);
    await screen.findByText('A — RECOMMENDED');
    if (c.reason === null) {
      expect(flag()).toBeNull();
    } else {
      expect(flag()!.getAttribute('data-zone')).toBe(c.zone);
      expect(flag()!.getAttribute('data-days')).toBe(String(c.daysNow));
      expect(flag()!.getAttribute('title')).toBe(c.reason);
    }
  });
});

describe('Step 5 states the windows it grades earnings against', () => {
  const windowSentence = () => document.querySelector('[data-part="event-window"]')!.textContent;

  it('yellow band: caution runs to the hold, other events keep the scan window', () => {
    seed(CASES[0]);
    render(<Step5Page />);
    expect(windowSentence()).toBe(
      'Earnings < 21d → REJECT; < 105d → CAUTION; else → PASS. Other events < 21d → REJECT; < 45d → CAUTION; else → PASS.',
    );
  });

  it('old-style result: never names the 21d window as the earnings reject', () => {
    seed(CASES[2]);
    render(<Step5Page />);
    expect(windowSentence()).toBe(
      'Earnings < 105d → REJECT; ≥ 105d → PASS; CAUTION: no reachable interval. Other events < 21d → REJECT; < 45d → CAUTION; else → PASS.',
    );
  });
});

/* The flag is a flag: scores, row status and order are what they were. */
describe('Steps 4 and 6 change nothing but the flag', () => {
  const flagged: Case = CASES[2];
  const clean: Case = { ...CASES[3], eventWindow: flagged.eventWindow, card: { earningsDays: 120, nextEventDays: 63 } };

  /** Every table row's status and text, with the flag itself removed. */
  function rows(): Array<[string | null, string]> {
    return [...document.querySelectorAll<HTMLElement>('[data-status]')].map((el) => {
      const copy = el.cloneNode(true) as HTMLElement;
      copy.querySelectorAll('[data-earnings-flag]').forEach((f) => f.remove());
      return [el.getAttribute('data-status'), copy.textContent ?? ''];
    });
  }

  it('Step 4', () => {
    seed(clean);
    render(<Step4Page />);
    const before = rows();
    cleanup();
    seed(flagged);
    render(<Step4Page />);
    expect(flag()).not.toBeNull();
    expect(before.length).toBeGreaterThan(0);
    expect(rows()).toEqual(before);
  });

  it('Step 6', async () => {
    seed(clean);
    render(<Step6Page />);
    await screen.findByText('A — RECOMMENDED');
    const before = rows();
    cleanup();
    seed(flagged);
    render(<Step6Page />);
    await screen.findByText('A — RECOMMENDED');
    expect(flag()).not.toBeNull();
    expect(before.length).toBeGreaterThan(0);
    expect(rows()).toEqual(before);
  });
});

/* A print that passed since the scan, and a date that was never known: Step 5
 * gives the rail's verdict -- CAUTION for a single stock, nothing for an ETF. */
const PASSED_NOTE = 'Earnings: date unknown — the print may already have passed since the scan; re-run the scan';
const UNKNOWN_NOTE = 'Earnings: date unknown — no earnings date on file';

const passed = (card: Partial<TradeCardData>) => ({
  card: { earningsDays: 5, earningsVeto: true, nextEventDays: 5, isEtf: false, ...card },
  timestamp: daysAgo(10),
});
const unknown = (card: Partial<TradeCardData>) => ({
  card: { earningsDays: null, earningsUnknown: true, nextEventDays: null, nextEventLabel: null, isEtf: false, ...card },
  timestamp: scannedToday(),
});

describe.each([
  { name: 'passed since the scan, single stock', ...passed({}), rail: 'CAUTION', side: 'CAUTION', note: PASSED_NOTE },
  { name: 'passed since the scan, ETF', ...passed({ isEtf: true }), rail: 'PASS', side: 'PASS', note: null },
  { name: 'unknown date, single stock', ...unknown({}), rail: 'CAUTION', side: 'CAUTION', note: UNKNOWN_NOTE },
  { name: 'unknown date, ETF', ...unknown({ isEtf: true }), rail: 'PASS', side: 'PASS', note: null },
])('$name', ({ card, timestamp, rail, side, note }) => {
  const c = { ...CASES[0], card, timestamp };

  it('the Step 7 rail', () => {
    seed(c);
    render(<TradeCardContextRail />);
    expect(document.querySelector('[data-gate-label="Earnings date"]')!.getAttribute('data-status')).toBe(rail);
    expect(document.querySelector('[data-gate-label="Earnings outside reject window"]')).toBeNull();
  });

  it('Step 5 agrees and says why', () => {
    seed(c);
    render(<Step5Page />);
    expect(sideVerdict('TST', 'event')).toBe(side);
    expect(gateOf('TST')).toBe(side);
    expect(document.querySelector('[data-cell="earnings-reason"]')?.textContent ?? null).toBe(note);
    // An unknown date is not "an event inside this horizon's window".
    expect(screen.queryByText(/on an event inside this horizon's window/)).toBeNull();
    expectPageCopy();
  });
});

describe('a dividend is still graded on its own when the earnings print has passed', () => {
  it('dividend 3d out: Step 5 stays REJECT', () => {
    seed({ ...CASES[0], ...passed({ nextEventDays: 3, nextEventLabel: 'Dividend' }) });
    render(<Step5Page />);
    expect(sideVerdict('TST', 'event')).toBe('REJECT');
    expect(screen.getByText(/Dividend — score penalty, not a send veto/)).toBeInTheDocument();
  });
});
