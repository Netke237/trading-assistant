import { confidenceTier, confidenceTone } from '@/lib/confidenceText';

// Mirrors backend/config/scoring_rules.yaml's confidence_gate
// (cautionBelow: 50, rejectBelow: 35).
describe('confidenceTier', () => {
  it('returns "high" for confidence >= 50', () => {
    expect(confidenceTier(50)).toBe('high');
    expect(confidenceTier(100)).toBe('high');
  });

  it('returns "moderate" (not "medium") for confidence 35-49', () => {
    expect(confidenceTier(35)).toBe('moderate');
    expect(confidenceTier(49)).toBe('moderate');
    expect(confidenceTier(40)).toBe('moderate');
  });

  it('returns "low" for confidence < 35', () => {
    expect(confidenceTier(34)).toBe('low');
    expect(confidenceTier(0)).toBe('low');
  });

  it('returns "unknown" for null/undefined', () => {
    expect(confidenceTier(null)).toBe('unknown');
    expect(confidenceTier(undefined)).toBe('unknown');
  });
});

describe('confidenceTone', () => {
  it('returns "pass" for high tier', () => {
    expect(confidenceTone('high')).toBe('pass');
  });

  it('returns "caution" for moderate tier', () => {
    expect(confidenceTone('moderate')).toBe('caution');
  });

  it('returns "reject" for low tier', () => {
    expect(confidenceTone('low')).toBe('reject');
  });

  // Missing confidence = Unvalidated (fewer than 20 non-overlapping setups),
  // capped at CAUTION by the backend, so it reads in the caution tone.
  it('returns "caution" for unknown tier (Unvalidated)', () => {
    expect(confidenceTone('unknown')).toBe('caution');
  });
});

describe('confidenceTier with custom thresholds', () => {
  const t = { cautionBelow: 60, rejectBelow: 40 };
  it('uses >= cautionBelow for high and >= rejectBelow for moderate', () => {
    expect(confidenceTier(60, t)).toBe('high');
    expect(confidenceTier(59, t)).toBe('moderate');
    expect(confidenceTier(40, t)).toBe('moderate');
    expect(confidenceTier(39, t)).toBe('low');
  });
  it('keeps the default 50/35 boundaries without thresholds', () => {
    expect(confidenceTier(50)).toBe('high');
    expect(confidenceTier(49)).toBe('moderate');
    expect(confidenceTier(35)).toBe('moderate');
    expect(confidenceTier(34)).toBe('low');
  });
});
