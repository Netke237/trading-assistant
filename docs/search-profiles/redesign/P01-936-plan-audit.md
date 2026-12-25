# #875 · #936 integration planning decision

**New plan stage passed in round 2.** [Reviewed plan](P01-936-integration-plan.md) · [Scope approval](https://github.com/Netke237/trading-assistant/issues/936#issuecomment-7854769947) · [Integration baseline](https://github.com/Netke237/trading-assistant/commit/2c683445eb6e27c0bb6c6c5b89fd18311772f540)

The original P01 plan reached its cap with six findings. The new stage specifies checks for each. Product behavior and real recovery still require verification. The isolated validator merged in #992. Four of 37 child tickets are closed. #936 remains open and blocks #937.

| Independent review | Target | Gate findings |
|---|---|---|
| Round 1 · p01plan | Whole new plan against the integration baseline | 2 |
| Round 2 · p01recheck | Section 4 amendments and interactions | 0 |

1. Both desktop TradeCard detail fields format strikes to two decimals. A local JavaScript check reproduced 110.125 displaying as 110.13. The revised plan requires exact display and comparison against the fake quote and submission payload.
2. The phone label and OCC conversion lose the century. Calling the existing Python converter locally produced UPS270618C00110000 for both the 2027 and 2127 June 18 UPS 110 calls. The revision requires four-digit display and refusal of ambiguous conversions before external effects. Destination mappings must be verified.

The fresh reviewer checked both fixes, year pivots, boundary dates, pre-encoded symbols, unsupported symbols and alternate legs. No code audit or live tests were performed in this stage. No production path is approved by this result.

## Next decision

Authorize a separate implementation stage only after the approved encrypted restore has been demonstrated and the affected paths confirmed. Keep the existing restrictions on real orders, notifications and production activation. Reconcile the missing-alternatives fix on main before implementation.

## Review fingerprints

- Round 1 plan SHA-256 `AFAF849EF89A17DBF790307A33E0FDA78F55CB3A8E04AB729763EDEFA46EC9A2`
- Round 2 plan SHA-256 `83E94B2ACC831903947CD91B1CE95E2CC6776C994C7B3666E62833A2E3E1DCFF`
