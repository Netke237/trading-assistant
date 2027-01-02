/* #936 desktop block — the pure gate. The reason sentences pinned here are the
 * same ones backend/tests/test_contract_identity_wording.py pins. */
import {
  cardIdentityGate, identityReason, scanIdentityFor, UNVERIFIED_REASON,
} from '@/lib/contractIdentityGate';
import { checkedCard, blockedCard, clearIdentityFor } from '../../test-utils/identityFixtures';
import type { AlternativeContract, ContractIdentity, OptionLeg, TradeCardData } from '@/types/domain';

const TAIL = 'so it cannot be quoted, tracked or ordered. Run a new scan.';
const differs = (words: string) => `This contract's ${words} did not match its other saved details, ${TAIL}`;
const UNCHECKABLE = `This contract's saved details could not be checked, ${TAIL}`;

const leg = { strike: 150, right: 'C', expiry: '2027-06-18Z-LEAK', qty: 1, action: 'BUY', bid: 1, ask: 1.2, delta: 0.4 } as unknown as OptionLeg;
const alternative = { symbol: 'AAA', strike: 155, expiry: '2027-06-18Z-LEAK', right: 'C', legs: [leg] } as unknown as AlternativeContract;
const base = {
  symbol: 'AAA', contract: 'AAA|150|2027-06-18Z-LEAK|C',
  spreadType: 'vertical', legs: [leg, leg], alternatives: [alternative],
} as unknown as TradeCardData;

const withIdentity = (patch: Partial<ContractIdentity>): TradeCardData =>
  ({ ...base, contractIdentity: { ...clearIdentityFor(base), ...patch } });

const NONE = { canQuote: false, canPin: false, canTrack: false, canPlace: false, canArm: false };
const ALL = { canQuote: true, canPin: true, canTrack: true, canPlace: true, canArm: true };

describe('identityReason — the backend blocked_reason wording', () => {
  it.each([
    [['expiry'], differs('expiry')],
    [['expiry', 'strike'], differs('strike and expiry')],
    [['right', 'symbol', 'strike'], differs('symbol, strike and call/put')],
    [['right'], differs('call/put')],
    [[], UNCHECKABLE],
    [undefined, UNCHECKABLE],
    [['expiry', 'nonsense'], UNCHECKABLE],
    ['expiry', UNCHECKABLE],
  ])('%j', (parts, sentence) => {
    expect(identityReason(parts)).toBe(sentence);
  });

  it('pins the unverified sentence', () => {
    expect(UNVERIFIED_REASON).toBe(
      'This scan was saved before contracts were checked, so its contracts cannot be verified. Run a new scan to trade.',
    );
  });
});

describe('scanIdentityFor', () => {
  it('a checked card with a clear block is clear and fully actionable', () => {
    const card = checkedCard(base);
    const scan = scanIdentityFor(true, card);
    expect(scan.primary).toEqual({ status: 'clear', reason: null });
    expect(scan.alternatives).toEqual([{ status: 'clear', reason: null }]);
    expect(scan.spreadLegsBlocked).toBe(false);
    expect(cardIdentityGate(true, card).actions).toEqual(ALL);
  });

  it.each([
    ['primary', { primary: 'conflict' as const, primaryParts: ['expiry'] }],
    ['a primary leg', { legs: [null, 'conflict' as const], primaryParts: ['expiry'] }],
  ])('a conflict on %s blocks the primary', (_name, patch) => {
    const gate = cardIdentityGate(true, withIdentity(patch));
    expect(gate.shown).toEqual({ status: 'conflicting', reason: differs('expiry') });
    expect(gate.scan.spreadLegsBlocked).toBe(true);
    expect(gate.scan.alternatives[0]!.status).toBe('clear');
    expect(gate.actions).toEqual(NONE);
    expect(gate.blockReason).toBe(differs('expiry'));
  });

  it.each([
    ['summary', { summary: 'conflict' as const, legs: [null], summaryParts: ['strike'] }],
    ['leg', { summary: null, legs: ['conflict' as const], summaryParts: ['strike'] }],
  ])('a conflict on an alternative %s blocks that alternative only', (_name, verdict) => {
    const scan = scanIdentityFor(true, withIdentity({ alternatives: [verdict] }));
    expect(scan.alternatives).toEqual([{ status: 'conflicting', reason: differs('strike') }]);
    expect(scan.primary.status).toBe('clear');
  });

  it.each([undefined, false])('identity_checked %s reads every slot as unverified', (stamp) => {
    const card = checkedCard(base);
    const gate = cardIdentityGate(stamp, card);
    const slot = { status: 'unverified', reason: UNVERIFIED_REASON };
    expect(gate.scan.primary).toEqual(slot);
    expect(gate.scan.alternatives).toEqual([slot]);
    expect(gate.scan.spreadLegsBlocked).toBe(true);
    expect(gate.actions).toEqual(NONE);
  });

  it.each<[string, TradeCardData]>([
    ['no block', base],
    ['a null block', { ...base, contractIdentity: null }],
    ['a partial block', { ...base, contractIdentity: {} as ContractIdentity }],
    ['short legs', withIdentity({ legs: [null] })],
    ['short alternatives', withIdentity({ alternatives: [] })],
    ['short alternative legs', withIdentity({ alternatives: [{ summary: null, legs: [] }] })],
  ])('fails closed on %s', (_name, card) => {
    const scan = scanIdentityFor(true, card);
    const slot = { status: 'conflicting', reason: UNCHECKABLE };
    expect(scan.primary).toEqual(slot);
    expect(scan.alternatives).toEqual([slot]);
  });

  it('never puts a saved value into the reason', () => {
    const scan = scanIdentityFor(true, blockedCard(base, ['expiry']));
    expect(scan.primary.reason).not.toContain('LEAK');
    expect(identityReason(['2027-06-18Z-LEAK'])).not.toContain('LEAK');
  });
});

describe('cardIdentityGate — the resolved card', () => {
  const single = { ...base, spreadType: 'single', legs: undefined } as unknown as TradeCardData;

  it("a user's different pick (_userOverride) is clear", () => {
    const gate = cardIdentityGate(true, { ...blockedCard(single), _userOverride: true });
    expect(gate.shown.status).toBe('clear');
    expect(gate.actions).toEqual(ALL);
    expect(gate.blockReason).toBeNull();
    expect(gate.scan.primary.status).toBe('conflicting');
  });

  it("a pick on a blocked SPREAD card keeps the scan legs' block: quote only", () => {
    const gate = cardIdentityGate(true, { ...blockedCard(base), _userOverride: true });
    expect(gate.shown.status).toBe('clear');
    expect(gate.actions).toEqual({ ...NONE, canQuote: true });
    expect(gate.blockReason).toBe(differs('expiry'));
  });

  it('no card has no actions', () => {
    expect(cardIdentityGate(true, undefined).actions).toEqual(NONE);
  });
});
