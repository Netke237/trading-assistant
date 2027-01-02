/**
 * #937 parity, T2: the desktop trade card and the phone trade card on one
 * hand-written, synthetic fixture (backend/tests/fixtures/ups_display_parity.json;
 * plan docs/search-profiles/redesign/P01-937-parity-plan.md). The backend test
 * test_display_parity.py holds the fixture's phone cards against the real
 * readers; this file holds what each screen prints from them.
 *
 * Every expected string is a literal. The differences pinned here are listed in
 * docs/search-profiles/redesign/P01-937-parity-differences.md.
 */
import { act, cleanup, render, screen, within } from '@testing-library/react';
import { TradeCard } from '@/components/organisms/TradeCard';
import { UnverifiedScanNotice } from '@/components/organisms/UnverifiedScanNotice';
import { TradeCardScreen } from '@/components/mobile/ScanJobs/TradeCardScreen';
import { setApiBase } from '@/lib/apiBase';
import { cardIdentityGate } from '@/lib/contractIdentityGate';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { resetLockState } from '@/lib/mobile/lockState';
import { resetOrderChoices } from '@/lib/mobile/orderChoice';
import type { CardSource } from '@/lib/mobile/scanJobs';
import { useScanStore, type ScanResult } from '@/lib/scanStore';
import type { TradeCardData } from '@/types/domain';
import { JOB_ID, RUN_ID, cardBody, orderCheckWire } from '../__mocks__/mobileScanFakes';
import fixture from '../../backend/tests/fixtures/ups_display_parity.json';

jest.mock('@/lib/api', () => ({ api: {
  getStructuralStop: jest.fn(), getStockQuote: jest.fn(), getContractQuote: jest.fn(),
  getFirstPassageEstimate: jest.fn(), getExitPlan: jest.fn(),
} }));
jest.mock('@/components/organisms/InlineChartPanel', () => ({ InlineChartPanel: () => null }));
jest.mock('next/navigation', () => ({ usePathname: () => '/screener/step-7-trade-card' }));

// ── The fixture as the desktop's own types ─────────────────────────────────
// JSON imports widen every string, so each union is narrowed by a check. All
// other fields are type-checked as they stand: a missing one fails typecheck.

function one<const T extends string>(value: string, allowed: readonly T[]): T {
  const found = allowed.find((a) => a === value);
  if (found === undefined) throw new Error(`fixture: "${value}" is not one of ${allowed.join(', ')}`);
  return found;
}

const STATUSES = ['PASS', 'CAUTION', 'REJECT'] as const;

const typedCard = (c: (typeof fixture.scan.candidates)[number]): TradeCardData => ({
  ...c,
  direction: one(c.direction, ['Bullish', 'Bearish']),
  status: one(c.status, STATUSES),
  finalStatus: one(c.finalStatus, STATUSES),
  stockConfidence: one(c.stockConfidence, STATUSES),
  contractConfidence: one(c.contractConfidence, STATUSES),
  contractDetails: { ...c.contractDetails, right: one(c.contractDetails.right, ['C', 'P']) },
  entry: { ...c.entry, orderType: one(c.entry.orderType, ['Limit']) },
  exit: {
    ...c.exit,
    rrRiskBasis: one(c.exit.rrRiskBasis, ['full_premium']),
    targetSource: one(c.exit.targetSource, ['arithmetic']),
    targets: c.exit.targets.map((t) => ({ ...t, pricingMethod: one(t.pricingMethod, ['BS repriced (IV-derived)']) })),
  },
  rrModel: one(c.rrModel, ['BS repriced (IV-derived)']),
  spreadType: one(c.spreadType, ['single']),
  contractIdentity: {
    ...c.contractIdentity,
    primary: c.contractIdentity.primary === null ? null : one(c.contractIdentity.primary, ['conflict']),
  },
});

const SCAN: ScanResult = { ...fixture.scan, candidates: fixture.scan.candidates.map(typedCard), rejected: [] };

/** The same scan as one saved before contracts were checked. */
const UNCHECKED: ScanResult = {
  ...SCAN,
  identity_checked: undefined,
  candidates: SCAN.candidates.map((c) => ({ ...c, contractIdentity: undefined })),
};

