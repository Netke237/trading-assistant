# OPTIONS-PROFILES-MEASURE code audit, round 2 (scope: 648aeb9e..HEAD, fix commit 12bcba66)

Result: ZERO gate findings.

Checked:
- F1 shortlist: `_shortlist_status` requires >=60 selection and >=20 held-out dates with both arms, un-thin flags and a reported diff and SE in both partitions; the global `dates_ge_20` is no longer used. `recommend` returns keep only when top-10 is not below -z*SE in both partitions; it never returns candidate change. Tests cover thin held-out, top-10 worse in either partition, and None diff.
- F2: `analyse_sweep` returns the capped verdict with `recommendation` None for any iv_modelled or verdict_cap sweep, numbers kept. Only `trend_floor_underlying` (iv_modelled False, no cap) can reach the candidate verdict, and only when plateau and held-out pass. The `analyse_sweep` default is iv_modelled=True and the only caller that passes False is `gate_sweep` with metric `fwd_atr`. Registry status is thin for every modelled or capped sweep, so status and verdict agree.
- F3: `normalise_dsn` handles postgresql+x, postgres+x, plain postgresql and postgres schemes. The URL is not printed (test asserts stderr and stdout are clean).
- Fixture diff: only the shortlist reason and thin_reason strings changed, consistent with the new code. FIXTURE header unchanged, `meta.source` fixture.
- 268 tests pass on Python 3.11.9. No DB, config or profile edits in the diff.

Non-gate observation (not counted): no fixture-regeneration command is documented and the fixture bars are not stored, so exact regeneration could not be re-run; the content diff is consistent with the code change. The verdicts.md legend says measured applies only to underlying-only values, while shortlist can also be measured.

GATE FINDINGS: 0
