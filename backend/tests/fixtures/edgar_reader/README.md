# EDGAR reader fixtures

Trimmed copies of SEC CompanyFacts records: only the tags named by the test, only `10-K` / `FY`
rows ending on the kept fiscal-year ends (quarter stubs labelled `FY` included, as the SEC serves
them). Row fields and values are unchanged.

| File | Company (CIK) | Accession numbers of the rows kept |
|---|---|---|
| `nee_anchor.json` | NextEra Energy Inc (753308) | 0000753308-11-000025, 0000753308-12-000025, 0000753308-13-000023, 0000753308-23-000019, 0000753308-24-000008, 0000753308-25-000011, 0000753308-26-000015 |
| `uri_revenues.json` | United Rentals, Inc. (1067701) | 0001067701-23-000010, 0001067701-24-000007, 0001067701-25-000008, 0001067701-26-000007 |
| `crwd_including_tax.json` | CrowdStrike Holdings, Inc. (1535527) | 0001535527-23-000008, 0001535527-24-000007, 0001535527-25-000009, 0001535527-26-000010 |
| `gs_net_of_interest.json` | The Goldman Sachs Group, Inc. (886982) | 0000886982-23-000003, 0000886982-24-000006, 0000886982-25-000005, 0000886982-26-000091 |
| `syy_goods_net.json` | Sysco Corporation (96021) | 0000096021-14-000040, 0000096021-15-000057, 0000096021-16-000275, 0000096021-17-000120, 0000096021-18-000126 |
| `zts_cost_of_sales.json` | Zoetis Inc. (1555280) | 0001555280-24-000143, 0001555280-25-000102, 0001555280-26-000011 |
| `bmy_costs_and_expenses.json` | Bristol-Myers Squibb Company (14272) | 0000014272-24-000044, 0000014272-25-000039, 0000014272-26-000004 |
| `cat_nci_equity.json` | Caterpillar Inc. (18230) | 0000018230-24-000009, 0000018230-25-000008, 0000018230-26-000008 |
| `jpm_bank.json` | JPMorgan Chase & Co. (19617) | 0000019617-24-000225, 0000019617-25-000270, 0001628280-26-008131 |