type Sym = 'UPS' | 'BRK.B' | 'MSFT';
const SYMBOLS: readonly Sym[] = ['UPS', 'BRK.B', 'MSFT'];
type Kind = 'manual' | 'job' | 'scheduled';

const REASON = "This contract's expiry did not match its other saved details, so it cannot be quoted, tracked or ordered. Run a new scan.";
const UNVERIFIED = 'This scan was saved before contracts were checked, so its contracts cannot be verified. Run a new scan to trade.';
const BEARISH = 'Bearish setups are not validated yet, so no opening order is placed for them.';
const DASH = '—';

// ── The desktop card ───────────────────────────────────────────────────────

function desktop(scan: ScanResult, symbol: Sym) {
  const card = scan.candidates.find((c) => c.symbol === symbol);
  if (!card) throw new Error(`no ${symbol} in the fixture`);
  render(<TradeCard data={card} identity={cardIdentityGate(scan.identity_checked, card)} />);
  const identity = screen.getByRole('region', { name: 'Selected stock and contract' });
  const headline = within(identity).getByRole('group', { name: 'Contract identity' });
  const details = screen.getByRole('region', { name: 'Contract Details' });
  return {
    headline,
    details,
    /** The value under one Contract Details label. */
    detail: (label: string) => within(details).getByText(label).nextElementSibling?.textContent,
    /** The badge beside the symbol and price (the tooltip text is left out). */
    headerBadge: () => within(identity).getByText(symbol, { selector: 'span' }).parentElement!
      .nextElementSibling!.firstElementChild!.textContent,
    finalStatus: () => screen.getByText('Final Status').nextElementSibling!.firstElementChild!.textContent,
    stockMeta: () => screen.getByRole('button', { name: /Stock Qualification/ }).textContent,
    contractMeta: () => screen.getByRole('button', { name: /Contract Qualification/ }).textContent,
    text: () => document.body.textContent ?? '',
  };
}

// ── The phone card ─────────────────────────────────────────────────────────

const API = 'https://api.example.test';
const RUN: Record<Kind, { origin: 'manual' | 'phone' | 'schedule'; id: string; path: string }> = {
  manual: { origin: 'manual', id: SCAN.scan_id, path: `/manual/options/${SCAN.scan_id}` },
  job: { origin: 'phone', id: JOB_ID, path: `/${JOB_ID}` },
  scheduled: { origin: 'schedule', id: RUN_ID, path: `/scheduled/${RUN_ID}` },
};

const sourceOf = (kind: Kind, symbol: Sym): CardSource => {
  if (kind === 'manual') return { kind, mode: 'options', scanId: SCAN.scan_id, symbol };
  if (kind === 'job') return { kind, jobId: JOB_ID, symbol };
  return { kind, runId: RUN_ID, symbol };
};

/** The order check the server would answer for this card (fixture `order`). */
function checkFor(scanKind: 'checked' | 'unchecked', symbol: Sym) {
  const want = fixture.order[scanKind][symbol];
  return typeof want === 'string'
    ? orderCheckWire({ contract: want })
    : orderCheckWire({ state: 'blocked', contract: null, reasons: [{ ...want, fix: 'Server fix words.' }] });
}

const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await jest.advanceTimersByTimeAsync(10); });

