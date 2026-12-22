---
title: "Matt Giannino Options Selling Workflow — Systematic Specification for Bamendjou"
date: 2026-12-17
tags: [trading, options, option-selling, wheel-strategy, leaps, bamendjou]
source: "[[matt-giannino]]"
language: en
status: complete
private: false
---

# Matt Giannino Options Selling Workflow — Systematic Specification for Bamendjou

> **Purpose:** Complete, implementation-ready synthesis of every Matt Giannino ("Market Moves") source in this vault, structured as a deterministic trading workflow and mapped onto [[bamendjou]] (`Public/GitHub/Trading assistant`) for software implementation.

---

## 1. Inventory of Matt Giannino Content in ObsidianVault

All Matt Giannino material in the vault resides under `Public/` (`private: false`; zero matching files exist under `Private/`). The corpus comprises **11 unique YouTube source transcripts/web clips**, **10 wiki source-notes**, **11 wiki concept pages**, **1 entity page** (+ 1 cross-mention), **1 flow diagram + Excalidraw asset**, and **1 raw queue stub**.

### 1.1 Raw Source Transcripts & Web Clips (11 Unique Videos)

| Published | File in Vault | Video URL | Core Contribution |
|---|---|---|---|
| 2025-07-24 | [2026-06-04_3_AI-Option_Trading_Prompts_to_Beat_95%_of_Traders.md](file:///f:/Obsidian/ObsidianVault/Public/raw/web/2026-06-04_3_AI-Option_Trading_Prompts_to_Beat_95%25_of_Traders.md) | https://www.youtube.com/watch?v=ob0T8B0nLSg | 1–10 Fundamental scoring rubric (40/30/20/10%); VIX/trend/event-adaptive DTE & strike selector; 3-bucket cash allocation (`<20%` vs `40%` cash). |
| 2025-12-10 | [2025-12-10_The_5-Minute_RSI_Strategy_That_Changed_My_Trading_Forever.md](file:///f:/Obsidian/ObsidianVault/Public/raw/youtube/transcripts/2025-12-10_The_5-Minute_RSI_Strategy_That_Changed_My_Trading_Forever.md) | https://www.youtube.com/watch?v=0OeK9LUzSa8 | 5-tier RSI entry system (`70+` Wait, `60` OTM CSP, `50` ATM CSP, `40` Buy stock, `30` Buy LEAPs). |
| 2025-12-16 | [2025-12-16_The_5_Levels_of_Option_Trading..._And_Why_Most_Stay_Broke.md](file:///f:/Obsidian/ObsidianVault/Public/raw/youtube/transcripts/2025-12-16_The_5_Levels_of_Option_Trading..._And_Why_Most_Stay_Broke.md) | https://www.youtube.com/watch?v=ybJAX80uZig | 5-Level progression; beginner ETF-first mode (`QQQ`, `IWM`, `TQQQ`) before single stocks; `TNA` $50 assignment recovery via covered calls. |
| 2026-01-06 | [2026-04-09_How_to_Start_Trading_Options_on_Robinhood_(Step-by-Step).md](file:///f:/Obsidian/ObsidianVault/Public/raw/youtube/transcripts/2026-04-09_How_to_Start_Trading_Options_on_Robinhood_(Step-by-Step).md) | https://www.youtube.com/watch?v=VbS2g_jY91I | Level 2 broker approval (avoid spreads/0DTE); "Unicorn method" (`>$200B` cap + `>=50%` IV); mid-price entry; 50% GTC exit. |
| 2026-01-13 | [2026-01-13_Stop_Day_Trading,_Do_THIS_Instead_(Trading_Options_Explained).md](file:///f:/Obsidian/ObsidianVault/Public/raw/youtube/transcripts/2026-01-13_Stop_Day_Trading,_Do_THIS_Instead_(Trading_Options_Explained).md) | https://www.youtube.com/watch?v=FFhmW4pZcs0 | Casino vs gambler edge; 5-ticker core list; wait for `-5%` single-day drop; 30 DTE at `70%` PoP; 50% GTC close in 3–7 days. |
| 2026-01-27 | [2026-01-27_How_to_Trade_Options_for_Beginners_in_2026_(Complete_Guide).md](file:///f:/Obsidian/ObsidianVault/Public/raw/youtube/transcripts/2026-01-27_How_to_Trade_Options_for_Beginners_in_2026_(Complete_Guide).md) | https://www.youtube.com/watch?v=ff9x_hF1Yas | Deepest operational manual: Ripster Cloud settings (`Cloud 1 off, Cloud 4 on`, `5/12` Cloud 2, `>=2/3` green), IV `40–70%`, leveraged ETF pairs, **4 CSP trade modes**, **rolling mechanics**, **3 covered call modes**, 3–5 ticker concentration, 90-day onboarding. |
| 2026-02-04 | [2026-02-04_How_to_Sell_Cash_Secured_Put_Options_Using_This_CHEATSHEET.md](file:///f:/Obsidian/ObsidianVault/Public/raw/youtube/transcripts/2026-02-04_How_to_Sell_Cash_Secured_Put_Options_Using_This_CHEATSHEET.md) | https://www.youtube.com/watch?v=aCh4fH1WLMA | 6-step CSP formula: `>$200B`/leveraged ETF + `>50%` IV, `>=5%` return (`strike * 5`), `>=70%` PoP, `10–33%` BE buffer, Weekly+Daily Ripster clouds, `-5%` to `-10%` down-day, 30 DTE or 60–90/120 DTE, 10–30% scaling. |
| 2026-02-11 | [2026-02-11_5_levels_of_options_trading_in_24_minutes.md](file:///f:/Obsidian/ObsidianVault/Public/raw/youtube/transcripts/2026-02-11_5_levels_of_options_trading_in_24_minutes.md) | https://www.youtube.com/watch?v=sX_MrjtRK78 | Pre-market macro safety check (VIX, FOMC, CPI, Jobs, inflation); lowest-RSI tie-breaker; `30–60` RSI sweet spot; flat vs bull CC rules. |
| 2026-02-25 | [2026-02-25_How_to_Sell_Options_for_Consistent_Monthly_Income_(Guide_for_2026).md](file:///f:/Obsidian/ObsidianVault/Public/raw/youtube/transcripts/2026-02-25_How_to_Sell_Options_for_Consistent_Monthly_Income_(Guide_for_2026).md) | https://www.youtube.com/watch?v=gke2ZZRN6_s | Weekly routine (Mon–Tue exit, Thu–Fri enter); 80/20 (and 90/10) CSP/LEAP split; LEAPs on unleveraged `NVDA` (`360 DTE`, `10% OTM`); 4-phase income replacement plan. |
| 2026-03-11 | [2026-03-11_LEAPS_Options_The_Complete_System_for_Beginners.md](file:///f:/Obsidian/ObsidianVault/Public/raw/youtube/transcripts/2026-03-11_LEAPS_Options_The_Complete_System_for_Beginners.md) | https://www.youtube.com/watch?v=CsG0RfI2FKE | Full LEAP spec: `300–380+ DTE`, `10–15%` (up to `20%`) OTM, `2%` initial → `10%` max per ticker, scale out 1/3–1/2 at `+100%`, **6-month time-gated `-50%` stop review**, QQQ weekly Ripster red/green gate. |
| 2026-03-28 | [2026-03-28_Market_bottom_warning,_copy_these_3_trades.md](file:///f:/Obsidian/ObsidianVault/Public/raw/youtube/transcripts/2026-03-28_Market_bottom_warning,_copy_these_3_trades.md) | https://www.youtube.com/watch?v=Mi_4REyskG8 | Bearish downtrend mode (all clouds red + lower-low / lower-high confirmation): buy LEAP puts / 200-DTE puts or bear call spreads; macro liquidity triggers; index bottom detection (`RSI <= 30–37`, `10–20%` drop). |

### 1.2 Wiki Pages, Concepts, Diagrams & Mentions

- **Entity Hub:** [matt-giannino.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/entities/matt-giannino.md) (plus mention in [nate-herk.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/entities/nate-herk.md))
- **Source-Notes (10):**
  - [09-04-26-options-5-levels-buyer-to-seller-wiki.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/source-notes/09-04-26-options-5-levels-buyer-to-seller-wiki.md)
  - [2026-04-15-rsi-tier-system-discount-in-trend-entry-wiki.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/source-notes/2026-04-15-rsi-tier-system-discount-in-trend-entry-wiki.md)
  - [2026-04-15-csp-six-step-formula-enter-on-down-day-wiki.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/source-notes/2026-04-15-csp-six-step-formula-enter-on-down-day-wiki.md)
  - [2026-04-15-capital-flywheel-leveraged-etfs-premium-income-wiki.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/source-notes/2026-04-15-capital-flywheel-leveraged-etfs-premium-income-wiki.md)
  - [2026-04-15-leaps-300-day-leverage-profit-recycling-wiki.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/source-notes/2026-04-15-leaps-300-day-leverage-profit-recycling-wiki.md)
  - [2026-04-15-four-phase-income-replacement-options-wiki.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/source-notes/2026-04-15-four-phase-income-replacement-options-wiki.md)
  - [2026-04-15-day-trading-fails-options-selling-casino-analogy-wiki.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/source-notes/2026-04-15-day-trading-fails-options-selling-casino-analogy-wiki.md)
  - [2026-04-15-market-bottom-rsi-covid-lows-three-short-trades-wiki.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/source-notes/2026-04-15-market-bottom-rsi-covid-lows-three-short-trades-wiki.md)
  - [2026-04-15-robinhood-level-2-options-90-day-game-plan-wiki.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/source-notes/2026-04-15-robinhood-level-2-options-90-day-game-plan-wiki.md)
  - [2026-11-30-ai-prompts-cash-secured-put-selling-wiki.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/source-notes/2026-11-30-ai-prompts-cash-secured-put-selling-wiki.md)
- **Concepts (11):** [options-wheel-strategy.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/concepts/options-wheel-strategy.md), [cash-secured-puts.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/concepts/cash-secured-puts.md), [rsi-based-position-sizing.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/concepts/rsi-based-position-sizing.md), [ripster-clouds.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/concepts/ripster-clouds.md), [capital-flywheel-options.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/concepts/capital-flywheel-options.md), [leveraged-etfs-options-selling.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/concepts/leveraged-etfs-options-selling.md), [leap-options.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/concepts/leap-options.md), [theta-decay.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/concepts/theta-decay.md), [fundamental-stock-scoring.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/concepts/fundamental-stock-scoring.md), [volatility-regime-option-selection.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/concepts/volatility-regime-option-selection.md), [tiered-portfolio-cash-allocation.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/concepts/tiered-portfolio-cash-allocation.md)
- **Diagrams & Topic Hubs:** [09-04-26-options-5-levels-flow-diagram-wiki.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/analyses/09-04-26-options-5-levels-flow-diagram-wiki.md), [09-04-26-options-5-levels-flow-diagram.excalidraw](file:///f:/Obsidian/ObsidianVault/Public/wiki/analyses/09-04-26-options-5-levels-flow-diagram.excalidraw), [09-04-26-options-5-levels-flow-diagram.png](file:///f:/Obsidian/ObsidianVault/Public/raw/assets/09-04-26-options-5-levels-flow-diagram.png), [trading.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/topics/trading.md), [ai-trading.md](file:///f:/Obsidian/ObsidianVault/Public/wiki/topics/ai-trading.md), [Project wiki.md](file:///f:/Obsidian/ObsidianVault/Public/raw/docs/Project%20wiki.md)

> [!NOTE] Vault Metadata Hygiene Finding
> Eight source-notes ingested on `2026-04-15` (`2026-04-15-rsi-tier-*` through `2026-04-15-robinhood-*`) share a duplicated `source: https://www.youtube.com/watch?v=F2OpUJsf68g` YAML field and condense away critical numerical rules (e.g., exact Ripster cloud settings, rolling thresholds, covered call DTE, and 4 CSP modes). This specification restores all exact rules directly from the 11 raw transcripts.

---

## 2. Strategic Architecture & Edge Model

Matt Giannino's methodology ("The Capital Flywheel") replaces directional short-term option buying ("gambling") with systematic **theta harvesting**, **assignment-tolerant wheel income**, and **profit-funded long-dated convex upside**.

| Level | Strategy | Structural Edge | Expected Win Rate | Role in System |
|---|---|---|---|---|
| **Level 1** | Buy 0DTE / Weekly Options | Negative theta; requires near-perfect timing | ~10–30% | **Prohibited** |
| **Level 2** | Buy 14–60 DTE Swing Options | Negative theta; overnight/macro gap risk | ~30% | **Prohibited** |
| **Level 3** | **Sell Cash-Secured Puts (CSP)** | Positive theta; profits if stock rises, stays flat, or drops modestly above breakeven | **70–80%** baseline (**95–98%** with system filters) | **Core Income Engine** |
| **Level 4** | **Full Wheel (CSP + Assignment + Covered Calls)** | Lowers cost basis (`strike - put_credit - call_credit`); harvests equity upside + call premium | **~90%** cycle win rate | **Income + Equity Compounder** |
| **Level 5** | **Capital Flywheel (Wheel Income → LEAPs)** | CSP cash flow funds `300–380+ DTE` LEAPs (`80/20` or `90/10` split); profits recycle both ways | **60–70%** on LEAPs, **2–5x** payoff | **Asymmetric Growth Accelerator** |

### Core Non-Negotiable Invariants
1. **100% Cash-Secured (Zero Naked Margin):** Cash collateral reserved for every short put must equal `strike * 100 * contracts`. Never sell on margin.
2. **Never Chase High-IV Trash ("Premium Traps"):** High IV on weak/unprofitable small caps (e.g., Lucid) leads to permanent capital impairment. High IV must come from **mega-cap leaders (`>=$200B`)** or **leveraged ETFs tracking those leaders / broad indexes**.
3. **Only Sell Puts in Confirmed Bull Trends:** Trend (`Ripster EMA Clouds`) overrides both fundamentals and IV. Even quality profitable stocks (e.g., `ADBE` 2024–2025) bleed continuously below bearish clouds.
4. **No Short-Term Panic Stop-Losses on Qualified Underlyings:** On qualified mega-caps / index ETFs held inside the wheel, assignment is treated as acquiring a quality asset at a discount rather than realizing a permanent stop-loss. *(Exception: low-fundamental-score "Trades" require stop-losses; LEAPs undergo a 6-month `-50%` review.)*

---

## 3. Master End-to-End Decision Workflow

```mermaid
flowchart TD
    START([Scan Cycle Start]) --> G0

    subgraph G0["Stage 0: Macro & Volatility Safety Gate"]
        M1["Check VIX level & direction\nCheck FOMC · CPI · Jobs · Oil · 10Y\nCheck QQQ Weekly Ripster Clouds"]
        M1 --> M2{Macro & QQQ\nClouds Safe?}
    end

    M2 -- "Bearish / High Stress\n(All QQQ clouds red or major event)" --> BEAR["Bearish Mode OR Risk-Down:\n• Cash target → 40%\n• Pause LEAPs & aggressive CSPs\n• Optional: Far-OTM 7–10 DTE CSPs\n  or Bearish LEAP Puts / Call Spreads"]
    M2 -- "Healthy / Constructive" --> G1

    subgraph G1["Stage 1: Universe & Underlying Qualification"]
        U1{"Ticker Type?"}
        U1 -- "Equity" --> U2["Market Cap >= $200B?\nFundamental Score 1–10\n(40% Rev · 30% Margin · 20% TAM/Moat · 10% P/E)"]
        U1 -- "Leveraged ETF\n(NVDL · TSLL · SOXL · TQQQ · TNA)" --> U3["Tracks >= $200B Leader or Index?\nBeginner Mode: ETFs only"]
        U2 --> U4{"IV >= 50%?\n(Sweet spot 40–70%)\nChain Liquid?"}
        U3 --> U4
        U4 -- "Equity IV < 50%\n(e.g. NVDA 34%, AAPL 25%)" --> U5["Map to 2x/3x Paired ETF\n(e.g. NVDL, AAPU, TQQQ)\nor Reject"]
        U5 --> U4
        U4 -- "No Liquid Pair / Low IV" --> DROP1([Drop / Watchlist Exclusion])
        U4 -- "Pass" --> G2
    end

    subgraph G2["Stage 2: Multi-Timeframe Trend Gate (Ripster EMA Clouds)"]
        T1["Compute Ripster Clouds 2, 3, 4\n(Cloud 1 OFF · Cloud 4 ON · Cloud 2 = 5/12 EMA)"]
        T1 --> T2{"Weekly >= 2/3\nClouds Green?"}
        T2 -- No --> PAUSE([Move to Pause List\nWait for Weekly Flip])
        T2 -- Yes --> T3{"Daily >= 2/3\nClouds Green?"}
        T3 -- No --> CAUTION_OFF([Early Circuit Breaker:\nHold off new CSPs today])
        T3 -- Yes --> G3
    end

    subgraph G3["Stage 3: Down-Day Entry & 5-Tier RSI Router"]
        E1{"Down-Day Trigger?\nDay change <= -5% (or -5% to -10%)\nOR Pullback -10% to -20% from high"}
        E1 -- No --> WAIT([Wait for Red Day\nScan Thu–Fri / Intraday Dip])
        E1 -- Yes --> E2{"Weekly / Daily RSI\nDiscount Tier?"}
        E2 -- "RSI >= 70" --> WAIT
        E2 -- "RSI ~ 60 (30–60 sweet spot)" --> M_OTM["CSP Mode: OTM Put\n(30 DTE · >=5% yield · >=70–80% PoP)"]
        E2 -- "RSI ~ 50" --> M_ATM["CSP Mode: ATM Put\n(30 DTE · ~10% yield · ~66% PoP)\nor Set-and-Forget 60–90 DTE if -20% off high"]
        E2 -- "RSI ~ 40" --> M_STK["Buy Shares Directly\n(Deep discount in confirmed uptrend)"]
        E2 -- "RSI ~ 30" --> M_LEAP["Buy Long Call LEAP\n(300–380+ DTE · 10–15% OTM · 2% initial)\nUse UNLEVERAGED ticker (NVDA, not NVDL)"]
    end

    M_OTM --> G4
    M_ATM --> G4

    subgraph G4["Stage 4–5: Contract Filter, Sizing & Execution"]
        C1["Hard Checks:\n• Collateral <= 10–30% portfolio (start 15–20%)\n• Max 3–5 concurrent positions\n• Cash reserve >= 20% (healthy) / 40% (risky)\n• Limit Order at Mid-Price"]
        C1 --> C2["Submit SELL_TO_OPEN Put\nImmediately submit GTC BUY_TO_CLOSE @ 50% credit"]
    end

    C2 --> G6

    subgraph G6["Stage 6: Lifecycle Management & The Wheel"]
        L1{"50% GTC Filled?\n(Typically 1–7 days)"}
        L1 -- Yes --> CASH([Return to Cash · Log Metrics · Recycle Capital])
        L1 -- "No, near expiry (~3 DTE) & ITM" --> L2{"Want to own\n& Weekly Clouds Green\n& Pos < 30%?"}
        L2 -- "No (nervous / trend broken / capped)" --> ROLL["Roll Out (+30 DTE same strike)\nor Roll Down & Out (30–90 DTE)\nor Close Trade"]
        L2 -- Yes --> ASSIGN["Take Assignment:\nBasis = Strike - Sum(Put Credits)"]
        ASSIGN --> CC["Covered Call Mode (7–15 DTE, Green Days):\n• Beginner: Immediate CC at/above basis\n• Medium: Wait +10% bounce, sell CC\n• Aggressive: Hold +20–30%, sell CC\n• Flat/Down: Sell CC weekly ~5% to cut basis"]
        CC --> CALLED{"Called Away?"}
        CALLED -- No --> CC
        CALLED -- Yes --> CASH
    end
```

---

## 4. Stage-by-Stage Specification & Parameter Tables

### Stage 0 — Macro, Volatility & Event Safety Gate

Executed before deploying new capital each week (and daily before intraday/down-day entries).

| Input Signal | Healthy / Aggressive Regime | Sideways / Caution Regime | Risky / Risk-Off Regime | Source Basis |
|---|---|---|---|---|
| **VIX Direction & Level** | VIX falling or contained | VIX flat / rangebound | VIX spiking / rising sharply | `2025-07-24`, `2026-02-11` |
| **Broad Trend (`QQQ` / `SPY`)** | `QQQ` Weekly `>= 2/3` Ripster clouds green | Mixed daily clouds; weekly green | `QQQ` Weekly `>= 2/3` Ripster clouds red (recession/correction) | `2026-03-11`, `2026-02-04` |
| **Macro Calendar** | No imminent high-impact binary release | Upcoming non-core data | Imminent **FOMC, CPI, Jobs/Unemployment, Oil/Geopolitical shock, or 10Y yield spike** | `2026-02-11`, `2026-03-28` |
| **Ticker Earnings** | Outside earnings window (avoid unhedged event gamble) | — | Earnings imminent (`<= 7d` or binary risk) → risk down / skip | `2026-01-27`, `2026-01-13` |
| **Target Portfolio Cash Reserve** | **`< 20%` cash** (deploy heavily into CSPs/LEAPs) | `20–30%` cash | **`~40%` cash** (wait for dip / bottom confirmation) | `2025-07-24` |

**Macro Override Rule:**
- When `QQQ` Weekly has `>= 2/3` bearish clouds → **Pause all new LEAP call entries** and suspend standard aggressive put selling.
- When broad indices drop `10–20%` AND `SPY`/`QQQ` daily/weekly **RSI drops to `<= 30–37`** (COVID / April-crash extremes) → flag **Probable Market Bottom Zone**: exit short hedges and prepare staged LEAP/stock deployment once Ripster clouds confirm upside flip.

---

### Stage 1 — Stock & Underlying Universe Selection

Matt Giannino applies a dual-path qualification system combining **Structural Safety** (mega-cap dominance or diversified index ETFs) with **Elevated Implied Volatility (`>= 50%`)**.

#### 1.1 Hard Universe Filters & Leveraged ETF Pairing

| Attribute | Single Equity Rule | Leveraged ETF / Index Rule | Rationale |
|---|---|---|---|
| **Market Cap** | **`>= $200B`** (mega-cap industry leaders) | Underlying stock `>= $200B` OR broad/sector index (`QQQ`, `IWM`, `SMH`) | Eliminates bankruptcy/reverse-split risk ("falling knives") |
| **Implied Volatility (IV)** | **`>= 50%`** (`40–70%` safe sweet spot; `> 70%` requires quality audit) | **`>= 50%`** (2x/3x leverage multiplies low underlying IV by ~2–3x) | Below `50%` IV yields only `1–3%/mo`, failing the `5%/mo` hurdle |
| **Liquidity** | Sufficient option volume & tight bid/ask to fill at/near mid | Sufficient option volume & open interest (explicitly warned against illiquid new 2x ETFs) | Ensures entry fills and rapid `50% GTC` exits |
| **Experience Tier** | Expert mode (after mastering ETF wheel) | **Beginner mode: ETFs only** (basket diversification) | Single stocks carry idiosyncratic earnings/gap risk |

**Documented Leveraged ETF Pairing Table (from Transcripts):**

| Core Underlying (Low IV) | Paired Leveraged ETF (High IV) | Leverage | Use in Giannino System |
|---|---|---|---|
| `NVDA` (~34% IV) | **`NVDL`** (~60% IV) | 2x | Sell CSPs on `NVDL`; **buy LEAPs on unleveraged `NVDA`** |
| `TSLA` | **`TSLL`** (and direct `TSLA` when IV ~50%+) | 2x | Sell CSPs on `TSLL` or `TSLA`; LEAPs on `TSLA` |
| `SMH` (Semis) | **`SOXL`** | 3x | Core "bread-and-butter" wheel ETF; ~25% BE distance at 5% yield |
| `QQQ` (~19% IV) | **`TQQQ`** (~50%+ IV) | 3x | Beginner ETF wheel + macro-trend barometer |
| `IWM` (Russell 2000) | **`TNA`** | 3x | Core watchlist ETF (100+ stock basket) |
| `AAPL` (~25% IV) | **`AAPU`** (~50% IV) | 2x | Unlocks Apple for `>=5%` monthly CSP target |
| `AMZN` | **`AMZU`** | 2x | Mega-cap leveraged put selling |
| `META` | **`METU`** | 2x | Mega-cap leveraged put selling |
| `LLY` (~35% IV) | **`LLYX`** / **`ELIL`** | 2x | Healthcare leader (subject to option-chain liquidity check) |
| `ABNB` | **`ABNG`** | 2x | Watchlist candidate pending option-chain liquidity |
| Bitcoin | **`BITX`** | 2x | High-beta cycle accumulation & wheel (`2024` case study) |

> [!WARNING] Leveraged ETF Daily Rebalancing Decay
> Leveraged ETFs suffer volatility drag in choppy/sideways or falling markets. Matt explicitly restricts them to confirmed bullish Ripster trends and recommends buying LEAPs strictly on the **unleveraged** underlying (`NVDA`, `TSLA`, `QQQ`) rather than the 2x/3x ETF.

#### 1.2 Fundamental Quality Rubric (1–10 Weighted Score)

Used to separate **long-term wheelable Investments** from **short-term Trades** (prevents "premium traps"):

| Factor | Weight | Scoring Criteria |
|---|---|---|
| **Revenue Consistency & Growth** | **40%** | Multi-year top-line expansion; flat/declining revenue heavily penalized |
| **Profit Margin Strength & Sustainability** | **30%** | Positive net/gross margins (`>= 20%` gross margin target); sustainable competitive pricing power |
| **TAM & Market-Leader Moat** | **20%** | Must be #1 or #2 sector leader attacking a large Total Addressable Market (not 3rd/4th/5th-place laggards) |
| **Valuation (P/E Ratio)** | **10%** | Lowest weight; high P/E alone does not disqualify high-growth leaders (e.g., `TSLA` scored `6.8/10` despite `2/10` on P/E) |

**Classification Output:**
- **Score `>= 7–8/10` (or strong Investment profile `>= 6.5`):** Classified as **Investment** → Safe for long-term CSPs, assignment, DCA on deeper dips, and covered-call wheeling without panic stops.
- **Score `< 6/10` or Unprofitable / Negative Cash-Flow:** Classified as **Trade (or Reject)** → Never wheel/bag-hold; if traded at all, enforce a hard stop-loss (`Lucid` anti-pattern).

---

### Stage 2 — Multi-Timeframe Trend Gate (Ripster EMA Clouds)

**Non-Negotiable Rule:** Trend confirmation precedes all RSI and option-chain checks.

#### Indicator Specification (`Ripster EMA Clouds` / `Ripster47`)
- **Configuration (`2026-01-27`, `2026-02-04`, `2026-03-11`):**
  - Turn **OFF Cloud 1**
  - Turn **ON Cloud 4**
  - Active set = **3 Clouds (`Cloud 2`, `Cloud 3`, `Cloud 4`)**, each formed by a `(fast EMA, slow EMA)` pair.
  - **Cloud 2 (Fastest):** Explicitly specified as **`5 EMA` / `12 EMA`**. *(Implementation Note: Cloud 3 and Cloud 4 EMA periods are not spoken aloud in the transcripts; verify exact `Ripster47` Pine Script defaults — commonly `34/50` and `72/89` — before coding into Bamendjou.)*
- **Cloud Polarity:**
  - **Bullish (Green):** `fast_ema > slow_ema`
  - **Bearish (Red):** `fast_ema < slow_ema`

#### Multi-Timeframe Gate Rules

| Timeframe | Pass Condition | Fail Action |
|---|---|---|
| **Weekly Chart** (Primary Gate) | **`>= 2 of 3` clouds green** (prefer all 3 green) | Move ticker to **Pause / Bench List**. Zero puts, zero shares, zero LEAP calls. |
| **Daily Chart** (Early Circuit Breaker) | **`>= 2 of 3` clouds green** (1 red fast cloud tolerated if medium & slow remain green) | **Turn off new CSP entries early** (prevents selling into early crash onset before weekly clouds flip). |
| **Bearish Confirmation** (Short Mode) | **All 3 clouds red** + **2-point structural reversal** (break below prior swing low + rejection at lower high) | Eligible for Bearish LEAP Puts / Bear Call Spreads (never CSPs). |

---

### Stage 3 — Entry Timing & 5-Tier RSI Position Router

#### 3.1 Weekly Cadence & Down-Day Entry Trigger
- **Weekly Operational Cadence (`2026-02-25`):**
  - **Monday–Tuesday:** Monitor/collect early `50% GTC` winners and rotate back to cash.
  - **Thursday–Friday (or intraday dips):** Scan core 5-ticker watchlist for down-day triggers and open new CSPs.
  - Total active time budget: **~5 min/day** or **30 min – 2 hours/week**.
- **Down-Day Entry Filter:**
  - **Primary trigger:** Single-day drop (or intraday sell-off) of **`-5%` to `-10%`** (core rule across `2026-01-13`, `2026-01-27`, `2026-02-04`).
  - **Secondary trigger:** Meaningful pullback (`-10%` to `-20%`) off recent swing highs inside an intact weekly bull trend.
  - **Why:** Entering on red days enables **same-strike higher credit** OR **lower strike / wider breakeven safety** for the same `5%` yield, and drives **1–7 day mean-reversion exits**.
- **Tie-Breaker Rule:** If multiple qualified watchlist stocks are down `>= 5%` on the same day, rank by **lowest RSI first** (more bounce room = higher safety margin).

#### 3.2 The 5-Tier RSI Position Sizing & Instrument Matrix

Applies **only after** Stage 2 (`>= 2/3` Ripster clouds green) passes. RSI measures **discount inside an existing uptrend**, primarily checked on the **Weekly chart** (with Daily RSI for intraday/swing timing).

| RSI Tier | Market State | Action / Instrument | Target Return / Leverage | Rationale |
|---|---|---|---|---|
| **`>= 70`** | Overbought | **WAIT / DO NOTHING** | `0%` | High pullback risk; scan other watchlist tickers instead |
| **`~60`** (`30–60` sweet spot; `60–70` acceptable) | Slight pullback | **Sell OTM Cash-Secured Put** | `~5%` / 30 DTE (`~80%` PoP) | Best risk-adjusted recurring churn; wide downside buffer |
| **`~50`** | Mid pullback (neutral) | **Sell ATM Cash-Secured Put** *(or 60–90 DTE Set-and-Forget if `-20%` off high)* | `~10%` / 30 DTE (`~66%` PoP) | Better discount justifies higher aggression & premium |
| **`~40`** | Deep pullback | **Buy Stock Shares Directly** | Spot equity (`100%+` cycle potential) | Stop capping upside with short puts; accumulate discounted leader |
| **`~30`** | Extreme oversold (rare: ~3x per decade on broad market) | **Buy Long Call LEAPs** | `~5x` leverage (`100–500%+` potential) | Maximum discount inside intact secular uptrend |

---

### Stage 4 — Contract Selection by Trade Mode & Option Type

#### 4.1 Cash-Secured Put (CSP) Modes — Static Formulas vs. Regime-Adaptive AI Rules

Matt Giannino documents **four explicit CSP execution modes** in his Core Guide (`2026-01-27`, `2026-02-04`) plus a **Regime-Adaptive Selector** from his AI Prompts workflow (`2025-07-24`). Bamendjou should expose these as selectable **CSP Sub-Profiles**:

| CSP Mode | DTE Range | Moneyness / Strike Rule | Min Yield on Collateral | Min PoP | Breakeven Buffer | IV Range | Use Case |
|---|---|---|---|---|---|---|---|
| **1. Monthly Churn (Default)** | **`25–35 DTE`** (30 DTE) | OTM (`strike * 5` ≈ credit quick check) | **`>= 5.0%`** (`5–7%` target) | **`>= 70%`** (pref `75–80%`) | **`10–15%+`** (up to `25%`) | **`>= 50%`** (`40–70%`) | Core monthly flywheel engine; exit at 50% in 1–7d |
| **2. Low-Risk Weekly** | **`7–15 DTE`** (10 DTE; `< 25`) | Far OTM | **`>= 1.0%/wk`** | **`>= 85%`** | Wide (`~15%+`) | `>= 50%` | Nervous beginners / rapid theta decay |
| **3. Set-and-Forget** | **`60–90 DTE`** (max `120 DTE`) | ATM (entered at `-20%` off highs) | **`10–30%`** (`15–20%` typical) | Lower (`~50–65%`) | **`24–33%`** (due to large credit) | `>= 50%` | Low-touch passive banking; hold 2–4 weeks for partial close |
| **4. Aggressive Assignment** | **`7–14 DTE`** | ATM or `0–2` strikes below/at spot | **`~8%` in 2 weeks** | `~50–60%` | Narrow | `>= 50%` | Intentional share accumulation for wheeling |
| **5A. AI Regime: Healthy** | **`30–60 DTE`** | **ATM** | Maximize (`~15–20%`) | `~50–60%` | Medium–Large | `>= 50%` (VIX falling) | Bullish trend + falling VIX + no events |
| **5B. AI Regime: Risky** | **`7–10 DTE`** | **OTM / Far OTM** | `~2%` | High (`>= 80%`) | Wide | Elevated/Rising VIX | Rising VIX, bearish pressure, or macro event |
| **5C. AI Regime: Sideways** | **`15–45 DTE` blend** | Mid-range strike blend | `3–7%` | `~70–75%` | Moderate | Moderate | Rangebound market |

**Exact Contract Formulas:**
- `Collateral Required = Strike * 100 * Contracts`
- `Return on Collateral (RoC %) = (Entry Credit / Strike) * 100` *(Quick mental rule: `Strike * 5` = target dollar credit per contract for 5% return, e.g. `$48` strike × `5` = `$240` credit).*
- `Effective Assignment Basis = Strike - Entry Credit`
- `Breakeven Distance % = ((Spot_Price - Effective_Assignment_Basis) / Spot_Price) * 100`
- **Fill Execution:** Place **Limit Order (`SELL_TO_OPEN`)** at or slightly above **mid-price** (`(bid + ask) / 2`), stepping down toward mid only if unfilled. Never use market orders on options.

#### 4.2 Covered Call (CC) Specifications (Post-Assignment Leg)

Only active on held 100-share lots (`Contracts = floor(Shares / 100)`), entered on **green / up days**:
- **DTE:** **`7–15 DTE`** (short-dated for rapid income capture and maneuverability)
- **Target Premium:** **`~3–5%` per cycle** on position value
- **Strike Selection by Sub-Mode:**
  1. **Beginner / Break-Even Exit:** Sell `7–15 DTE` CC immediately at/near **cost basis** (`strike >= basis`) to exit cleanly + collect premium.
  2. **Medium Growth (+10% Hold):** Hold assigned shares until **`+10%` appreciation**, then sell `7–15 DTE` OTM CC above spot to capture both stock gain and call premium (`~3–5%`).
  3. **Aggressive Bull Hold (+20–30%):** In strong bull trends (`>= 2/3` Ripster clouds green), hold shares unencumbered for **`+20–30%`** appreciation, then sell CCs on green spikes.
  4. **Sideways / Underwater Grind:** If underlying stays flat or below basis (while weekly trend remains intact or recovering), sell weekly/biweekly `7–15 DTE` CCs **at, above, or carefully near current price** to generate `~5%/month` income and continuously reduce cost basis (`basis -= call_credit`).

#### 4.3 Long Call LEAPs Specifications (Level 5 Flywheel Leg)
- **Underlying Rule:** Use **unleveraged** core stocks/ETFs (`NVDA`, `TSLA`, `QQQ`, `BABA`) — **not** 2x/3x leveraged ETFs (`NVDL`, `TSLL`).
- **DTE:** **`300–380+ DTE`** (minimum `~300`, preferred `360–380 DTE` ≈ 12+ months to minimize daily theta bleed and survive drawdowns).
- **Moneyness:** **`10–15%` OTM** (up to **`20%` OTM**; e.g., spot `$180` → `$210` strike) for ~5x stock-move leverage.
- **Entry Gate:** `QQQ` Weekly `>= 2/3` Ripster clouds green + target stock Weekly `>= 2/3` Ripster clouds green + Weekly **RSI `~30–40`** / **`>= 10%` pullback** on a down day.

#### 4.4 Bearish Trend Mode Specifications (`2026-03-28`)
- **Activation Gate:** All 3 Ripster clouds bearish + 2-point breakdown confirmed (new swing low + failed lower-high retest), typically in macro-vulnerable sectors (e.g., consumer discretionary under inflation/rate stress).
- **Instruments:** **Long LEAP Puts (`300+ DTE`) or `200-DTE` Puts** slightly OTM targeting prior multi-month structural lows (or **Bear Call Spreads**).
- **De-risk Trigger:** Scale out when broad market (`SPY`/`QQQ`) hits Weekly/Daily **`RSI <= 30–37`** or **`10–20%` correction**.

---

### Stage 5 — Portfolio Allocation, Concentration & Position Sizing

| Rule | Parameter | Notes / Scaling Logic |
|---|---|---|
| **Strategy Split (Flywheel)** | **`80%` CSP/Wheel / `20%` LEAPs** (conservative variant: `90% / 10%`) | Beginners in Year 1–2 run **100% CSP/Wheel** (`0%` LEAPs) until 10+ consecutive wins & 12 months consistency |
| **Cash Buffer** | **`< 20%` cash** (healthy bull) → **`~40%` cash** (uncertain/risky) | Keeps dry powder for `-5%` to `-20%` dip scaling |
| **Watchlist Concentration** | **`3–5` core tickers max** (never 40 small positions) | Concentrates focus on A+ setups and avoids B/C dilution |
| **Single-Ticker CSP Collateral Cap** | **`10–30%`** of portfolio (`15–20%` initial entry, `+10%` add on deeper dip) | Hard cap `30%` per ticker; paper/month-1 beginners start at **`5–10%`** |
| **Single-Ticker LEAP Cap** | **`2%` initial tranche → `10%` hard max** per ticker | Split across 2–3 entries on successive `RSI 30–40` pullbacks |
| **Account Drawdown Tolerance** | **`10–20%`** expected worst-case unrealized swing | Never trade rent/living capital |
| **Beginner 90-Day Ramp** | Month 1: paper or 5% micro-size · Month 2: `$500–$1k` real (1–2 trades) · Month 3: add trade modes | Target **10 consecutive winning CSPs** before intentional assignment |
| **4-Year Graduation Gate** | Quit job only when bad month (`2–3%`) covers bills + 12mo cash buffer + survived downturn + real estate/dividend diversification | Multi-year compounding target (`Year 1` consistency → `Year 2` scale → `Year 3` LEAPs → `Year 4` replace income) |

---

### Stage 6 — Lifecycle Management, Exits, Rolling & Recovery

#### 6.1 CSP Exit & Rolling Decision Matrix

| Condition | Action | Exact Rule / Math |
|---|---|---|
| **Immediately after CSP fill** | Place **GTC `BUY_TO_CLOSE` Limit Order** | `limit_price = round(0.50 * entry_credit, 2)` (50% max profit capture; typically fills in **1–7 days** for `2–3%` realized return, freeing cash immediately) |
| **Near expiry (`~3 DTE`), OTM** | Let expire or close cheap | Wake up in cash Monday; redeploy on next down day |
| **Near expiry (`~3 DTE`), ITM — High-quality / Weekly Ripster Green / `<30%` size** | **Accept Assignment** (Preferred) | Shares booked at `basis = strike - entry_credit`. If still `<30%` cap and stock dips more, sell an additional CSP on a down day to average down basis. Transition to **Covered Calls**. |
| **Near expiry (`~3 DTE`), ITM — Nervous / Over-allocated / Weekly Ripster Red / Low-Score "Trade"** | **Roll Out or Roll Down-and-Out** | • **Same-Strike Roll (`+30 DTE`):** Buy back current put and sell `+30 DTE` same strike for net credit (lowers assignment basis further).<br>• **Down-and-Out Roll (`+30 to +90 DTE`):** Match buy-back cost (`current_mark`) to a lower strike `30–90 DTE` out to stay OTM and collect equal/extra credit.<br>• **Hard Exit:** Close for loss if classified as a low-fundamental "Trade" (`<6/10`) or trend invalidated. |

#### 6.2 LEAP Management & Profit Recycling
- **Profit-Taking Ladder:** At **`+100%` gain**, sell **`1/3` to `1/2`** of contracts; let remaining contracts ride (`+200–500%+`) while Ripster weekly clouds remain green.
- **Time-Gated Stop-Loss:** **Do NOT stop out in months 1–5** solely on paper drawdown if the quality thesis and Ripster clouds remain valid (use remaining `2%` tranches up to `10%` cap on deeper `RSI 30–40` dips). **At `>= 6 months` elapsed**, evaluate stop-loss: close if down **`>= 50%`** with insufficient time/trend recovery.
- **Two-Way Profit Recycling:** Monthly CSP premiums fund `2%` LEAP entries; realized `+100%+` LEAP profits rotate back into CSP collateral (and hard assets/dividends).

#### 6.3 Required Trade Journal Fields
Matt explicitly notes broker exports lack technical entry context; Bamendjou must persist at entry/exit:
`symbol`, `strategy_mode` (`CSP_CHURN` | `CSP_WEEKLY` | `CSP_SET_FORGET` | `CSP_AGGR` | `COVERED_CALL` | `LEAP_CALL` | `BEAR_PUT`), `weekly_ripster_green_count` (`0–3`), `daily_ripster_green_count` (`0–3`), `weekly_rsi`, `daily_rsi`, `day_drop_pct`, `iv_at_entry`, `fundamental_score`, `entry_date`, `expiry`, `strike`, `entry_credit_or_debit`, `collateral_locked`, `exit_date`, `exit_price`, `days_held`, `realized_pnl_pct`, `outcome` (`GTC_50` | `EXPIRED` | `ROLLED` | `ASSIGNED` | `CALLED_AWAY` | `STOPPED`).

---

## 7. Implementation Mapping & Gap Analysis for Bamendjou

Inspection of `Public/GitHub/Trading assistant` (`backend/config/*.yaml`, `backend/app/scoring/*.py`, `backend/app/routers/broker.py`, `backend/app/data/tastytrade_paper.py`, `backend/app/data/tradier_paper.py`, `CLAUDE.md`) shows Bamendjou already has a 7-gate FastAPI + Next.js 15 architecture and four paper broker adapters, **but is currently built exclusively for long-premium options and equity swings**.

### 7.1 Architectural Mapping (Bamendjou 7-Gate Pipeline → Giannino Income Mode)

| Bamendjou Step | Current Behaviour (Long-Premium / Stocks) | Required Extension for Giannino Option-Selling Mode |
|---|---|---|
| **Step 1: `step-1-regime`** | HMM 5-state + SPX/NDX 200 EMA + VIX + breadth + credit spreads | Add **QQQ Weekly Ripster Cloud red/green gate**, **VIX direction** (`rising` vs `falling`), **Macro Calendar blackout flags** (FOMC/CPI/Jobs), and **Regime Cash Reserve recommendation** (`<20%` healthy vs `40%` risky). |
| **Step 2: `step-2-universe`** | `SP500` / `NDX100` / `DOW30` / Watchlist + price/cap filter | Add **"Giannino Core / Leveraged Pair" preset** (`TQQQ`, `SOXL`, `TNA`, `NVDL`, `TSLL`, `AAPU`, `AMZU`, `METU`, `BITX`, etc.), enforce `market_cap >= $200B` on equities, and auto-suggest **2x/3x ETF proxy** when a qualifying mega-cap has `IV < 50%`. |
| **Step 3: `step-3-direction`** | Direction (`Bullish`/`Bearish`) + Horizon (`Intraday`/`Swing`/`Position`) | Add `screenerMode` or sub-mode **`Income / Wheel (Option Selling)`** with sub-profiles (`Monthly Churn`, `Low-Risk Weekly`, `Set-and-Forget`, `Aggressive Assignment`, `Regime-Adaptive`) plus **LEAPs Mode** (`300–380 DTE`). |
| **Step 4: `step-4-ranking`** | 5 weighted rules (`trend`, `pullback` Fib, `trigger` green candle, `event`, `vol <= 34/44`) + EDGAR `fundamentals_scorer` | **New Scorer Profile:**<br>1. **Trend:** `Ripster EMA Clouds (2, 3, 4)` Weekly `>=2/3` green + Daily `>=2/3` green.<br>2. **Pullback/Trigger (Inverted):** Reward **Red Down-Days (`-5%` to `-10%`)** + **Weekly/Daily RSI Tier (`70+` Reject/Wait, `60` OTM CSP, `50` ATM CSP, `40` Stock, `30` LEAP)**; tie-break lowest RSI.<br>3. **Volatility (Inverted):** Require `IV >= 50%` (`40–70%` max score; `<40%` reject unless leveraged proxy mapped).<br>4. **Fundamentals:** Add `40/30/20/10` Giannino preset (Rev Consistency 40%, Margins 30%, TAM/Moat 20%, P/E 10%) outputting `Investment` vs `Trade` tag. |
| **Step 5: `step-5-vol-events`** | IV Rank/Abs bar + earnings proximity (`reject <21d` Swing) | Surface **IV `>=50%` threshold gauge**, **Underlying-vs-Leveraged-ETF IV comparison**, and **Earnings/FOMC blackout warning** (`>7–30 DTE` check). |
| **Step 6: `step-6-contracts`** | Long-call/put filter (`IV <= 70%`, `preferred_iv <= 55%`, `delta 0.20–0.80`) | Add **Short Put (`SELL P`) / Covered Call (`SELL C`) / LEAP (`BUY C 300–380d`)** filters:<br>• **CSP:** `DTE` per sub-profile (`30d` default, `7–15d`, `60–90d`), `yield = credit / strike >= 5%`, `PoP >= 70%` (`|delta| <= 0.30` OTM / `~0.45–0.55` ATM), `breakeven_discount >= 10%`, `IV >= 50%`.<br>• **LEAP:** `DTE >= 300` (`360–380`), `10–15% OTM`. |
| **Step 7: `step-7-trade-card`** | Long entry + stop/R:R/first-passage targets | **Wheel Trade Card:** show `Collateral Required` (`strike * 100 * qty`), `Portfolio %` (`10–30%` scaled), `Yield on Collateral %`, `PoP %`, `Assigned Cost Basis` (`strike - credit`), `Breakeven Distance %`, **Primary Exit = Auto-GTC `BUY_TO_CLOSE` @ 50% credit**, and **Roll / Assignment Contingency Plan**. |
| **Portfolio & Wheel Tracker** | Tracks open long contracts & stops | Add **Wheel Position State Machine** (`CASH` → `CSP_OPEN` → `ASSIGNED_SHARES` → `CC_OPEN` → `CALLED_AWAY`), cumulative adjusted cost basis (`strike - sum(credits)`), `80/20` CSP/LEAP split meter, and **Rolling Workflow UI**. |

### 7.2 Critical Codebase Blockers & Config Inversions to Fix First

1. **Hard Block on Option Selling in `backend/app/routers/broker.py` (Lines 95–112):**
   - Currently `if order.sec_type == "OPT" and order.action != "BUY": raise HTTPException(422, "Daily risk budget refuses naked short option opens")`.
   - Also line 95 marks `(order.action == "SELL" and right == "C")` as `bearish` and blocks it via `BEARISH_UNVALIDATED_MESSAGE`.
   - **Fix required:** Introduce explicit **`CSP` (cash-secured put)** and **`COVERED_CALL`** order intents in `broker.py` + `portfolio_exposure.py`:
     - Allow `SELL / OPEN / P` **only if** verified unencumbered cash >= `strike * 100 * quantity` (collateral reservation, **never** naked margin).
     - Allow `SELL / OPEN / C` **only if** verified unencumbered shares held in portfolio >= `100 * quantity` (covered call).
     - Note: `tradier_paper.py` (`_OPTION_SIDE`) and `tastytrade_paper.py` (`_ACTION_MAP`) already contain `("SELL", "OPEN") -> "sell_to_open"` and `("BUY", "CLOSE") -> "buy_to_close"`; verify `ibkr_paper.py` and `alpaca_paper_execution.py` parity and add linked **paired GTC 50% `BUY_TO_CLOSE`** submission after CSP fill.

2. **IV Polarity Inversion (`backend/config/contract_rules.yaml` & `scoring_rules.yaml`):**
   - Today `contract_rules.yaml` hard-rejects `max_iv_abs: 70` / `max_iv_rank: 70` and soft-penalizes `preferred_iv_abs_max: 55` (`# long-premium strategy`), while `scoring_rules.yaml` scores `iv_abs_pass_max: 34` (Swing) / `44` (Position).
   - **Fix required:** Never mutate long-premium rules in-place (`CLAUDE.md` config tests pin them). Add a separate `income_selling` / `wheel` config namespace (e.g., `backend/config/wheel_rules.yaml`) where `min_iv_abs: 50` (caution `40–49`, sweet spot `40–70`, quality-check flag `>70`).

3. **Collateral-Based Sizing vs. Debit-Premium Risk (`backend/config/risk_rules.yaml`):**
   - Today `max_single_position_pct: 0.05` and `max_loss_per_trade_pct: 0.0375` cap option debit cost (`price * 100 * qty`).
   - **Fix required:** For CSPs, `price` in exposure reservation is **collateral (`strike * 100 * qty`)**, not premium collected, governed by `max_single_csp_collateral_pct: 0.30` (default initial `0.15–0.20`), `max_total_csp_exposure_pct: 0.80`, and regime cash floor (`min_cash_pct: 0.20` healthy / `0.40` risky). For LEAPs (`BUY C`), use `initial_leap_pct: 0.02`, `max_single_ticker_leap_pct: 0.10`, `max_total_leap_pct: 0.20`.

4. **Trend & Trigger Engines (`backend/app/scoring/stock_scorer.py` & `services/strategy_engine.py`):**
   - Add `ripster_clouds` helper (Weekly + Daily EMA cloud evaluator; verify Cloud 3 & Cloud 4 EMA spans against TradingView `Ripster47`), `down_day_trigger` (`(close - prev_close) / prev_close <= -0.05` or intraday drop), `rsi_tier_router` (70/60/50/40/30), and `leveraged_etf_mapper` (`NVDA -> NVDL`, etc.).

5. **Trade Plan Inversion (`backend/app/scoring/trade_plan.py`):**
   - `build_trade_plan` currently assumes `BUY` premium risk and upward/downward directional `premium_stop` / `target_t1..t3`. Add `build_short_option_trade_plan(...)` computing `credit_collected`, `collateral_required`, `return_on_collateral_pct`, `breakeven_price`, `breakeven_discount_pct`, `gtc_take_profit_price = 0.50 * credit_collected`, and `roll_trigger_dte = 3`.
