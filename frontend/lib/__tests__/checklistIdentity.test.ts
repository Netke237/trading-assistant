import { withIdentity, type Gate } from '@/lib/checklistIdentity';

// #936 — a gate is withheld because it grades the CONTRACT (its `kind`), never
// because of what its label happens to say.

const gates: Gate[] = [
  { label: 'Renamed contract gate', kind: 'contract', status: 'PASS', detail: 'figure' },
  { label: 'Score ≥ 55', kind: 'stock', status: 'PASS', detail: 'stock figure' },
];

it('blocks by kind, whatever the label', () => {
  const [contract, stock] = withIdentity(gates, { status: 'conflicting', reason: 'Why.' });
  expect(contract).toMatchObject({ status: 'REJECT', detail: 'Why.', note: 'BLOCKED — Why.' });
  expect(stock).toBe(gates[1]);
});

it('cautions an unverified contract gate and leaves a clear card alone', () => {
  expect(withIdentity(gates, { status: 'unverified', reason: 'Why.' })[0])
    .toMatchObject({ status: 'CAUTION', note: 'UNVERIFIED — Why.' });
  expect(withIdentity(gates, { status: 'clear', reason: null })).toBe(gates);
  expect(withIdentity(gates, undefined)).toBe(gates);
});