async function phone(scanKind: 'checked' | 'unchecked', symbol: Sym, kind: Kind = 'manual') {
  const run = RUN[kind];
  const golden = fixture.phone[scanKind][symbol];
  // The job and scheduled copies store no company name (test_display_parity.py ORIGIN_ONLY).
  const card = kind === 'manual' ? golden : { ...golden, company: null };
  const answers: Record<string, unknown> = {
    [`${API}/api/scan-jobs${run.path}/card/${symbol}`]: cardBody('options', card, {
      origin: run.origin, id: run.id, scan_id: kind === 'manual' ? SCAN.scan_id : null,
      finished_at: SCAN.timestamp,
      ...(fixture.phone.identity_unverified[scanKind] ? { identity_unverified: true } : {}),
    }),
    [`${API}/api/phone-orders/checks/${run.origin}/${run.id}/${symbol}`]: checkFor(scanKind, symbol),
  };
  window.fetch = jest.fn(async (url: string) => (url in answers
    ? { status: 200, ok: true, json: async () => answers[url] }
    : { status: 404, ok: false, json: async () => null })) as unknown as typeof window.fetch;
  render(<TradeCardScreen source={sourceOf(kind, symbol)} />);
  await settle();

  const box = screen.getByRole('region', { name: 'Paper order' });
  const head = screen.getByRole('article', { name: symbol });
  /** The value printed beside a label, or undefined when the label is not there. */
  // A field is a box of exactly a label and its value: "Contract" is also a section title.
  const field = (section: string, label: string) => within(screen.getByRole('region', { name: section }))
    .queryAllByText(label).find((el) => el.parentElement!.children.length === 2)?.nextElementSibling?.textContent;
  return {
    box,
    head,
    headBadge: () => head.firstElementChild!.lastElementChild!.textContent,
    headField: (label: string) => within(head).getByText(label).nextElementSibling?.textContent,
    contract: (label: string) => field('Contract', label),
    score: (label: string) => field('Score breakdown', label),
    prepare: () => screen.queryByRole('button', { name: 'Prepare paper order' }),
    outsideBox: () => {
      const copy = document.body.cloneNode(true) as HTMLElement;
      copy.querySelectorAll('[aria-label="Paper order"]').forEach((b) => b.remove());
      return copy.textContent ?? '';
    },
  };
}

const originalFetch = window.fetch;

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(new Date('2026-12-16T15:05:00+00:00'));
  localStorage.clear();
  setApiBase(API);
  resetLockState();
  resetOrderChoices();
});

afterEach(() => {
  cleanup();
  setApiBase(null);
  window.fetch = originalFetch;
  jest.useRealTimers();
});

it('a clear call (UPS): desktop and phone show the same strike, side, expiry, DTE, premium and score', async () => {
  const d = desktop(SCAN, 'UPS');
  expect(within(d.headline).getByText('$110 Call')).toBeInTheDocument();
  expect(within(d.headline).getByText('Expires 18 June 2027')).toBeInTheDocument();
  expect(within(d.headline).getByText('184 days to expiry · Option mid $8.40 / share')).toBeInTheDocument();
  expect(d.detail('Strike')).toBe('$110');
  expect(d.detail('Right')).toBe('Call');
  expect(d.detail('Expiry')).toBe('2027-06-18');
  expect(d.detail('DTE')).toBe('184d');
  expect(d.detail('Mid')).toBe('$8.40');
  expect(d.detail('Capital at risk')).toBe('$840');
  expect(d.stockMeta()).toBe('›Stock Qualification72/100 · CAUTION · backtested confidence 70%');
  expect(d.contractMeta()).toContain('59/100 · CAUTION');
  expect(d.headerBadge()).toBe('CAUTION');
  expect(d.finalStatus()).toBe('CAUTION');
  expect(d.text()).not.toMatch(/BLOCKED|UNVERIFIED|Contract blocked/);
  cleanup();

  const p = await phone('checked', 'UPS');
  expect(p.contract('Strike')).toBe('110');
  expect(p.contract('Right')).toBe('C');
  expect(p.contract('Expiry')).toBe('2027-06-18');
  expect(p.contract('Days to expiry')).toBe('184');
  expect(p.contract('Mid')).toBe('8.4');
  expect(p.headField('Score')).toBe('72');
  expect(p.score('Stock score')).toBe('72');
  expect(p.score('Contract score')).toBe('59');
  expect(p.score('Trend')).toBe('100');
  expect(p.score('Pullback')).toBe('63');
  expect(p.score('Trigger')).toBe('10');
  expect(p.score('Event score')).toBe('90');
  expect(p.score('Volatility')).toBe('90');
  expect(p.headBadge()).toBe('CAUTION');
  expect(p.headField('Final status')).toBe('CAUTION');
  expect(p.contract('Blocked')).toBeUndefined();
  expect(p.prepare()).toBeInTheDocument();
  // Listed differences: the stored reward/risk is printed on the phone only; no capital figure there.
  expect(screen.getByRole('region', { name: 'Reward and risk' }).textContent).toContain('1.61');
  expect(document.body.textContent).not.toContain('Capital at risk');
});

