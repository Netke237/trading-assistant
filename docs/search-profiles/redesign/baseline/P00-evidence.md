# P00 evidence

The baseline captures existing Classic behavior at application revision `b259173c`. See [the control ledger and screenshots](README.md), [source reconciliation](sources/README.md), [synthetic restoration and backup proposal](recovery/README.md), and [fixed-clock replay](fixtures/README.md).

| Ticket | Evidence | Remaining gate |
|---|---|---|
| #932 | 80 screenshots, 3,665 control occurrences and 2,881 reconciled changed paths. The checker detects omitted evidence. | Later phases must compare their changed surfaces, including conditional and mobile states, to relevant before evidence. |
| #933 | Five synthetic restore trials per database engine. All trials retained 503 history rows, linked profile data and matching table hashes. | The operator, destination, key custody, thresholds, representative measurements and restore authority require approval and verification before mutation of real data. |
| #934 | Fixed-clock bullish UPS, mirrored bearish, missing data and multi-leg fixtures. Classic scores 71.6 and displays 72, with a durable synthetic contract round trip. | The historical expiry and ID remain unavailable. Implementation previews require signoff before substantial UI changes. |

The initial phase plan audit against `b259173c` cleared with zero findings in round 1. Its earlier evidence commit is `eff6a366`. Keep the integrated review, functional preservation evidence and release decisions separate. The owner authorized synthetic data for this phase while an approved backup is unavailable.

## Integrated review

A standards/spec review required a corrected complete report fixture, additional Classic captures, explicit persistence ownership for legacy upload, isolated fixture test subprocesses, and checks for the saved request controls. The reviewed integration artifact is `e5514434842d41261bbf5615d28a1b884e41a24e`.

Independent gate auditor `p00codeaudit` reviewed the exact `7c89e0ae..e5514434` diff in code round 1 and reported zero gate findings. The reviewer verified screenshot integrity and omission tests, reconciled 2,881 source paths, independently reproduced the frozen replay digest and ran SQLite and archive integrity tests. PostgreSQL rehearsal and browser replay were verified separately during implementation and integration.
