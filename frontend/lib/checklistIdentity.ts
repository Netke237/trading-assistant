/**
 * #936 — the Step 7 pre-trade checklist gate, and what an identity verdict does
 * to it: a contract that is not clear is not graded.
 */
import type { IdentitySlot } from '@/lib/contractIdentityGate';

export interface Gate {
  label:  string;
  /** What the gate grades. `contract` gates are computed from the contract's
   *  own figures (or, for the score, partly from them). */
  kind:   'stock' | 'contract';
  status: 'PASS' | 'CAUTION' | 'REJECT';
  /** Non-redundant hover detail — the actual value behind the gate, not a
   *  repeat of `label`. */
  detail: string;
  /** Printed under the row: the earnings sentence Step 7 shows. */
  note?: string;
}

/** The reason replaces each contract gate's figure. Stock gates are unchanged. */
export function withIdentity(gates: Gate[], identity: IdentitySlot | undefined): Gate[] {
  if (!identity || identity.status === 'clear') return gates;
  const blocked = identity.status === 'conflicting';
  return gates.map((g) => g.kind !== 'contract' ? g : {
    label: g.label,
    kind: g.kind,
    status: blocked ? 'REJECT' : 'CAUTION',
    detail: identity.reason!,
    note: `${blocked ? 'BLOCKED' : 'UNVERIFIED'} — ${identity.reason}`,
  });
}