it('a clear put (BRK.B): fractional strike and a put read the same on both screens', async () => {
  const d = desktop(SCAN, 'BRK.B');
  expect(within(d.headline).getByText('$22.5 Put')).toBeInTheDocument();
  expect(within(d.headline).getByText('Expires 29 January 2027')).toBeInTheDocument();
  expect(within(d.headline).getByText('44 days to expiry · Option mid $1.95 / share')).toBeInTheDocument();
  expect(d.detail('Strike')).toBe('$22.5');
  expect(d.detail('Right')).toBe('Put');
  expect(d.detail('Expiry')).toBe('2027-01-29');
  expect(d.detail('DTE')).toBe('44d');
  expect(d.detail('Mid')).toBe('$1.95');
  expect(d.detail('Capital at risk')).toBe('$195');
  expect(d.stockMeta()).toContain('68/100 · PASS');
  expect(d.contractMeta()).toContain('64/100 · PASS');
  // The desktop symbol header shows the status before gates.
  expect(d.headerBadge()).toBe('PASS');
  expect(d.finalStatus()).toBe('CAUTION');
  cleanup();

  const p = await phone('checked', 'BRK.B');
  expect(p.contract('Strike')).toBe('22.5');
  expect(p.contract('Right')).toBe('P');
  expect(p.contract('Expiry')).toBe('2027-01-29');
  expect(p.contract('Days to expiry')).toBe('44');
  expect(p.contract('Mid')).toBe('1.95');
  expect(p.headField('Score')).toBe('68');
  expect(p.score('Contract score')).toBe('64');
  // The phone header badge shows the final status.
  expect(p.headBadge()).toBe('CAUTION');
  expect(p.headField('Final status')).toBe('CAUTION');
  expect(p.score('Status before gates')).toBe('PASS');
  expect(within(p.box).getByText(BEARISH)).toBeInTheDocument();
  expect(p.prepare()).toBeNull();
});

it('a conflicting call (MSFT): both screens block it and keep its DTE and mid', async () => {
  const d = desktop(SCAN, 'MSFT');
  expect(d.finalStatus()).toBe('BLOCKED');
  expect(screen.getByText(`BLOCKED — ${REASON}`)).toBeInTheDocument();
  expect(within(d.headline).getByText('Contract blocked')).toBeInTheDocument();
  // Listed difference: the desktop keeps the blocked contract's name, strike, call/put and expiry.
  expect(within(d.headline).getByText('$450 Call')).toBeInTheDocument();
  expect(within(d.headline).getByText('Expires 15 January 2027')).toBeInTheDocument();
  expect(within(d.details).getByText('MSFT|450|2027-01-15|C')).toBeInTheDocument();
  expect(d.detail('Strike')).toBe('$450');
  expect(d.detail('Expiry')).toBe('2027-01-15');
  expect(d.detail('Right')).toBe('Call');
  expect(within(d.headline).getByText('30 days to expiry · Option mid $12.30 / share')).toBeInTheDocument();
  expect(d.detail('DTE')).toBe('30d');
  expect(d.detail('Mid')).toBe('$12.30');
  expect(d.detail('Capital at risk')).toBe(DASH);
  expect(d.detail('Delta')).toBe(DASH);
  expect(d.detail('Theta / day')).toBe(DASH);
  expect(d.detail('IV rank')).toBe(DASH);
  expect(d.stockMeta()).toBe('›Stock Qualification81/100 · PASS · backtested confidence 70%');
  expect(d.contractMeta()).toBe(`›Contract Qualification${DASH}`);
  expect(d.headerBadge()).toBe('PASS');
  cleanup();

  const p = await phone('checked', 'MSFT');
  expect(p.contract('Blocked')).toBe(REASON);
  expect(within(p.box).getByText(REASON)).toBeInTheDocument();
  expect(p.headBadge()).toBe('BLOCKED');
  expect(p.headField('Final status')).toBe('BLOCKED');
  expect(p.contract('Contract')).toBe(DASH);
  expect(p.contract('Strike')).toBe(DASH);
  expect(p.contract('Right')).toBe(DASH);
  expect(p.contract('Expiry')).toBe(DASH);
  expect(p.contract('Days to expiry')).toBe('30');
  expect(p.contract('Mid')).toBe('12.3');
  for (const label of ['Delta', 'Theta', 'IV rank', 'IV', 'IV percentile']) expect(p.contract(label)).toBe(DASH);
  expect(p.headField('Score')).toBe('81');
  expect(p.score('Stock score')).toBe('81');
  for (const label of ['Contract score', 'DTE fit', 'Delta score', 'IV attractiveness', 'Liquidity', 'Spread score']) {
    expect(p.score(label)).toBe(DASH);
  }
  // #1105: the phone hides contract confidence and shows BLOCKED in the badge and Final status.
  expect(p.score('Contract confidence')).toBe(DASH);
  expect(p.score('Status before gates')).toBe('PASS');
  expect(p.prepare()).toBeNull();
});

