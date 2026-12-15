# Bamendjou scan review

**[Required Scan Log and Step 4 preservation audit](PRESERVATION.md)** · Implementation acceptance remains open. Missing controls in this design preview must be retained in the product.

[Interactive HTML](Bamendjou.html) · [Scan log](Scan-log.png) · [Report details](Report.png) · [Chart](Chart.png) · [Step 4](Ranking.png) · [Technical](Technical.png) · [Economics](Economics.png)

On GitHub choose **Download raw file** on the HTML page, then open the file in a browser. From a checkout open `docs/search-profiles/scan-preview/Bamendjou.html`. Add `#ranking` to its browser address to start on Step 4. Data and charts are fictional. This demo works offline.

## Step 3 · Scan log

Use **Chart** on any symbol, even BA (rejected), HD (over cap) or IBM (missing options data). Close the graph to resume the same view. Expand **Saved scan report** for sample diagnostics. The example uses a three-place PASS limit to illustrate overflow.

![All scan outcomes with chart access](Scan-log.png)

[Expand the report](Report.png) · [View the rejected stock chart example](Chart.png)

## Step 4 · Stock Ranking

Select Early Opportunities and AAPL, then switch tabs. Under No Eligible Contract, open META in Analysis to preview research on the shares.

![Overview with the selected setup and chart](Ranking.png)

![Technical Qualification for the same selection](Technical.png)

![Trade Economics for the same selection](Economics.png)

### Scope

This prototype illustrates placement and navigation. It uses one saved run, sample diagnostics, session-only watch stars and illustrative daily candles. Full production report controls, historical comparisons, chart indicators, validation, sorting, exports, persistence and trading are outside this demo. The [preservation gate](PRESERVATION.md) applies to the actual build.

## Approved design decisions

**Q35.** Keep every scanned symbol in the saved report, including exclusions, missing evidence and candidates beyond the limits. Step 4 compares shortlisted candidates from that same run. Analysis supports deeper research, including direct share purchases.

**Q36.** Compare automatically with the previous comparable scan and allow configurable history. Show changes in qualification, reversal risk and Pullback Stage. Distinguish configuration changes, missing evidence and shortlist exits from market changes. Preserve both timestamps. Historical changes do not affect scoring pending validation.

**Q37.** Keep assessments for every assessed stock permanently, including configuration, scores, evidence, decisions, rankings, selected contract details, economics and measured outcomes. Offer a searchable historical scan library and configurable retention of large raw datasets. No deletion of existing records is authorized.

[Back to the screening workflow](../screening-workflow.md)
