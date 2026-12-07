# Phone order workflow (design preview, 2026-12-06)

Open `preview.html` in a browser. All numbers in it are made up. Nothing is built.
Status: decisions agreed with Kenneth in a design interview; the preview was revised on his feedback. No plan, plan audit or code yet.

## Decisions

1. Phone first. The goal is the shortest path from scan result to placed order.
2. Screens: A saved scans, B results, C one card, D review, E sent. Same shape for stocks and options.
3. Paper orders, plus Portfolio tracking ("Track only" as the secondary action).
4. A: run a saved search profile only (edited on the PC). Per profile: last run time and age,
   state (running / finished / failed with reason), candidate counts by status, regime at that run, Open results.
5. C: best contract preselected with "Change contract"; events and volatility shown as checks;
   everything else on today's cards folded under Details, nothing deleted.
6. D: limit order by default (market under Details); size from risk settings, can only be lowered;
   price and event dates re-checked; results from an earlier trading day are view only.
7. Telegram and phone notification when a run finishes or fails. Scheduled runs later.
8. Options first, then stocks.
9. First release ends at order status, Portfolio row and cancel of an unfilled order.
10. Unproven bullish stock setups may be sent as paper orders after one extra confirmation.
    Risk limits and the earnings block stay; bearish and auto-trade stay blocked.

## Added after the first preview

Screen C must fit one phone screen (checked at 375x667). A row on C opens screen C2 with the four exit methods (Ladder, Arithmetic, Monte Carlo, Barrier race). A pick is required
before ordering, as on the PC; nothing is preselected; a method not yet calculated shows a Calculate button.
Target row and "Judged on" (stock stop by default) as in `MethodPickSelector`. Screen D repeats the pick.
This takes the exit methods out of the "Details" fold in decision 5.

**Screen sizes:** the app must adapt to different phones. Kenneth's is a Xiaomi 13T Pro (about 407x904 CSS px,
not measured on the device). Layout is fluid, the main button sits at the bottom, a screen scrolls only when
its content cannot fit, and the order button must stay reachable at every size.

**Chart on screen C:** on tall screens (preview threshold 820 px) a small stock-price chart shows current price,
stock stop and the chosen target; shorter screens keep the "Chart" row. A method with no stock level
(Barrier race) draws no target line; an option premium is never plotted on the stock axis.

**Broker (decided by Kenneth):** Tradier paper is preselected on screen D.

**Change contract (C3):** best contract plus alternatives, one-line trade-off each. Choosing another
recalculates size and max loss and clears the exit method pick.
**Details (C4):** a menu, one topic per screen: score evidence, method comparison, alternative contracts,
market order, auto-trade (not decided), basket.

## What this changes elsewhere (not yet recorded there)

- Decision 10 amends `docs/adr/0001-stocks-parameters-per-horizon.md` point 5, and needs both
  order gates changed (frontend blanket block, backend adopted-cell grant) with an independent audit.
- #720 (phone scans): adds the last-run information.
- #721 (phone paper orders): contract choice moves onto the card; closing and stop changes move to a later release.
- The phone app is read-only today and the backend refuses orders from it.
- No broker cancel code was found in `backend/app`; cancel is new work.

## Open

- Inside layout of each Details page.
- Whether auto-trade is ever available from the phone (the guard denies `/auto-trade` today).