/** Case 4: what each card of the unchecked scan prints, desktop and phone. */
const UNCHECKED_SHOWN = {
  UPS: {
    headline: ['$110 Call', 'Expires 18 June 2027', '184 days to expiry · Option mid $8.40 / share'],
    details: { Strike: '$110', Right: 'Call', Expiry: '2027-06-18', DTE: '184d', Mid: '$8.40',
      'Capital at risk': '$840', Delta: '0.48', 'Theta / day': '−$0.03', 'IV rank': '35' },
    stock: '72/100 · CAUTION', quality: '59/100 · CAUTION', finalStatus: 'CAUTION',
    phone: { Contract: 'UPS|110|2027-06-18|C', Strike: '110', Right: 'C', Expiry: '2027-06-18',
      'Days to expiry': '184', Mid: '8.4' },
    score: '72', contractScore: '59',
  },
  'BRK.B': {
    headline: ['$22.5 Put', 'Expires 29 January 2027', '44 days to expiry · Option mid $1.95 / share'],
    details: { Strike: '$22.5', Right: 'Put', Expiry: '2027-01-29', DTE: '44d', Mid: '$1.95',
      'Capital at risk': '$195', Delta: '-0.42', 'Theta / day': '−$0.02', 'IV rank': '30' },
    stock: '68/100 · PASS', quality: '64/100 · PASS', finalStatus: 'CAUTION',
    phone: { Contract: 'BRK.B|22.5|2027-01-29|P', Strike: '22.5', Right: 'P', Expiry: '2027-01-29',
      'Days to expiry': '44', Mid: '1.95' },
    score: '68', contractScore: '64',
  },
  MSFT: {
    headline: ['$450 Call', 'Expires 15 January 2027', '30 days to expiry · Option mid $12.30 / share'],
    details: { Strike: '$450', Right: 'Call', Expiry: '2027-01-15', DTE: '30d', Mid: '$12.30',
      'Capital at risk': '$1230', Delta: '0.56', 'Theta / day': '−$0.21', 'IV rank': '45' },
    stock: '81/100 · PASS', quality: '66/100 · PASS', finalStatus: 'PASS',
    phone: { Contract: 'MSFT|450|2027-01-15|C', Strike: '450', Right: 'C', Expiry: '2027-01-15',
      'Days to expiry': '30', Mid: '12.3' },
    score: '81', contractScore: '66',
  },
} as const;

