# P01 · Validated identity in new saved results

## Scope and decisions

PR #996 merged into integration/trend-validation-875 at 4d8fbff9. Its tree matched the reviewed head f2fdd706. This follow-up covers the new report, phone job and scheduled result projection in [the integration plan](P01-936-integration-plan.md). The implementation was exercised only on synthetic data. Production recovery, release and live effects remain outside this approval.

Only trusted Options dispatch may preserve contract labels and expiry strings in supported v3 results. Each value must agree with the validated identity at its exact candidate, alternative or leg position. A selected contract can be independent of a declared spread. Missing or invalid choice positions stay unavailable. Path-only refusals become inline flags for phone consumers. Phone cards hide invalid strike and leg quantity values without replacing them with zeros. Legacy and unclassified projection cannot establish Options provenance.

An older scheduled result with a malformed alternative or leg cannot serve as a typed rank baseline. When validation errors are confined to those choice fields the next scan proceeds without rank deltas. No historical rows are rewritten, no other run is selected and unrelated validation errors retain the existing failure path.

## Verification

- All eight [#935 cases](baseline/P01-935-evidence.md) failed on 4d8fbff9 with --runxfail. They are now ordinary tests. The positive Options fixtures use the current schema. A separate negative case checks unsupported version 99.
- Temporary SQLite and in-process ASGI tests compare the original job, schedule and linked report with the phone card. A valid UPS 110.125 call retains its full label. A conflicting label and date lose both label and expiry. A 115/120 call spread retains June and July expiries, actions, order and quantities. A second scheduled dispatch completes after a synthetic malformed choice and a fresh read confirms the first record is unchanged.
- Windows Python 3.11.9. At 98261319 the seven changed-path suites passed 277 tests. The wider pre-audit suite and additional schema and non-Options tests are reported separately in the PR. Frontend typechecking, state verification and whitespace checks passed.
- Five in-memory mutations at 98261319 were detected. Accepting any label or date failed the eight original cases. Compacting a malformed alternative failed one. Bypassing uncertain structure handling failed four. Ignoring path flags failed one. Dropping alternate leg expiry failed one.

## Independent review

| Stage | Target | Result |
| --- | --- | --- |
| Standards and spec | 4d8fbff9..8c6aa5f78 | Standards found no blocking issue. Spec review found a lost path-only strike flag and failure of a subsequent scheduled scan on malformed alternatives. Seven regressions failed before c219075f and passed afterward. |
| Projection gate round 1, projectiongate | 4d8fbff9..c219075f | One finding. A leg strike of 105.0001 could still be displayed after its expiry was refused. Two new red tests covered this and related invalid numbers. |
| Projection gate round 2, projectionrecheck | c219075f..98261319 and interactions | Clean, zero findings. The invalid strike is unavailable and its sibling retains 100.125, its own expiry and quantity. |

The full P01 audit remains open. This review does not change the original capped record. The original source before producer conversion, historical read and restore paths, cross-copy checks on reads, desktop and phone action authorization, browser evidence and #937 remain separate work. The workflow design in #996 does not itself grant authority to change authentication or activate orders.
