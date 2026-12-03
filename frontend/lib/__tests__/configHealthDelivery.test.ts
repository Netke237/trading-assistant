// NOTIFY-DELIVERY-HEALTH: the `delivery` part of the health report and its tier.
import { parseConfigHealth, tierOf, fingerprintOf, deliveryHeadline, TIER_SHORT_LABEL, TIER_TONE,
  MAX_REPORT_AGE_MS, type HealthView } from '@/lib/configHealth';
import {
  CLEAN_REPORT, ERROR_REPORT, STALE_REPORT, WARNING_REPORT, DELIVERY_FAILING_REPORT,
  DELIVERY_UNVERIFIED_REPORT,
} from '@/lib/testFixtures/configHealth';

const NOW = 1_000_000_000;
const view = (over: Partial<HealthView> = {}): HealthView => ({
  status: 'ready', report: CLEAN_REPORT, error: null, fetchedAt: NOW, multiWorker: false, now: NOW, ...over,
});
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));

describe('parseConfigHealth delivery', () => {
  it('D1: delivery fixtures parse to themselves', () => {
    for (const r of [CLEAN_REPORT, DELIVERY_FAILING_REPORT, DELIVERY_UNVERIFIED_REPORT]) {
      expect(parseConfigHealth(clone(r))).toEqual(r);
    }
  });
  it('D2: a missing delivery key is refused (an old backend fails closed)', () => {
    const r = clone(CLEAN_REPORT) as unknown as Record<string, unknown>;
    delete r.delivery;
    expect(() => parseConfigHealth(r)).toThrow('delivery: missing');
  });
  it('D3: malformed entries are refused, naming the path', () => {
    const bad = (e: unknown) => ({ ...clone(CLEAN_REPORT), delivery: [e] });
    const ok = { channel: 'gmail', state: 'failing', reason: 'x', at: 1 };
    expect(() => parseConfigHealth({ ...clone(CLEAN_REPORT), delivery: 'x' })).toThrow('delivery:');
    expect(() => parseConfigHealth(bad('x'))).toThrow('delivery[0]: expected an object');
    expect(() => parseConfigHealth(bad({ ...ok, state: 'weird' }))).toThrow('delivery[0].state');
    expect(() => parseConfigHealth(bad({ ...ok, at: '1' }))).toThrow('delivery[0].at');
    expect(() => parseConfigHealth(bad({ ...ok, channel: 3 }))).toThrow('delivery[0].channel');
    expect(() => parseConfigHealth(bad({ ...ok, reason: null }))).toThrow('delivery[0].reason');
  });
  it('D4: `ok` is still the config verdict: delivery does not contradict it', () => {
    expect(parseConfigHealth(clone(DELIVERY_FAILING_REPORT)).ok).toBe(true);
  });
});

describe('tierOf delivery', () => {
  it('D5: a failing or unverified channel is never clean', () => {
    expect(tierOf(view({ report: DELIVERY_FAILING_REPORT }))).toBe('delivery');
    expect(tierOf(view({ report: DELIVERY_UNVERIFIED_REPORT }))).toBe('delivery');
  });
  it('D6: precedence error > stale > delivery > multiworker > warning', () => {
    const d = DELIVERY_FAILING_REPORT.delivery;
    expect(tierOf(view({ report: { ...ERROR_REPORT, delivery: d } }))).toBe('error');
    expect(tierOf(view({ report: { ...STALE_REPORT, delivery: d } }))).toBe('stale');
    expect(tierOf(view({ report: DELIVERY_FAILING_REPORT, multiWorker: true }))).toBe('delivery');
    expect(tierOf(view({ report: { ...WARNING_REPORT, delivery: d } }))).toBe('delivery');
  });
  it('D7: an aged report is unknown, not a frozen delivery verdict', () => {
    expect(tierOf(view({ report: DELIVERY_FAILING_REPORT, fetchedAt: NOW - MAX_REPORT_AGE_MS - 1 }))).toBe('unknown');
  });
  it('D8: tone and label', () => {
    expect(TIER_TONE.delivery).toBe('caution');
    expect(TIER_SHORT_LABEL.delivery).toBe('Alerts need attention');
  });
  it('D9: the fingerprint changes with the delivery entries', () => {
    const a = fingerprintOf(view({ report: DELIVERY_FAILING_REPORT }));
    const b = fingerprintOf(view({ report: DELIVERY_UNVERIFIED_REPORT }));
    expect(a).not.toBe('');
    expect(a).not.toBe(b);
    const c = clone(DELIVERY_FAILING_REPORT);
    c.delivery[0].reason = 'Gmail send failed';
    expect(fingerprintOf(view({ report: c }))).not.toBe(a);
  });
});

describe('deliveryHeadline', () => {
  it('D10: failing names the channel and reason and points to Settings', () => {
    expect(deliveryHeadline(DELIVERY_FAILING_REPORT.delivery))
      .toBe('Gmail alerts are failing: Gmail rejected the login. Open Settings > Notifications.');
  });
  it('D11: unverified and unreadable have their own sentence; one per entry', () => {
    expect(deliveryHeadline(DELIVERY_UNVERIFIED_REPORT.delivery))
      .toBe('Telegram alerts have not been verified since the backend restarted. Open Settings > Notifications.');
    expect(deliveryHeadline([{ channel: '', state: 'unreadable', reason: 'Delivery status could not be read', at: 0 }]))
      .toBe('Alert delivery status could not be read.');
    expect(deliveryHeadline([...DELIVERY_FAILING_REPORT.delivery, ...DELIVERY_UNVERIFIED_REPORT.delivery]))
      .toContain('Telegram alerts have not been verified');
  });
});