it.each(SYMBOLS)('an unchecked scan (%s): both screens refuse the contract with the same sentence', async (symbol) => {
  const want = UNCHECKED_SHOWN[symbol];
  const d = desktop(UNCHECKED, symbol);
  expect(screen.getByText(`UNVERIFIED — ${UNVERIFIED}`)).toBeInTheDocument();
  expect(d.text()).not.toMatch(/BLOCKED|Contract blocked/);
  expect(d.finalStatus()).toBe(want.finalStatus);
  for (const line of want.headline) expect(within(d.headline).getByText(line)).toBeInTheDocument();
  for (const [label, value] of Object.entries(want.details)) expect([label, d.detail(label)]).toEqual([label, value]);
  expect(d.stockMeta()).toContain(want.stock);
  expect(d.contractMeta()).toContain(want.quality);
  cleanup();

  const p = await phone('unchecked', symbol);
  expect(within(p.box).getByText(UNVERIFIED)).toBeInTheDocument();
  expect(p.contract('Blocked')).toBeUndefined();
  // #1105: the phone card shows the unverified banner outside the Paper order box.
  expect(p.outsideBox()).toContain('Unverified scan — saved before contracts were checked');
  for (const [label, value] of Object.entries(want.phone)) expect([label, p.contract(label)]).toEqual([label, value]);
  expect(p.headField('Score')).toBe(want.score);
  expect(p.score('Contract score')).toBe(want.contractScore);
  expect(p.prepare()).toBeNull();
});

it('an unchecked scan: the desktop banner says so on step 7', () => {
  act(() => { useScanStore.setState({ screenerMode: 'options', scanResult: UNCHECKED }); });
  render(<UnverifiedScanNotice />);
  expect(screen.getByText('Unverified scan — saved before contracts were checked')).toBeInTheDocument();
  expect(screen.getByText(
    'Its contracts are shown for reference only and cannot be quoted, tracked, pinned, sent or armed. Run a new scan to trade.',
  )).toBeInTheDocument();
});

it.each(['manual', 'job', 'scheduled'] as const)(
  'the phone reads the same card from a job, a scheduled run and a manual run (%s)', async (kind) => {
    const ups = await phone('checked', 'UPS', kind);
    for (const [label, value] of Object.entries({
      Strike: '110', Right: 'C', Expiry: '2027-06-18', 'Days to expiry': '184', Mid: '8.4',
    })) expect([label, ups.contract(label)]).toEqual([label, value]);
    expect(ups.headField('Score')).toBe('72');
    expect(ups.contract('Blocked')).toBeUndefined();
    // Listed difference: only the manual card carries the company name.
    expect(within(ups.head).queryByText('United Parcel Service') !== null).toBe(kind === 'manual');
    cleanup();

    const msft = await phone('checked', 'MSFT', kind);
    for (const [label, value] of Object.entries({
      Strike: DASH, Right: DASH, Expiry: DASH, 'Days to expiry': '30', Mid: '12.3',
    })) expect([label, msft.contract(label)]).toEqual([label, value]);
    expect(msft.headField('Score')).toBe('81');
    expect(msft.contract('Blocked')).toBe(REASON);
    expect(document.body.textContent).not.toContain('Contract name not stored for background runs');
  },
);

it.each([
  ['checked', 'MSFT'], ['unchecked', 'UPS'], ['unchecked', 'BRK.B'], ['unchecked', 'MSFT'],
] as const)('a blocked or unverified phone card offers no paper order (%s %s)', async (scanKind, symbol) => {
  const p = await phone(scanKind, symbol);
  expect(within(p.box).getByRole('button', { name: 'Check again' })).toBeInTheDocument();
  expect(p.prepare()).toBeNull();
  const links = [...document.querySelectorAll('a')].map((a) => a.getAttribute('href') ?? '');
  expect(links.filter((href) => href.startsWith('#/order'))).toEqual([]);
});

it.each([
  ['UPS', 184], ['BRK.B', 44], ['MSFT', 30],
] as const)('DTE stays the scan\'s on a later day, on both screens (%s)', async (symbol, dte) => {
  // On 2027-01-04 the calendar distances would be 165, 25 and 11.
  jest.setSystemTime(new Date('2027-01-04T15:00:00+00:00'));
  const d = desktop(SCAN, symbol);
  expect(d.detail('DTE')).toBe(`${dte}d`);
  expect(within(d.headline).getByText(new RegExp(`^${dte} days to expiry · `))).toBeInTheDocument();
  cleanup();

  const p = await phone('checked', symbol);
  expect(p.contract('Days to expiry')).toBe(`${dte}`);
  const scannedAt = formatLocalTime(Date.parse('2026-12-16T15:00:00+00:00'));
  expect(screen.getByText(`Scan-time figures from ${scannedAt} - not a live quote.`)).toBeInTheDocument();
});
