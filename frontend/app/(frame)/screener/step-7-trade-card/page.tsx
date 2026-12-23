'use client';

/*
 * Screener Step 7 — Trade Card.
 * Prev/Next cycles ranked candidates, basket pins multiple. Track basket
 * opens a review dialog; submitting it saves every row to the Portfolio tagged
 * MANUAL. It places NO broker order (review #5, D6) -- a card's own send
 * buttons do that. A tracked row still reserves its contract and symbol (the
 * caps and the duplicate refusal count it), so tracking blocks a later send of
 * the same card until the row is closed. Successful submits surface a
 * bottom-right toast with a Portfolio link.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { Title, Text } from '@/components/primitives';
import { MarketSentiment } from '@/components/molecules/MarketSentiment';
import { FundamentalHealthCard } from '@/components/molecules/FundamentalHealthCard';
import { cardIdentityGate } from '@/lib/contractIdentityGate';
import { TradeCard, type EditOverlay, type TouchedFields } from '@/components/organisms/TradeCard';
import { CandidateNav } from '@/components/molecules/CandidateNav';
import { quoteWarning } from '@/lib/quoteWarning';
import { SendToBrokerDialog, type TrackingEarningsNote } from '@/components/organisms/SendToBrokerDialog';
import type { ReviewedTrackingOrder, TrackingPreview, TrackingSubmitResult } from '@/lib/trackingReview';
import { changedSince, differenceFor, reasonText, reviewLines } from '@/lib/trackingReview';
import { SubmissionReview, SubmissionReviewWarnings } from '@/components/organisms/SubmissionReview';
import { BrokerOrderReview } from '@/components/organisms/BrokerOrderReview';
import { BrokerOrderOutcome } from '@/components/organisms/BrokerOrderOutcome';
import {
  captureBrokerRequest, responseFacts,
  type BrokerResponseFacts, type CapturedBrokerRequest, type DirectOrderOutcome,
} from '@/lib/brokerReview';
import { usePortfolioStore, persistPosition, applyPersistedPosition, previewPosition } from '@/lib/portfolioStore';
import { useRiskStore, RISK_UNAVAILABLE_MESSAGE } from '@/lib/riskStore';
import { useScanStore } from '@/lib/scanStore';
import { selectCardEdits } from '@/lib/cardEdits';
import { logAudit } from '@/lib/audit';
import { StatusBadge } from '@/components/atoms/StatusBadge';
import type {
  TradeCardData, StructuralStop, FirstPassageEstimate, FirstPassageContext, ExitPlan, MaxLossOverride, MethodPick,
  PortfolioPosition,
} from '@/types/domain';
import { BrokerPicker }      from '@/components/organisms/BrokerPicker';
import { AutoTradeArm }      from '@/components/organisms/AutoTradeArm';
import { useAutoTradeStore } from '@/lib/autoTradeStore';
import { premiumStopDollarToSend, premiumStopDropText, type PremiumStopDropReason } from '@/lib/premiumStop';
import { useSettingsStore } from '@/lib/settingsStore';
import {
  buildSubmissionDraft, directExpiryBlock, stampPosition, optionSymbolFor, submissionToken, submissionDifferences,
  type SubmissionDraft, type SubmissionInputs,
} from '@/lib/submissionDraft';
import {
  checkInvalidation, MISSING_INVALIDATION_MESSAGE, MISSING_INVALIDATION_TITLE,
  checkMethodPick, MISSING_METHOD_PICK_MESSAGE, MISSING_METHOD_PICK_TITLE,
} from '@/lib/risk';
import { api }               from '@/lib/api';
import {
  applyPickedContract, contractKeyFor, horizonFieldsFrom, mergePlan, resolveBasketCards,
  rrOverridesForPlan, entryOverridesForPlan, withCachedEstimate,
  cacheStructural, cacheFirstPassage, cacheExitPlan,
  type OverriddenCard, type RecomputedPlanShape, type CachedFirstPassage, type CachedStructural, type CachedExitPlan,
} from '@/lib/tradeCardOverride';
import { useTradeCardUiStore } from '@/lib/tradeCardUiStore';
import { useDirectSendNotesStore, type DirectSendNote } from '@/lib/directSendNotesStore';
import {
  brokerLabelFor, classifyDirectFailure, contractLabelFor, directOrderBlock, directSendNoteText,
  isNotFound, removeConfirmText, whyOf, type DirectOutcome,
} from './directOrder';
import styles from '../screener.module.css';
import toastStyles from './toast.module.css';
import paperStyles from './page.module.css';
import disclosure from '@/styles/disclosure.module.css';
import { BEARISH_UNVALIDATED_MESSAGE, isBearishUnvalidated } from '@/lib/unvalidated';
import {
  earningsGateFor, earningsActionsFor, scanVetoDays, scanHoldCautionDays,
  EARNINGS_VETO_MESSAGE, EARNINGS_HOLD_TEXT,
} from '@/lib/earningsGate';
import { useEarningsOverrideStore } from '@/lib/earningsOverrideStore';

// Fix #3 (review) / audit round 1 F4+F8: the veto, its sentence and the
// unknown-earnings arm refusal live in lib/earningsGate.ts, shared with the
// @contextRail checklist so the rail and these buttons cannot disagree.

function nowISOLocal(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` +
    `T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
  );
}

function todayISO(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function generateRecId(): string {
  return 'REC-' + Date.now() + '-' + Math.random().toString(36).slice(2, 6).toUpperCase();
}

/** Drop one row from the local store by rec_id. A `syncFromBackend` may have
 *  copied a saved row in between the save and the broker's answer. */
function dropLocal(recId: string): void {
  usePortfolioStore.setState((s) => ({ positions: s.positions.filter((p) => p.recId !== recId) }));
}

/** Hard-DELETE one tracked row by rec_id, then drop it locally. Shared by the
 *  auto-delete and a note's Remove (plan X1), so neither can skip the last
 *  step: a sync whose GET started BEFORE the DELETE resolves after it and
 *  writes the deleted row back, and a Close on that stale row then books a
 *  phantom closed trade into History. A forced sync chains after the one in
 *  flight, so its GET post-dates the DELETE; the row is dropped again after it.
 *  Throws what the DELETE threw -- except a `→ 404` when `notFoundIsFinal`. */
async function removeTrackedRow(recId: string, notFoundIsFinal: boolean): Promise<void> {
  try {
    await api.deletePortfolioPosition(recId);
  } catch (e) {
    if (!(notFoundIsFinal && isNotFound(e))) throw e;
  }
  dropLocal(recId);
  void usePortfolioStore.getState().syncFromBackend(true).then(() => dropLocal(recId));
}

function addDirectNote(n: Parameters<ReturnType<typeof useDirectSendNotesStore.getState>['addNote']>[0]): void {
  useDirectSendNotesStore.getState().addNote(n);
}

/** #583 — the account id entered in Settings → Brokers for a broker, or null.
 *  Display only: the server sends with the credentials it has stored. */
function settingsAccountFor(broker: string): string | null {
  const s = useSettingsStore.getState();
  const id = broker === 'ibkr_paper' ? s.ibkrPaper.accountId
    : broker === 'tradier_paper' ? s.tradierPaper.accountId
    : broker === 'tastytrade_paper' ? s.tastytradePaper.accountId
    : '';
  return id && id.trim() !== '' ? id.trim() : null;
}

/** #583 — one open broker review: everything captured when it was built. The
 *  confirmation posts `request` itself and saves `pos` under
 *  `preview.fingerprint`; neither is rebuilt afterwards. */
interface BrokerReviewState {
  orderType: 'LMT' | 'MKT';
  contractKey: string;
  label: string;
  broker: string;
  brokerLabel: string;
  account: string | null;
  /** The quantity the card asked for. */
  contracts: number;
  /** The quote the draft was built from (the staleness check reuses it). */
  livePrice: number | null;
  /** The live mid when the probe confirmed one, for the estimate line. */
  marketMid: number | null;
  /** The global premium stop the draft was built with: the reviewed lines keep
   *  reading it, so a later Settings change cannot rewrite what was reviewed. */
  globalPremiumStopPct: number | null;
  draft: SubmissionDraft;
  /** The stamped position: previewed, then POSTed unchanged. Its recId is the saved-row identity. */
  pos: PortfolioPosition;
  preview: TrackingPreview;
  request: Readonly<CapturedBrokerRequest>;
  changedSinceReview: string[] | null;
}

/* #581 — `positionFromOrder` (Track basket's builder) moved to
 * `lib/submissionDraft.ts` unchanged in output, as did `buildPaperPosition`.
 * The review and both submissions now consume the same draft; the
 * golden-payload suite pins the outbound bytes. */

interface ToastState {
  saved:   number;   // confirmed saved by the backend
  queued:  number;   // saved locally, pending a backend retry
  // Positions whose requested size was auto-reduced by the backend's risk
  // check to fit exposure limits — "SYMBOL: N contracts" per entry.
  adjusted: string[];
}

export default function Step7Page() {
  // The controlled method selector renders inline in TradeCard's decision
  // section (no decisionTarget is passed), which also hosts this page's broker
  // execution panel (#608); AutoTradeArm retains its original page
  // ownership/predicate even while an override plan is pending.
  const [cards, setCards]         = useState<TradeCardData[]>([]);
  const [active, setActive]       = useState<string>('');
  const [basket, setBasket]       = useState<string[]>([]);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [toast, setToast]         = useState<ToastState | null>(null);
  const [recIdMap, setRecIdMap]   = useState<Record<string, string>>({});
  // "Check structure" results captured from the active TradeCard, per CONTRACT
  // (contractKeyFor, the key estimatesByContract / exitPlanByContract use). The
  // structural LEVEL is a function of (symbol, direction, stock_price) only, but
  // since B2 the cached response also carries `stopCost` -- the stop-vs-premium
  // verdict priced against THIS contract's strike, DTE and premium -- so a
  // symbol key would let contract A's verdict be spliced onto contract B's card
  // (A8, open_questions[51]). A contract with no key (incomplete details) is
  // never cached. Serves two readers: the order-send path (which
  // needs just `.stop.price`) and the TradeCard restore path (which needs the whole
  // level plus the price it was measured against, so the Exit Plan section can
  // still show the restored level itself — the R:R-vs-structural-stop column is
  // a separate matter: it never recomputes from a restore alone, only from a
  // fresh Estimate click with both sides independently reconfirmed, see round 5
  // of the plan's audit notes). Only ever populated for
  // whichever symbol is/was the active card, since "Check structure" is a
  // single-card, user-triggered action (see TradeCard's onStructuralStopChange doc
  // comment). Undefined (never fetched/reset) leaves a symbol's entry untouched
  // rather than clearing it, so navigating away and back to an already-checked
  // candidate doesn't lose its captured level.
  const [structuralByContract, setStructuralByContract] = useState<Record<string, CachedStructural>>({});
  /** The cached structural stop LEVEL for the contract a card carries, or null. */
  const structuralStopPriceFor = (c: TradeCardData): number | null => {
    const k = contractKeyFor(c);
    return k ? structuralByContract[k]?.stop?.price ?? null : null;
  };
  // "Estimate" (Monte Carlo first-passage) results, per CONTRACT — unlike the
  // structural stop these ARE contract-specific (every optionPrice is
  // premium*(1+pct) off that contract's own premium), so they're keyed by
  // contractKeyFor, the same identity plansBySymbol tags its entries with.
  const [estimatesByContract, setEstimatesByContract] = useState<Record<string, CachedFirstPassage>>({});
  // "Compute Exit Plan" results, per CONTRACT — same reasoning as
  // estimatesByContract: the plan's repricing/probability is computed off
  // that contract's own strike/dte/premium, so it must be keyed by contract,
  // not symbol.
  const [exitPlanByContract, setExitPlanByContract] = useState<Record<string, CachedExitPlan>>({});
  // Feature 7 — the single shared source of truth for "how many contracts" a
  // given symbol's order carries. Keyed by SYMBOL (not contract): a contract
  // switch within the same symbol should not reset a user's sizing choice. Fed into TradeCard's existing
  // `contracts` prop (which already seeds `overlay.contracts` on mount and
  // re-syncs via a `[initialContracts]` effect) and updated from the existing
  // `onEditsChange` callback — no new prop/callback pair needed on TradeCard
  // itself. Every order-placement path (quick Place Limit/Market, auto-trade
  // arm, and SendToBrokerDialog's initial row seed) reads from this same map,
  // fixing the pre-existing bug where each of those defaulted to a hardcoded
  // 1 independent of what the card displayed.
  // Named `orderContractsBySymbol` (not `contractsBySymbol`) to avoid
  // colliding with the pre-existing scanStore selector of that name below
  // (`Record<symbol, OptionContract[]>` — the picked-contract-per-symbol map,
  // an unrelated concept that happens to share a plausible name).
  const [orderContractsBySymbol, setOrderContractsBySymbol] = useState<Record<string, number>>({});
  // Piece 4 — the card's editable "Premium stop" DOLLAR field, cached off the
  // overlay channel that already carries `contracts`.
  //
  // Keyed by CONTRACT, not by symbol, unlike `orderContractsBySymbol` beside
  // it. A contracts count is genuinely a decision about the underlying; a
  // dollar premium stop is meaningful only against the premium of the one
  // contract it was typed on. TradeCard resets its overlay on a contract
  // change with a bare `setOverlay` that does not call `onEditsChange`, so a
  // symbol-keyed map kept the PREVIOUS contract's dollar: edit the AAPL 190C
  // ($5.20 mid, $3.12 stop), switch to the 200C ($4.00 mid), send, and the
  // 200C was armed at 78% — or, on a cheaper contract, at a ratio above 1,
  // which the router stores as NULL so the user's choice vanished silently.
  // Same keying as `exitPlanByContract`/`estimatesByContract`, for the same
  // reason.
  // NULL means "the user has not touched this card's premium stop", which is a
  // distinct state from any dollar amount and the reason this cache cannot
  // simply hold `overlay.premiumStop`: the overlay is SEEDED with
  // `exit.premiumStop` (the global percentage in dollars), the card reports its
  // whole overlay on every patch, and the seed itself moves under an untouched
  // field when `mergePlan` lands. Only the card knows which it is, so it tells
  // us -- see `onEditsChange`'s `meta.touched.premiumStop`.
  // PHASE G piece 5, build step 2 (spec §5). These four caches used to be
  // `useState` on this page. They now live in ONE scan-stamped slice on
  // scanStore, read through `selectCardEdits` -- which returns an EMPTY slice
  // whenever the slice's `scan_id` stamp does not match the scan currently in
  // the store, so a previous run's typed levels can never render on a card
  // built from new prices.
  //
  // READ THE SLICE ONLY THROUGH THIS SELECTOR. `state.optionsCardEdits` read
  // directly would skip the stamp check, which is the single defect this design
  // exists to make impossible.
  const cardEdits = useScanStore((s) => selectCardEdits(s, 'options'));
  const setCardEdit = useScanStore((s) => s.setCardEdit);
  const clearCardPick = useScanStore((s) => s.clearCardPick);
  const premiumStopByContract = cardEdits.premiumStop;
  // The card's editable INVALIDATION -- the underlying stock level that becomes
  // `PortfolioPosition.stop` and drives STOP_REACHED. Keyed by SYMBOL, like
  // `maxLossOverrideBySymbol` beside it and unlike `premiumStopByContract`
  // (and `structuralByContract`, whose cached response carries a
  // contract-priced stopCost): an invalidation is a price level on the
  // UNDERLYING, so it is the same thesis whichever strike expresses it, while a
  // dollar premium stop is meaningful only against one contract's premium.
  //
  // NULL means "untouched, use the card's own `exit.invalidation`" -- the same
  // distinct state `premiumStopByContract` carries, for the same reason: the
  // seed moves under an untouched field when `mergePlan` lands, so a cached
  // seed would pin the stop to a level the plan has since replaced.
  const invalidationBySymbol = cardEdits.invalidation;
  // The card's editable ENTRY LIMIT -- the option premium posted as the broker
  // order's `limit_price`. Contract-keyed for the same reason the premium stop
  // is: it is a price for one contract, meaningless against another.
  const entryLimitByContract = cardEdits.entryLimit;
  /** Bumped in lockstep with clearing the three edit caches below, and handed
   *  to TradeCard as `resetKey`. Without it the parent dropped a cached edit
   *  while the card kept showing (and keeping touched) the same value -- the
   *  card said $2.71 and the order said $6.00. See the prop's own note. */
  const [scanEpoch, setScanEpoch] = useState(0);
  const handleEditsChange = (
    symbol: string,
    cardContractKey: string | null,
    overlay: EditOverlay,
    meta: { touched: TouchedFields },
  ) => {
    setOrderContractsBySymbol((prev) =>
      prev[symbol] === overlay.contracts ? prev : { ...prev, [symbol]: overlay.contracts },
    );
    // The identity-preserving guard these three carried inline now lives in
    // `writeCardEdit` (lib/cardEdits.ts), for the same reason it existed here:
    // the card reports its whole overlay on every patch, so an unchanged write
    // must not produce a new object or every render re-triggers this cascade.
    // `null` still means "untouched", which is why `meta.touched` gates each.
    setCardEdit('options', 'invalidation', symbol,
      meta.touched.invalidation ? overlay.invalidation : null);
    if (!cardContractKey) return;
    setCardEdit('options', 'premiumStop', cardContractKey,
      meta.touched.premiumStop ? overlay.premiumStop : null);
    setCardEdit('options', 'entryLimit', cardContractKey,
      meta.touched.entryLimit ? overlay.entryLimit : null);
  };
  /** The cache key for the two CONTRACT-keyed edits (entry limit, premium
   *  stop). `contractKeyFor` returns null whenever `contractDetails` is
   *  missing a strike, an expiry or a right, and `handleEditsChange` used to
   *  early-return on that null — so on such a card the user's typed entry
   *  limit was displayed, then silently dropped: the card showed $2.71 while
   *  `entryLimitFor` fell back to `card.entry.limit` and the button label AND
   *  the posted `limit_price` were both $2.50. That is the display-vs-send
   *  disagreement this whole branch exists to remove, re-entered through the
   *  one code path that skipped the cache.
   *
   *  The fallback embeds `card.contract` (the display label the send path
   *  already falls back to in `toOptionSymbol`), so it is still per-contract:
   *  it cannot merge an edit made on one contract into another, which is the
   *  property `contractKeyFor` exists to guarantee. Writer and both readers go
   *  through this one function, so they cannot disagree about the key. */
  const editKeyFor = (card: TradeCardData | undefined): string | null => {
    const strict = contractKeyFor(card);
    if (strict) return strict;
    if (!card?.symbol || !card.contract) return null;
    return `${card.symbol}|${card.contract}`;
  };

  // The ONE place either send path decides what to post. Reading the map is
  // not enough on its own: the overlay is seeded with `exit.premiumStop`, which
  // is the global percentage rendered in dollars rather than anything the user
  // chose, and the card reports its whole overlay on every patch. See
  // `premiumStopDollarToSend`.
  const premiumStopDollarFor = (card: TradeCardData): number | null => {
    const key = editKeyFor(card);
    return premiumStopDollarToSend(key ? premiumStopByContract[key] : null);
  };
  // The ONE place every send path resolves the invalidation stop, so a position
  // cannot be stored at a level different from the one the card was showing.
  // Falls back to the card's own value, which is what an untouched field means
  // -- and which stays live as `mergePlan` updates it, precisely because an
  // untouched field caches `null` rather than a snapshot of the seed.
  // NULLABLE since piece 3: `card.exit.invalidation` is null on a candidate
  // restored from a scan session persisted before it, whose stored flat
  // percentage the scanStore v15 migration stripped. The user can clear that by
  // typing a stop, which lands in this same cache.
  //
  // EVERY send path refuses such a card as of DIRECT-SEND-STOP-GATE-2026-09-09,
  // and it took a second build to get there. `missing_invalidation` is raised by
  // `checkTradeRisk`, which runs ONLY in SendToBrokerDialog -- the basket path.
  // The two DIRECT buttons ("Place Limit", "Right Now — Market") never called it
  // and stored `PortfolioPosition.stop = null` instead. That was not a wrong
  // number -- the field is already `number | null`, and both alert engines skip a
  // null stop (alertEngine.ts's STOP_REACHED, the backend `alert_generator`'s
  // `pos.stop is not None`) -- so it sat below the audit gate and was logged
  // against main rather than widened into the piece-3 branch. What it DID mean is
  // that a position opened that way armed no stop alert at all and looked
  // entirely normal in the portfolio list, which is discovered at the worst
  // possible moment. Kenneth chose the refusal over a marker on the position.
  // `stopMissing` below is that gate, and AutoTradeArm takes the same check as a
  // prop -- gating only these two would have moved the hole rather than closed
  // it.
  const invalidationFor = (card: TradeCardData): number | null =>
    invalidationBySymbol[card.symbol] ?? card.exit.invalidation;
  // Whether the value `invalidationFor` just returned was TYPED or inherited.
  // The cache holds null for an untouched field precisely so these two can be
  // told apart. The backend re-anchors a plan-derived stop by
  // (live price - scanStockPrice) and must be told to skip that for a typed
  // one: a $180 stop typed against a $200 quote on a stock scanned at $145
  // was stored as $235, above spot, raising a Critical STOP_REACHED on the
  // first backend scan for a stop the user believed was 10% away.
  const invalidationIsUserSetFor = (card: TradeCardData): boolean =>
    invalidationBySymbol[card.symbol] != null;
  // ROUND 10 finding 6 -- the basket once derived `stopIsUserSet` from the
  // resolved (never-null) stop, so every basket position claimed a typed stop.
  // Since #581 both send paths take the flag from `invalidationIsUserSetFor`
  // through `submissionInputsFor`, so they cannot disagree on it again.
  // Likewise for the limit price every order path posts, and for the button
  // label that promises it. A label showing one price while the order carries
  // another is the same defect wearing a different hat.
  const entryLimitFor = (card: TradeCardData): number => {
    const key = editKeyFor(card);
    return (key ? entryLimitByContract[key] : null) ?? card.entry.limit;
  };
  // Feature 5 — the shared pre-trade max-loss override cache, keyed by SYMBOL
  // (a risk decision about the underlying, not exitPlanByContract). Fed into TradeCard's initialMaxLossOverride prop
  // and updated from onMaxLossOverrideChange; also read by
  // buildPaperPosition/positionFromOrder (to carry the override onto the
  // created PortfolioPosition) and SendToBrokerDialog (so its own risk check
  // knows about an active override and doesn't force a spurious extra
  // confirmation click).
  // Phase G piece 5 -- in the same stamped slice as the three above. It was the
  // one edit cache the `[scanResult]` effect below forgot to clear (spec §5.1
  // calls that "an omission, not a decision"); sharing one slice with one stamp
  // is what makes forgetting it again impossible rather than merely fixed.
  const maxLossOverrideBySymbol = cardEdits.maxLossOverride;
  const handleMaxLossOverrideChange = (symbol: string, override: MaxLossOverride | null) => {
    setCardEdit('options', 'maxLossOverride', symbol, override);
  };
  /** Phase G piece 5 (§6.2) — the trader's explicit exit-method pick, in the
   *  SAME stamped slice as the four caches above and keyed by CONTRACT through
   *  `editKeyFor`, like the entry limit and the premium stop and unlike the
   *  invalidation: a pick names one target row out of one contract's plan, and
   *  is meaningless against another's numbers.
   *
   *  Absent means NO PICK, which is a real state the send gate (build step 4)
   *  reads. Going through `selectCardEdits` above is what makes a pick from a
   *  previous scan absent rather than merely old — §7.4 leans on exactly that:
   *  a stale pick is gone, so the gate refuses the send instead of stamping
   *  last scan's price onto this scan's position. */
  const methodPickByContract = cardEdits.picks;
  const methodPickFor = (card: TradeCardData | undefined): MethodPick | null => {
    const key = editKeyFor(card);
    return (key ? methodPickByContract[key] : null) ?? null;
  };
  const handleMethodPickChange = (card: TradeCardData, pick: MethodPick | null) => {
    const key = editKeyFor(card);
    // No key, no write — and unlike the three typed prices this cannot silently
    // drop an edit the card still displays, because `editKeyFor`'s fallback
    // (`SYMBOL|contract`) returns null only when the card has neither a symbol
    // nor a contract label, which is not a card.
    if (!key) return;
    // `picks` holds no nulls: a present key means a human picked, so clearing
    // is a DELETE, not a stored null. See `clearCardPick`.
    if (pick) setCardEdit('options', 'picks', key, pick);
    else clearCardPick('options', key);
  };
  // Both write paths delegate to a pure reducer in lib/tradeCardOverride.ts,
  // alongside the read side (withCachedEstimate) — the two rules they enforce are
  // the highest-consequence logic in this feature and are unit-tested there rather
  // than living as untestable inline closures here:
  //   1. a `undefined`/`null` sentinel (reset on contract switch, or cleared at the
  //      start of a re-run) is IGNORED, so an in-flight or failed re-run never
  //      destroys the value already on screen;
  //   2. an unchanged write returns the IDENTICAL `prev` object, which is what
  //      breaks the render cascade — the callback props passed to TradeCard below
  //      are fresh inline closures every render (matching this file's existing
  //      style for onSendToBroker etc.) and TradeCard keeps a ref synced to them
  //      via its own effect, so a write that always produced a new object would
  //      re-render the parent on every TradeCard render, re-create the props,
  //      re-fire that sync effect... unbounded. React skips the re-render on an
  //      identical state reference, so a no-op call here is genuinely a no-op.
  const handleStructuralStopChange = (
    key: string | null,
    stop: StructuralStop | null | undefined,
    stockPrice: number | null,
  ) => { if (key) setStructuralByContract((prev) => cacheStructural(prev, key, stop, stockPrice)); };
  const handleFirstPassageChange = (
    key: string | null,
    estimate: FirstPassageEstimate | null | undefined,
    context: FirstPassageContext | null,
  ) => setEstimatesByContract((prev) => cacheFirstPassage(prev, key, estimate, context));
  const handleExitPlanChange = (
    key: string | null,
    plan: ExitPlan | null | undefined,
  ) => setExitPlanByContract((prev) => cacheExitPlan(prev, key, plan));

  useEffect(() => {
    setRecIdMap((prev) => {
      const next: Record<string, string> = {};
      for (const c of cards) {
        next[c.symbol] = prev[c.symbol] || generateRecId();
      }
      return next;
    });
  }, [cards]);

  const { selectedBroker, setSelectedBroker, armed, autoMode } = useAutoTradeStore();
  const [limitPlacing,   setLimitPlacing]     = useState(false);
  const [marketPlacing,  setMarketPlacing]    = useState(false);
  // Carries the contract label: a direct send's result can land after Prev/Next.
  const [paperOrderId,   setPaperOrderId]     = useState<{ label: string; id: string } | null>(null);
  const directNotes = useDirectSendNotesStore((s) => s.notes);
  // #583 — the open review of a direct send, and the last send's outcome
  // (only the facts its broker response supplied). Per card, like paperOrderId.
  const [brokerReview,   setBrokerReview]     = useState<BrokerReviewState | null>(null);
  const [orderOutcome,   setOrderOutcome]     = useState<DirectOrderOutcome | null>(null);
  const [orderError,     setOrderError]       = useState<string | null>(null);
  // A LIST, not one slot. Both writers below used to call `setSizeAdjustedNote`
  // on the same string state, so an order that was BOTH size-reduced and had
  // its premium stop dropped showed whichever landed second and silently lost
  // the other -- two independent things the user needs to know about the same
  // fill. Appending keeps both.
  const [saveNotes, setSaveNotes] = useState<string[]>([]);
  const addSaveNote = useCallback((note: string) => {
    setSaveNotes((prev) => (prev.includes(note) ? prev : [...prev, note]));
  }, []);
  // The BASKET's notes (A8, open_questions[61]). Kept apart from `saveNotes`
  // because they have a different lifetime: a basket covers several symbols,
  // so its "premium stop could not be applied" disclosures must survive
  // Prev/Next -- the `[active]` effect used to destroy them on the first
  // keystroke, before they could be read. Cleared only when the NEXT send of
  // any kind starts (the three send paths below).
  const [basketNotes, setBasketNotes] = useState<string[]>([]);
  // The BASKET's failure banner (A8b), split out of `orderError` for the same
  // reason as `basketNotes` above and with the same lifetime: the rejected rows
  // were rolled back and the toast counts only placed orders, so this banner is
  // the only record that an order was NOT saved. The state survives Prev/Next
  // and a new scan landing, and is cleared only when the next send of any kind
  // starts; it renders only while a card is shown (the `effectiveCard` block).
  // Like `basketNotes` it is page state, so leaving Step 7 drops it.
  // `orderError` keeps the direct paths' per-card lifetime (the `[active]`
  // effect clears it).
  const [basketError, setBasketError] = useState<string | null>(null);
  const sizeNote = (adjustedQty: number) =>
    `Size reduced to ${adjustedQty} contract${adjustedQty === 1 ? '' : 's'} to fit exposure limits. The order was sent for ${adjustedQty}.`;
  // The one place the card can tell the user their premium stop did not survive
  // the save-time re-anchor. The router logs it server-side and the position
  // quietly inherits the global -- a TIGHTER stop than the one asked for.
  // STOP-SEMANTICS -- the wording (and the reason it names) is shared with the
  // Portfolio banner through `premiumStopDropText`.
  const droppedStopNote = (requested: number | null, reason: PremiumStopDropReason, keptPct?: number) =>
    premiumStopDropText(requested, reason, keptPct);
  /* ROUND 10 finding 1 — the quote CARRIES THE CONTRACT IT IS FOR.
   *
   * These used to be bare values, cleared at the top of the fetch effect. The
   * effect has an early return ABOVE that clear (the override-already-claimed
   * dedup gate), so on Next-then-Prev back to a candidate whose contract was
   * user-picked in step 6, the effect re-ran, returned early, and left the
   * OTHER candidate's quote standing. The AAA card then printed BBB's mid,
   * `buildPaperPosition` stored it as AAA's entryPrice, and round 9's own
   * `liveMid` prop carried it into the auto-trade arm request and into the
   * card's premium-stop bounds -- so a $2.22 contract accepted a $7.00
   * "premium stop" and the daily-loss gate booked the wrong premium entirely.
   *
   * Clearing before the early return would fix that one path. Keying fixes
   * every path, including the next early return someone adds: a quote whose
   * key does not match the card on screen is not this card's quote, and
   * `liveQuoteForCard` below is the only thing any consumer may read. */
  const [liveQuote,      setLiveQuote]        = useState<{ key: string; price: number; delta: number; theta: number; ivRank: number | null; iv: number | null; spread: number; volume: number; quoteLive?: boolean | null; quoteState?: string | null } | null>(null);
  const [quoteConfirmation, setQuoteConfirmation] = useState<{ contractKey: string } | null>(null);
  const quoteConfirmationRef = useRef<{ contractKey: string } | null>(null);
  const quoteRequestGenerationRef = useRef(0);
  const updateQuoteConfirmation = (confirmation: { contractKey: string } | null) => {
    quoteConfirmationRef.current = confirmation;
    setQuoteConfirmation(confirmation);
  };
  const [liveStockPrice, setLiveStockPrice]   = useState<{ symbol: string; price: number } | null>(null);
  const [fetchingQuote,  setFetchingQuote]    = useState(false);
  // Recomputed Entry/Exit/RR/targets, per SYMBOL, for every overridden contract —
  // the active card AND every overridden basket item share this one cache so a
  // tracked basket row never falls back to an auto-pick's stale plan just
  // because that symbol isn't the currently-active card. Each entry is tagged
  // with the contract key it was computed for so a plan for contract A is never
  // merged onto contract B while B's recompute is still in flight.
  const [plansBySymbol, setPlansBySymbol]     = useState<Record<string, { key: string; plan: RecomputedPlanShape }>>({});
  const [planErrors,    setPlanErrors]        = useState<Record<string, string>>({});
  const [recomputeTick, setRecomputeTick]     = useState(0);   // bump to force a retry after a failure
  // Tracks which (symbol -> contractKey) a recompute has already been fired for,
  // so the effect below doesn't refire on every render — cleared per-symbol by
  // retryPlan() to force a refetch after a failure.
  const requestedPlanKeysRef = useRef<Record<string, string>>({});

  const scanResult          = useScanStore((s) => s.scanResult);
  // STOCKS-HORIZON-P0B B7: the scan's hold, for the veto-window fallback on a
  // result persisted before `event_window.veto_days` existed.
  const scanContext         = useScanStore((s) => s.context);
  const earningsWindow      = {
    rejectDays:      scanResult?.event_window?.reject_days,
    vetoDays:        scanVetoDays(scanResult?.event_window, scanContext),
    holdCautionDays: scanHoldCautionDays(scanResult?.event_window, scanContext),
  };
  // EARNINGS-HOLD-TIERS: subscribed so a confirmed (or cleared) override
  // re-renders every control it opens.
  const earningsOverrides   = useEarningsOverrideStore((s) => s.overrides);
  /** One card's earnings verdict and what it leaves enabled. The active card,
   *  every basket row and the submit all read this one helper. */
  const earningsFor = (c: TradeCardData | null | undefined) => {
    const gate = earningsGateFor(c, scanResult?.timestamp, earningsWindow);
    // Judged against the scan result in the store NOW, not this render's.
    const overrideActive = !!c && useEarningsOverrideStore.getState()
      .isActive(c.symbol, useScanStore.getState().scanResult?.timestamp);
    const override = overrideActive ? earningsOverrides[c.symbol] ?? null : null;
    // The yellow warning, shown beside Place and in the Track dialog.
    const holdWarning = gate.hold
      ? `${EARNINGS_HOLD_TEXT}${gate.daysNow != null ? ` (earnings in ${gate.daysNow}d)` : ''}`
      : null;
    return { gate, override, holdWarning, actions: earningsActionsFor(gate, overrideActive) };
  };
  /** #936 — one card's contract-identity verdict (the RESOLVED card). The
   *  active card, every basket row and the submit all read this one helper. */
  const identityFor = (c: OverriddenCard | null | undefined) =>
    cardIdentityGate(scanResult?.identity_checked, c);
  const setSelectedSymbol   = useScanStore((s) => s.setSelectedSymbol);
  const pickedContracts     = useScanStore((s) => s.pickedContracts);
  const contractsBySymbol   = useScanStore((s) => s.contractsBySymbol);

  useEffect(() => {
    // A new scan invalidates every cached "Estimate" and "Check structure"
    // result: both were computed against the previous run's prices (and, for
    // the estimate, against that run's recomputed invalidation level), so
    // carrying them forward would show pre-scan numbers on post-scan cards.
    // NOTE this also clears the levels the order-send path reads — a structural
    // stop checked before a scan no longer rides along into a position opened
    // after it, which is the intended behaviour, not a side effect.
    //
    // In practice this line is belt-and-suspenders, not the primary guard:
    // `setScanResult` has exactly two production callers (RunScanButton, on
    // the separate step-3-direction route, and StoreHydration's mount-only
    // effect), so the only way this effect ever runs with a genuinely NEW
    // scanResult is if the user leaves this page to reach RunScanButton —
    // which unmounts Step7Page and, with it, these two useState caches,
    // independent of this call. Kept in case that ever stops being true (an
    // in-place scan re-run added to this page, a live scan-result push), so
    // this file doesn't silently rely on an invariant that lives elsewhere.
    setEstimatesByContract({});
    setStructuralByContract({});
    setExitPlanByContract({});
    // The per-symbol contract COUNT too (A8, open_questions[68]): a size typed
    // against the previous run must not ride into the next run's order. Same
    // belt-and-suspenders standing as the three caches above; on mount the
    // map is already empty, so the mount run changes nothing.
    setOrderContractsBySymbol({});
    // THE FOUR EDIT CACHES ARE NOT CLEARED HERE, AND MUST NOT BE (Phase G piece
    // 5, spec §5 / §5.1). They now live in one scan-stamped slice on scanStore,
    // and the stamp already does this job: a new `scan_id` makes every older
    // edit read as empty, by every path that lands a result rather than only
    // the ones someone remembered to wire.
    //
    // Re-adding a reset call here would be worse than redundant -- it would be
    // WRONG. This effect also runs on MOUNT, where `scanResult` has not changed
    // at all, and on mount the slice may legitimately hold edits StoreHydration
    // just restored alongside the very result they were stamped against. A
    // blanket reset would destroy a restored pick on every page load, which is
    // exactly what spec test 11b pins against.
    //
    // The three FETCHED caches above still clear, because they are still local
    // `useState` and are not stamped by anything.
    // The card must still reset with them:
    setScanEpoch((n) => n + 1);
    if (scanResult?.candidates?.length) {
      setCards(scanResult.candidates);
      if (scanResult.candidates[0]) setActive(scanResult.candidates[0].symbol);
    } else {
      setCards([]);
      setActive('');
    }
  }, [scanResult]);

  useEffect(() => {
    if (active) setSelectedSymbol(active);
  }, [active, setSelectedSymbol]);

  // Clear paper order feedback when the user navigates to a different candidate.
  useEffect(() => {
    setPaperOrderId(null); setOrderError(null); setSaveNotes([]);
    // #583 — a review belongs to the card it was built for; leaving it closes it.
    setBrokerReview(null); setOrderOutcome(null);
  }, [active]);

  const addPosition = usePortfolioStore((s) => s.addPosition);
  const incrementDaily = useRiskStore((s) => s.incrementDaily);
  // MOBILE-P0 T3b: no send, arm or sized order from this page unless the backend's limits are loaded.
  const riskReady = useRiskStore((s) => s.riskStatus === 'ready');

  const cardIndex = useMemo(
    () => Object.fromEntries(cards.map((c) => [c.symbol, c])),
    [cards],
  );
  const symbols = cards.map((c) => c.symbol);

  const card = cardIndex[active] ?? cards[0];

  /** Resolve the picked (overridden) contract for any symbol, given the current
   *  scanStore picks — used for the active card AND every basket item so both
   *  paths apply the exact same override logic. */
  function resolvePickedCard(symbol: string): OverriddenCard | undefined {
    const raw = cardIndex[symbol];
    if (!raw) return undefined;
    const pid = pickedContracts[symbol];
    const picked = pid ? contractsBySymbol[symbol]?.find((c) => c.id === pid) : undefined;
    return applyPickedContract(raw, picked);
  }

  // The active card with the user-selected contract's details swapped in.
  // NOTE: this only updates the Contract Details block — Entry/Exit/RR/targets
  // are recomputed asynchronously (see the shared per-symbol effect below) and
  // merged into `effectiveCard`, so the whole card describes the selected contract.
  const pickedCard = card ? resolvePickedCard(card.symbol) : undefined;
  const isOverride = !!pickedCard?._userOverride;
  // #936 — judged on the resolved card: the scan's own contract is shown, and
  // gated, whenever it carries no `_userOverride` (whatever pick id is stored).
  const identity = identityFor(pickedCard);
  const { canQuote } = identity.actions;

  const liveQcd = pickedCard?.contractDetails;
  const contractKey = contractKeyFor(pickedCard);
  const currentContractKeyRef = useRef(contractKey);
  const selectionEpochRef = useRef(0);
  if (currentContractKeyRef.current !== contractKey) {
    selectionEpochRef.current += 1;
    quoteConfirmationRef.current = null;
  }
  currentContractKeyRef.current = contractKey;
  useEffect(() => () => { currentContractKeyRef.current = null; }, []);
  useEffect(() => { updateQuoteConfirmation(null); }, [contractKey]);
  // The looser key the three edit caches use — see editKeyFor. Declared from
  // `effectiveCard` (not `pickedCard`) so it matches what the writer reports
  // and what `entryLimitFor`/`premiumStopDollarFor` read on the send paths.

  // The recompute is only valid for the contract it was computed for. This
  // guards the 1–3 s window while navigating between two overridden contracts.
  const activePlanEntry = pickedCard ? plansBySymbol[pickedCard.symbol] : undefined;
  const planForThisContract = isOverride && activePlanEntry?.key === contractKey ? activePlanEntry.plan : null;
  // For an overridden contract the plan must be loaded before Entry/Exit are
  // trustworthy; ordering is gated on this so no order is ever placed on the
  // auto-pick's Entry Plan for a contract the user swapped.
  const planReady = !isOverride || !!planForThisContract;
  const activePlanError = pickedCard ? planErrors[pickedCard.symbol] : undefined;

  // Merge the recomputed Entry/Exit/RR into the overridden card once it arrives.
  const effectiveCard = pickedCard && planForThisContract ? mergePlan(pickedCard, planForThisContract) : pickedCard;

  // A8 (open_questions[64]). Publish the card this page SHOWS for the
  // @contextRail checklist, which cannot read this component's state and used
  // to grade the raw scan candidate -- the auto-pick -- beside a card showing
  // the Step-6 pick. `rrPending` while `effectiveCard.rrRatio` is still the
  // auto-pick's (override plan loading or failed). This page does not subscribe
  // to the store, so publishing on every render of an overridden card (whose
  // identity changes each render) re-renders the rail only, never this page.
  const rrIdentity = effectiveCard ? `${effectiveCard.symbol}|${effectiveCard.contract}` : '';
  const [rrStaleState, setRrStaleState] = useState<{ key: string; stale: boolean }>({ key: '', stale: false });
  const onRrStaleChange = useCallback((stale: boolean) => {
    setRrStaleState((prev) => prev.key === rrIdentity && prev.stale === stale ? prev : { key: rrIdentity, stale });
  }, [rrIdentity]);
  const rrStale = rrStaleState.key === rrIdentity && rrStaleState.stale;
  const setRailCard = useTradeCardUiStore((s) => s.setActiveCard);
  const { status: identityStatus, reason: identityNote } = identity.shown;
  useEffect(() => {
    setRailCard(effectiveCard ? {
      card: effectiveCard, rrPending: !planReady, rrStale,
      identity: { status: identityStatus, reason: identityNote },
    } : null);
  }, [effectiveCard, planReady, rrStale, identityStatus, identityNote, setRailCard]);
  // Cleared on unmount, so a later visit never shows the previous visit's
  // contract before its first publish.
  useEffect(() => () => setRailCard(null), [setRailCard]);

  /* DIRECT-SEND-STOP-GATE-2026-09-09. The two direct buttons' half of the
   * refusal `checkTradeRisk` already raises as `missing_invalidation` on the
   * basket path -- see the long note on `invalidationFor` for what it is for.
   *
   * Read through `invalidationFor`, NOT `effectiveCard.exit.invalidation`, and
   * that is the whole point of the gate rather than an implementation detail:
   * a stop the user has TYPED into the Invalidation field lives in
   * `invalidationBySymbol`, and typing one is the single gesture that fixes a
   * restored card. Gating on the card alone would refuse it forever, which is
   * exactly the defect C2 gave `checkTradeRisk` its `resolvedInvalidation`
   * parameter to avoid -- the same mistake, one screen along.
   *
   * `checkInvalidation` rather than a local `!= null`, so the direct paths and
   * the basket cannot disagree about what counts as a stop (it also refuses 0
   * and negatives). Null-safe on `effectiveCard` because the buttons render
   * inside its own guard but the send handlers do not. */
  const resolvedInvalidationForCard = effectiveCard ? invalidationFor(effectiveCard) : null;
  const stopMissing = !checkInvalidation(resolvedInvalidationForCard);
  const editKey = editKeyFor(effectiveCard);

  /* Phase G piece 5, build step 4 (§7.1). Same shape as `stopMissing` above,
   * one section along: `methodPickFor` is the same reader the card itself is
   * wired to (§6.2), so this cannot disagree with what the Final
   * Recommendation control shows as picked. Null-safe on `effectiveCard` for
   * the same reason `stopMissing` is — the buttons render inside its own
   * guard but the send handlers do not. */
  const resolvedMethodPickForCard = effectiveCard ? methodPickFor(effectiveCard) : null;
  const pickMissing = !checkMethodPick(resolvedMethodPickForCard);

  // The card actually handed to <TradeCard>, with any cached "Estimate" /
  // "Check structure" result for this contract spliced into exit.* — the same
  // fields TradeCard reads for its initial state and its contract-change reset,
  // so a Prev/Next round trip restores the Profit Targets rows (and the
  // T1/T2/T3 inputs) without re-firing a single request. The R:R-vs-structural-
  // stop column is NOT restored this way (round 5 audit, see the plan's notes):
  // it requires both the structural stop and the estimate independently
  // reconfirmed fresh in the SAME mount before it will compute, so a restored
  // pair shows '—' until the user's next Estimate click.
  // DELIBERATELY applied after mergePlan (which replaces `exit` wholesale and
  // would otherwise discard the splice) and DELIBERATELY not used anywhere else:
  // ordering, sizing and the order-send path all keep reading `effectiveCard`,
  // so nothing about what gets sent to a broker depends on this display-only
  // enrichment.
  //
  // On the memo's limits: for a NON-overridden card `effectiveCard` is a stable
  // reference, so this genuinely holds `cardForDisplay` stable. For an OVERRIDDEN
  // card `applyPickedContract` rebuilds the object every render, so both change
  // identity every render regardless — already true of `effectiveCard` today, and
  // safe because no effect inside TradeCard depends on `data`'s identity (the
  // reset effect keys on data.symbol/data.contract, and the only whole-`data`
  // dependencies there are useMemos that set no state). A new `data` reference
  // therefore costs a recompute and can never re-trigger the reset that would
  // wipe the values we just restored.
  const cardForDisplay = useMemo(
    () => withCachedEstimate(
      effectiveCard,
      contractKey ? estimatesByContract[contractKey] : undefined,
      contractKey ? structuralByContract[contractKey] : undefined,
      contractKey ? exitPlanByContract[contractKey] : undefined,
    ),
    [effectiveCard, contractKey, estimatesByContract, structuralByContract, exitPlanByContract],
  );

  // Every basket item, override-resolved and (if overridden) merged with its
  // recomputed plan. `basketPlansPending` gates the whole "Track basket" flow
  // so a tracked basket row can never be booked carrying an overridden contract
  // whose Entry/Exit/RR still describe the auto-pick — the exact bug this
  // recompute machinery exists to prevent. (Fix #5 / D6: the basket books
  // Portfolio rows only; it places no broker order.)
  // (resolveBasketCards is the same pure logic exercised directly in
  // lib/__tests__/tradeCardOverride.test.ts.)
  const { cards: basketCards, pending: basketPlansPending } = useMemo(
    () => resolveBasketCards(basket, cardIndex, pickedContracts, contractsBySymbol, plansBySymbol, exitPlanByContract),
    [basket, cardIndex, pickedContracts, contractsBySymbol, plansBySymbol, exitPlanByContract],
  );

  // Basket symbols (other than the active one, surfaced separately via
  // activePlanError) whose override plan failed outright — each needs its own
  // visible error + retry, or the basket stays silently stuck on "Computing…"
  // with no way to recover short of navigating to make that symbol active.
  const basketPlanErrors = basket
    .filter((sym) => sym !== pickedCard?.symbol && planErrors[sym])
    .map((sym) => ({ symbol: sym, error: planErrors[sym]! }));

  /** Force a re-fetch of a symbol's plan after a failure (Retry button). */
  function retryPlan(symbol: string) {
    delete requestedPlanKeysRef.current[symbol];
    setPlanErrors((prev) => { const next = { ...prev }; delete next[symbol]; return next; });
    setRecomputeTick((t) => t + 1);
  }

  // Live quote + recompute for the ACTIVE card, CHAINED in one effect rather
  // than two separate ones. Two independent effects both keyed on `contractKey`
  // — one setting liveQuote, one reading it to build the recompute premium —
  // raced: they run in the same commit and read each other's PRE-update state,
  // so the recompute fired using a stale liveQuote (from whatever contract was
  // previously viewed), and requestedPlanKeysRef (keyed only on contractKey,
  // not on which premium was used) then blocked the correct request from ever
  // firing once the real quote arrived — silently caching a plan computed with
  // the wrong premium, or (if the stale request lost a request race) getting
  // aborted and never retried. Chaining removes the race: the recompute is
  // fired directly off THIS fetch's own resolution, never off separately-read
  // liveQuote state.
  useEffect(() => {
    if (!contractKey || !pickedCard?.symbol || !liveQcd?.strike || !liveQcd.expiry || !liveQcd.right) {
      setLiveQuote(null);
      setFetchingQuote(false);   // an in-flight fetch from a PRIOR invocation is aborted below (or never started for this one) — don't leave "Fetching…" stuck on if this invocation never issues a request of its own.
      return;
    }
    const keyAtRequest = contractKey;
    const symbol = pickedCard.symbol;
    const isOverrideAtRequest = isOverride;

    // Gate BEFORE issuing any request — mirrors the basket effect's own
    // upfront ref check. `recomputeTick` is a dependency shared by every
    // basket symbol's Retry button, so this effect can tear down and re-run
    // for a reason that has nothing to do with the active symbol (retrying an
    // unrelated basket item). Without this gate, that unrelated bump would
    // spawn a fresh, redundant live-quote refetch here every time, and if
    // THAT redundant fetch/recompute later got torn down mid-flight by yet
    // another unrelated bump, its own (correctly-scoped) `settled` closure
    // would still match the same ref key and delete what was actually an
    // unrelated, already-completed claim — silently discarding/renumbering a
    // perfectly valid cached plan. Skipping outright when this exact contract
    // is already claimed (whether its own fetch already succeeded, or is
    // still legitimately in flight under a DIFFERENT invocation) means no
    // redundant invocation — and therefore no redundant settled/cleanup
    // interaction — is ever created in the first place.
    if (isOverrideAtRequest && requestedPlanKeysRef.current[symbol] === keyAtRequest) {
      return;
    }

    const controller = new AbortController();
    // Flips true the instant THIS invocation's own request settles (success,
    // failure, or a same-key dedup skip) — read only in cleanup below, via
    // closure, never via React state (whose read timing can't be trusted
    // relative to when cleanup runs for an unrelated reason).
    let settled = false;
    // Only a run that actually issues a request may supersede a pending
    // send-time probe -- hence below the claimed-plan early return above.
    const quoteGeneration = ++quoteRequestGenerationRef.current;
    setLiveQuote(null);
    setLiveStockPrice(null);
    setFetchingQuote(true);

    // Fetch the contract's own quote AND a fresh stock quote in parallel —
    // independent lookups, no reason to serialize them. Without the stock
    // fetch, recomputePlan below would silently use pickedCard.price (the
    // scan-time snapshot) even though the contract's premium/delta/spread are
    // live — the Exit Plan's stock-price side stays stale while its
    // option-price side doesn't.
    Promise.all([
      // #936 — a refused contract is never quoted.
      !canQuote ? Promise.resolve(null)
        : api.getContractQuote(pickedCard.symbol, liveQcd.strike, liveQcd.expiry, liveQcd.right as 'C' | 'P', controller.signal)
          .catch(() => null),   // silently ignore — scan-time mid used as fallback below
      api.getStockQuote(pickedCard.symbol, controller.signal)
        .catch(() => null),   // silently ignore — scan-time price used as fallback below
    ])
      .then(([q, sq]) => {
        if (!controller.signal.aborted) {
          // A send-time probe owns the quote display over an older card-open fetch.
          if (quoteGeneration === quoteRequestGenerationRef.current) {
            setLiveQuote(q ? { ...q, key: keyAtRequest } : null);
          }
          if (sq) setLiveStockPrice({ symbol, price: sq.price });
        }
        return [q, sq] as const;
      })
      .then(([q, sq]) => {
        if (controller.signal.aborted) { settled = true; return; }
        setFetchingQuote(false);
        if (!isOverrideAtRequest) { settled = true; return; }   // not overridden — no plan to recompute
        if (requestedPlanKeysRef.current[symbol] === keyAtRequest) { settled = true; return; }   // claimed by a concurrent invocation while this quote was in flight
        requestedPlanKeysRef.current[symbol] = keyAtRequest;

        api.recomputePlan({
          symbol,
          direction:   pickedCard.direction,
          stock_price: sq?.price ?? pickedCard.price,
          strike:      liveQcd.strike,
          dte:         liveQcd.dte,
          premium:     q?.price ?? liveQcd.mid,
          delta:       liveQcd.delta,
          spread:      q?.spread ?? liveQcd.spread!,
          quote_live:  q?.quoteLive ?? !pickedCard.noLiveQuote,
          // PIECE 3 — round-trip the stop this card already resolved. The
          // endpoint echoes it and builds the plan around it, so an override
          // changes the CONTRACT and nothing about where the stock stop sits.
          final_stop:  pickedCard.exit.finalStop ?? null,
          ...(pickedCard.exit.targetSource ? { target_stock_price: pickedCard.exit.target, target_source: pickedCard.exit.targetSource } : {}),
          ...rrOverridesForPlan(useScanStore.getState().scanResult, useScanStore.getState().scanOverrides),
          ...entryOverridesForPlan(useScanStore.getState().scanResult, useScanStore.getState().scanOverrides),
          ...horizonFieldsFrom(useScanStore.getState().context),
        }, controller.signal)
          .then((plan) => {
            settled = true;
            if (controller.signal.aborted) return;
            setPlansBySymbol((prev) => ({ ...prev, [symbol]: { key: keyAtRequest, plan } }));
            setPlanErrors((prev) => { const next = { ...prev }; delete next[symbol]; return next; });
          })
          .catch(() => {
            settled = true;
            if (controller.signal.aborted) return;
            setPlanErrors((prev) => ({ ...prev, [symbol]: 'Could not compute the plan for the selected contract. Ordering stays disabled until it succeeds.' }));
          });
      });

    return () => {
      controller.abort();
      // Release this invocation's claim ONLY if its own request never settled
      // (was still genuinely in flight when the abort hit). `recomputeTick` is
      // a dependency shared by every basket symbol's retry, so this effect can
      // tear down for a reason that has NOTHING to do with this symbol (e.g.
      // the user retried a different, failed basket item) — if we released the
      // claim unconditionally in that case, this symbol's successful plan
      // would still be cached in plansBySymbol, but the re-run below would
      // treat it as unclaimed and fire a redundant recomputePlan for it too,
      // and if THAT incidental call happened to fail, it would overwrite a
      // perfectly valid plan's status with a spurious error banner. Checking
      // `settled` keeps a genuinely-completed request's claim intact, so an
      // unrelated tick bump correctly no-ops for this symbol.
      if (!settled && requestedPlanKeysRef.current[symbol] === keyAtRequest) {
        delete requestedPlanKeysRef.current[symbol];
      }
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [contractKey, isOverride, canQuote, recomputeTick]);

  // Recompute Entry/Exit/RR/targets for every OVERRIDDEN BASKET item other than
  // the active symbol (which the effect above owns exclusively — see the `sym
  // === pickedCard?.symbol` skip below). Deliberately independent of liveQuote/
  // contractKey: basket items don't have their own live-quote fetch, so there's
  // no equivalent race here — each uses the picked contract's scan-time mid.
  useEffect(() => {
    const controller = new AbortController();
    // Per-claim `settled` flags (closure, not React state — see the
    // active-card effect's cleanup comment for why). `recomputeTick` is one
    // dependency shared by every basket symbol's Retry button, so retrying
    // symbol Y forces this whole effect to tear down and re-run even though
    // symbols X/Z's requests may have already succeeded — cleanup must only
    // release a claim that never actually settled, or X/Z would be silently
    // refetched (and, if that incidental refetch happened to fail, show a
    // false error banner for a contract that was already fine).
    const claimedThisInvocation: { symbol: string; key: string; settled: () => boolean }[] = [];
    for (const sym of basket) {
      if (sym === pickedCard?.symbol) continue;   // owned by the active-card effect above
      const resolved = resolvePickedCard(sym);
      if (!resolved?._userOverride || !resolved.contractDetails) continue;
      const key = contractKeyFor(resolved);
      if (!key || requestedPlanKeysRef.current[sym] === key) continue;
      requestedPlanKeysRef.current[sym] = key;
      let settled = false;
      claimedThisInvocation.push({ symbol: sym, key, settled: () => settled });
      const cd = resolved.contractDetails;
      api.recomputePlan({
        symbol: sym,
        direction: resolved.direction,
        stock_price: resolved.price,
        strike: cd.strike,
        dte: cd.dte,
        premium: cd.mid,
        delta: cd.delta,
        spread: cd.spread!,
        quote_live: !resolved.noLiveQuote,
        final_stop: resolved.exit.finalStop ?? null,
          ...(resolved.exit.targetSource ? { target_stock_price: resolved.exit.target, target_source: resolved.exit.targetSource } : {}),
        ...rrOverridesForPlan(useScanStore.getState().scanResult, useScanStore.getState().scanOverrides),
        ...entryOverridesForPlan(useScanStore.getState().scanResult, useScanStore.getState().scanOverrides),
        ...horizonFieldsFrom(useScanStore.getState().context),
      }, controller.signal)
        .then((plan) => {
          settled = true;
          if (controller.signal.aborted) return;
          setPlansBySymbol((prev) => ({ ...prev, [sym]: { key, plan } }));
          setPlanErrors((prev) => { const next = { ...prev }; delete next[sym]; return next; });
        })
        .catch(() => {
          settled = true;
          if (!controller.signal.aborted) {
            setPlanErrors((prev) => ({ ...prev, [sym]: 'Could not compute the plan for this basket contract.' }));
          }
        });
    }
    return () => {
      controller.abort();
      for (const { symbol, key, settled } of claimedThisInvocation) {
        if (!settled() && requestedPlanKeysRef.current[symbol] === key) {
          delete requestedPlanKeysRef.current[symbol];
        }
      }
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [basket, pickedContracts, contractsBySymbol, cardIndex, pickedCard?.symbol, recomputeTick]);

  /** The pipe-delimited option id the OCC converter and broker adapters expect.
   *  One definition, shared with the submission draft. */
  const toOptionSymbol = (card: TradeCardData): string => optionSymbolFor(card);

  /** The exit plan a position booked from `card` carries. ONE expression for
   *  the two paths that book from a single card -- `buildPaperPosition` and
   *  the auto-trade arm request (O4 step 6) -- so an armed trade and a sent
   *  trade cannot carry two different plans for one contract. */
  function exitPlanFor(card: TradeCardData): ExitPlan | null {
    const key = contractKeyFor(card);
    return key ? exitPlanByContract[key]?.plan ?? null : null;
  }

  /** #581 — every field a submission is built from, resolved by the SAME
   *  readers the send paths always used (`invalidationFor`, `entryLimitFor`,
   *  `premiumStopDollarFor`, `methodPickFor`, ...). The review's draft and both
   *  submissions are built from this one function, so they cannot resolve a
   *  field two ways. `buildPaperPosition` and `positionFromOrder` became
   *  `lib/submissionDraft.ts`'s builders, unchanged in output. */
  function submissionInputsFor(card: TradeCardData, contracts: number, livePrice: number | null): SubmissionInputs {
    return {
      card,
      contracts,
      livePrice,
      invalidation: invalidationFor(card),
      // See invalidationIsUserSetFor: a typed stop must not be re-anchored.
      invalidationIsUserSet: invalidationIsUserSetFor(card),
      entryLimit: entryLimitFor(card),
      premiumStopDollar: premiumStopDollarFor(card),
      structuralStop: structuralStopPriceFor(card),
      exitPlan: exitPlanFor(card),
      maxLossOverride: maxLossOverrideBySymbol[card.symbol] ?? null,
      pick: methodPickFor(card),
    };
  }
  const globalPremiumStopPct = useSettingsStore((s) => s.premiumStopPct);

  /* P1b-i (P1-CARD-SAVE-FIRST-SEND-TRIMMED-2026-09-25). Place Limit and Right
   * Now — Market are ONE flow. It SAVES the position first and only then
   * sends the order, at the quantity the save approved. The old order (send,
   * then save) left a live broker order untracked whenever the save was
   * refused -- P1a's 5-contract cap made that refusal routine.
   *
   * #583 (TC-REVIEW-08) splits it in two. `reviewDirectOrder` probes the quote,
   * builds the #581 draft, and asks the server what the save WOULD store
   * (#582 `previewPosition`, which writes nothing). The review shows that row
   * beside the CAPTURED broker request (`captureBrokerRequest`: the draft's
   * order at the server's quantity, plus `attempt_id`/`saved_rec_id`). Only
   * `confirmBrokerReview` writes: it saves the reviewed body with the reviewed
   * fingerprint (a changed resolution answers 412 and writes nothing), then
   * posts the captured object itself. Nothing rebuilds the request after the
   * review; a change to the card, quantity or broker makes it stale.
   *
   * Every branch that may leave a Portfolio row with no order behind it, or an
   * order whose status is unknown, pushes a persistent note
   * (`directSendNotesStore`) that outlives this card, and every message names
   * the contract: Prev/Next stay enabled during a send, so a result can land on
   * another candidate's screen. */
  async function reviewDirectOrder(orderType: 'LMT' | 'MKT') {
    const card = effectiveCard;
    if (!card || !selectedBroker || isBearishUnvalidated(card.direction)) return;
    if (!riskReady) return;
    // #936 — no quote, preview or order for a refused contract.
    if (!identityFor(card).actions.canPlace) return;
    // Fix #3 (review). An earnings veto refuses the ORDER, not just the button.
    // Audit round 1, F4: judged as of TODAY (the scan's distance aged by the
    // scan's age), the same reading as `earningsVeto` below. P0B B7: against
    // the scan's own window.
    if (earningsGateFor(card, scanResult?.timestamp, earningsWindow).veto) return;
    // DIRECT-SEND-STOP-GATE-2026-09-09. Belt and braces, and deliberately so:
    // `disabled` protects the button and this protects the ORDER -- anything
    // that reaches this function by another route inherits the refusal.
    // Exactly the shape SendToBrokerDialog.submit() uses beside its `disabled`.
    if (!checkInvalidation(invalidationFor(card))) return;
    // Phase G piece 5, build step 4 (§7.1). Same belt-and-braces shape.
    if (!checkMethodPick(methodPickFor(card))) return;
    // ROUND 10 finding 11 -- the notes are facts about ONE save, so clear them
    // per order.
    setOrderError(null); setSaveNotes([]); setBasketNotes([]); setBasketError(null);
    const broker = selectedBroker;
    // #591 — the same refusal the draft's `DirectRoute.blocked` shows: a
    // contract with no supplied expiry is refused here, before the quote probe,
    // the server preview, the save and the order. Never a made-up expiry.
    const blocked = directExpiryBlock(card) ?? directOrderBlock(orderType, broker);
    if (blocked) { setOrderError(blocked); return; }
    // A refresh of an open review for the same contract keeps its recId: nothing
    // was saved under it, and the saved-row identity stays stable to the send.
    const previous = brokerReview;
    setBrokerReview(null);
    const setPlacing = orderType === 'LMT' ? setLimitPlacing : setMarketPlacing;
    setPlacing(true);
    setPaperOrderId(null);
    setOrderOutcome(null);
    let label = card.contract;
    try {
      const keyAtSend = contractKeyFor(card);
      const selectionAtSend = selectionEpochRef.current;
      const cdAtSend = card.contractDetails;
      if (!keyAtSend || !cdAtSend) { setOrderError('No order was sent — contract details unavailable.'); return; }
      const quoteGeneration = ++quoteRequestGenerationRef.current;
      const quoteController = new AbortController();
      const quoteTimeout = setTimeout(() => quoteController.abort(), 8000);
      let freshQuote: Awaited<ReturnType<typeof api.getContractQuote>> | null;
      try {
        freshQuote = await api.getContractQuote(card.symbol, cdAtSend.strike, cdAtSend.expiry, cdAtSend.right, quoteController.signal).catch(() => null);
      } finally { clearTimeout(quoteTimeout); }
      // Navigation during the probe cancels this send; neither quote nor tick can cross contracts.
      if (currentContractKeyRef.current !== keyAtSend || selectionEpochRef.current !== selectionAtSend) return;
      if (quoteGeneration === quoteRequestGenerationRef.current) {
        setLiveQuote(freshQuote ? { ...freshQuote, key: keyAtSend } : null);
      }
      if (freshQuote?.quoteLive !== true && quoteConfirmationRef.current?.contractKey !== keyAtSend) {
        setOrderError('No order was sent — confirm the quote warning for this contract and click again.');
        return;
      }
      // Captured ONCE; never re-read from `effectiveCard`, which may be another
      // candidate by the time the broker answers.
      label = contractLabelFor(card);
      const brokerLabel = brokerLabelFor(broker);
      // Floored defensively: `?? 1` alone only catches null/undefined, not 0,
      // and the backend rejects quantity:0 with an opaque 422.
      const contracts = Math.max(1, orderContractsBySymbol[card.symbol] ?? 1);
      const livePrice = freshQuote?.price ?? null;
      // Every card-derived order argument is computed BEFORE anything is
      // written. #581 — the SAME draft builder the review renders, fed the
      // send-time quote; the saved position and the broker order are this draft's.
      const draft = buildSubmissionDraft(
        submissionInputsFor(card, contracts, livePrice),
        { broker, globalPremiumStopPct },
      );
      const route = draft.direct![orderType === 'LMT' ? 'limit' : 'market'];
      const recId = previous && previous.contractKey === keyAtSend ? previous.pos.recId : generateRecId();
      const pos = stampPosition(route.position, { entryDate: todayISO(), orderedAt: nowISOLocal(), recId });

      // The backend would 409 anyway; refusing locally means a SAVE-UNCONFIRMED
      // note can only ever point at a row THIS send created.
      if (usePortfolioStore.getState().positions.some((p) => p.contract === pos.contract)) {
        setOrderError(`${label}: No order was sent — a position for this contract is already tracked in Portfolio. Close or edit that one instead.`);
        return;
      }

      // Audit round 1, F1: the save carries the order it precedes, so the
      // server judges the D5 premium cap at what this order can PAY. The
      // preview resolves exactly the body the confirmation will POST.
      const reviewed = await previewPosition(pos, undefined, { orderType, limitPrice: route.order.limit_price });
      if (currentContractKeyRef.current !== keyAtSend || selectionEpochRef.current !== selectionAtSend) return;
      if (reviewed.kind === 'network') {
        setOrderError(`${label}: No order was sent — the server review could not be reached.`);
        return;
      }
      if (reviewed.kind === 'rejected') {
        // The create's own refusal, raised by the preview: nothing was written.
        const detail = reviewed.detail;
        setOrderError(/already exists/.test(detail)
          ? `${label}: No order was sent — a position for this contract is already tracked in Portfolio. Close or edit that one instead.`
          : `${label}: No order was sent — ${detail.replace(/\.$/, '')}.`);
        return;
      }
      const preview = reviewed.preview;
      setBrokerReview({
        orderType, contractKey: keyAtSend, label, broker, brokerLabel,
        account: settingsAccountFor(broker),
        contracts, livePrice,
        marketMid: freshQuote?.quoteLive === true ? freshQuote.price : null,
        globalPremiumStopPct,
        draft, pos, preview,
        request: captureBrokerRequest(route.order, preview.position.contracts ?? contracts, recId),
        changedSinceReview: null,
      });
    } catch (e) {
      // Pre-save work only: nothing was written, no order sent.
      setOrderError(`${label}: No order was sent — ${String(e)}`);
    } finally {
      setPlacing(false);
    }
  }

  /** #583 — the confirmation: save the reviewed body under the reviewed
   *  fingerprint, then post the captured request, unchanged. */
  async function confirmBrokerReview() {
    const review = brokerReview;
    const card = effectiveCard;
    if (!review || !card || limitPlacing || marketPlacing) return;
    // The button is disabled while stale; this protects the ORDER.
    if (brokerReviewStaleness(review).length > 0) return;
    if (!selectedBroker || isBearishUnvalidated(card.direction)) return;
    if (!identityFor(card).actions.canPlace) return;
    if (earningsGateFor(card, scanResult?.timestamp, earningsWindow).veto) return;
    if (!checkInvalidation(invalidationFor(card))) return;
    if (!checkMethodPick(methodPickFor(card))) return;
    // #591 — belt and braces beside the staleness check: no save without a
    // supplied expiry on the card being sent.
    const expiryBlocked = directExpiryBlock(card);
    if (expiryBlocked) { setOrderError(expiryBlocked); return; }
    const { orderType, label, brokerLabel, pos, contracts, request } = review;
    const recId = pos.recId;
    setOrderError(null); setSaveNotes([]); setBasketNotes([]); setBasketError(null);
    setPaperOrderId(null);
    setOrderOutcome(null);
    const setPlacing = orderType === 'LMT' ? setLimitPlacing : setMarketPlacing;
    setPlacing(true);
    try {
      if (usePortfolioStore.getState().positions.some((p) => p.contract === pos.contract)) {
        setBrokerReview(null);
        setOrderError(`${label}: No order was sent — a position for this contract is already tracked in Portfolio. Close or edit that one instead.`);
        return;
      }
      const saved = await persistPosition(pos, undefined, { orderType, limitPrice: request.limit_price }, review.preview.fingerprint);
      if (saved.reviewRequired) {
        // 412: the server's current resolution differs from the reviewed one.
        // NOTHING was saved and nothing is sent; the trader reviews the new
        // values (same recId, so the same saved-row identity) and confirms again.
        const next = saved.reviewRequired;
        const route = review.draft.direct![orderType === 'LMT' ? 'limit' : 'market'];
        if (currentContractKeyRef.current === review.contractKey) {
          setBrokerReview({
            ...review,
            preview: next,
            request: captureBrokerRequest(route.order, next.position.contracts ?? contracts, recId),
            changedSinceReview: changedSince(review.preview, next, pos, review.globalPremiumStopPct),
          });
        } else {
          setOrderError(`${label}: No order was sent — the server values changed since your review. Review it again.`);
        }
        return;
      }
      setBrokerReview(null);
      // Unconfirmed: offline; a bare gateway 5xx (no JSON detail, so the create
      // may still be running); or a 2xx whose body did not parse (the page
      // cannot know whether the server resized). No order is sent. The create
      // may still commit AFTER a delete lands, so the note is pushed whatever
      // the delete answers, and `applyPersistedPosition` is never called here
      // (its offline branch would re-POST).
      const bare5xx = !saved.ok && !saved.offline && /^HTTP 5\d\d$/.test(saved.detail ?? '');
      const unparsed2xx = saved.ok && saved.entryPrice == null;
      if (saved.offline || bare5xx || unparsed2xx) {
        setOrderError(unparsed2xx
          ? `${label}: Portfolio saved it but its reply could not be read, so NO order was sent.`
          : `${label}: Portfolio tracking could not be confirmed, so NO order was sent.`);
        addDirectNote({ recId, kind: 'save-unconfirmed', label, brokerLabel, orderId: null });
        dropLocal(recId);
        try { await removeTrackedRow(recId, false); } catch { /* best effort; the note stays */ }
        return;
      }
      if (!saved.ok) {
        // The server answered no. Every refusal is raised before the commit or
        // after a rollback, so nothing was written: no delete (on a 409 the
        // only matching row is the user's real one), no note.
        const detail = saved.detail ?? 'not saved';
        setOrderError(/already exists/.test(detail)
          ? `${label}: No order was sent — a position for this contract is already tracked in Portfolio. Close or edit that one instead.`
          : `${label}: No order was sent — ${detail.replace(/\.$/, '')}.`);
        return;
      }

      // Confirmed save. EVERYTHING from here sits in this try/catch: nothing
      // after the save may reach the outer catch, which would leave a saved row
      // with no note.
      const orderQty = saved.adjustedQty ?? contracts;
      const recorded = { quantity: orderQty, entryPrice: saved.entryPrice ?? null };
      // #583 — THE NORMALIZATION GATE. The captured request carries the
      // quantity the trader reviewed. A save at any other quantity is not what
      // was reviewed: no order is sent, the row (provably orderless) is
      // removed, and the trader reviews again.
      if (orderQty !== request.quantity) {
        const why = `${label}: NO order was sent — Portfolio saved ${orderQty} contract${orderQty === 1 ? '' : 's'} but ${request.quantity} ${request.quantity === 1 ? 'was' : 'were'} reviewed.`;
        try {
          await removeTrackedRow(recId, true);
          setOrderError(`${why} The saved row was removed; review the order again.`);
        } catch {
          setOrderError(why);
          addDirectNote({ recId, kind: 'not-removed', label, brokerLabel, orderId: null });
        }
        return;
      }
      const keepRow = (why: string, orderId: string | null) => {
        // Note FIRST, row second: a throw can never leave a row without its note.
        addDirectNote({ recId, kind: 'order-unknown', label, brokerLabel, orderId });
        const banner = `${label}: Order status UNKNOWN (${why}).`;
        setOrderError(banner);
        try {
          applyPersistedPosition(
            saved, { ...pos, contracts: orderQty }, addPosition,
            (q) => addSaveNote(`${label}: Portfolio sized it to ${q}; the order was requested for ${q}, status unknown.`),
            (r, why, kept) => addSaveNote(`${label}: ${droppedStopNote(r, why, kept)}`),
          );
        } catch (e) {
          setOrderError(`${banner} The local view failed to update: ${String(e)}`);
        }
      };
      try {
        let outcome: DirectOutcome;
        let facts: BrokerResponseFacts | null = null;
        try {
          // THE CAPTURED REQUEST, posted as reviewed: same object, same bytes.
          const res = await api.postOptionOrder(request);
          facts = responseFacts(res);
          outcome = classifyDirectFailure({ response: res });
        } catch (e) {
          outcome = classifyDirectFailure({ thrown: e });
        }
        const report = (verdict: DirectOrderOutcome['verdict'], row: DirectOrderOutcome['recorded']) =>
          setOrderOutcome({ label, brokerLabel, request, response: facts, verdict, recorded: row });

        if (outcome.verdict === 'delete') {
          // Provably never received by the broker: remove the saved row.
          try {
            await removeTrackedRow(recId, true);
            setOrderError(`${label}: Order NOT placed: ${outcome.why}. The tracked position was removed.`);
            report('delete', null);
          } catch {
            setOrderError(`${label}: Order NOT placed: ${outcome.why}.`);
            addDirectNote({ recId, kind: 'not-removed', label, brokerLabel, orderId: null });
            report('delete', recorded);
          }
          return;
        }
        if (outcome.verdict === 'keep') {
          keepRow(outcome.why, outcome.orderId);
          report('keep', recorded);
          return;
        }

        const orderId = outcome.orderId;
        try {
          applyPersistedPosition(
            saved,
            { ...pos, contracts: orderQty, sourceLabel: `${brokerLabel} — ${orderType === 'LMT' ? 'Limit' : 'Market'} (ID: ${orderId})` },
            addPosition,
            (q) => addSaveNote(`${label}: ${sizeNote(q)}`),
            (r, why, kept) => addSaveNote(`${label}: ${droppedStopNote(r, why, kept)}`),
          );
        } catch (e) {
          setOrderError(`${label}: Order placed (ID ${orderId}) but the local view failed to update: ${String(e)}`);
        }
        setPaperOrderId({ label, id: orderId });
        report('placed', recorded);
      } catch (e) {
        // Unreachable by design (every call above is guarded); if it is ever
        // reached, the order's fate is unknown and the row stays with a note.
        keepRow(String(e), null);
      }
    } catch (e) {
      // Only pre-save work reaches here: nothing was written, no order sent.
      setOrderError(`${label}: No order was sent — ${String(e)}`);
    } finally {
      setPlacing(false);
    }
  }

  /** #583 — the material fields that changed since the review was captured,
   *  judged by rebuilding the draft from the CURRENT card, quantity and broker
   *  with the review's captured quote (a later quote alone never invalidates
   *  or rebuilds it). Non-empty disables the send until a refresh. */
  function brokerReviewStaleness(review: BrokerReviewState): string[] {
    if (!effectiveCard || contractKeyFor(effectiveCard) !== review.contractKey) return ['contract'];
    if (selectedBroker !== review.broker) return ['broker'];
    // #936 — no draft is built from a refused contract.
    if (!identityFor(effectiveCard).actions.canPlace) return ['identity'];
    if (!planReady) return ['plan'];
    const current = buildSubmissionDraft(
      submissionInputsFor(effectiveCard, Math.max(1, orderContractsBySymbol[effectiveCard.symbol] ?? 1), review.livePrice),
      { broker: selectedBroker, globalPremiumStopPct },
    );
    return submissionDifferences(review.draft, current);
  }

  const placeLimitPaper = () => reviewDirectOrder('LMT');
  const placeMarketNow  = () => reviewDirectOrder('MKT');

  /** A note's Remove button (P1B1-MINIMAL-REMOVE-2026-09-25): confirm, then
   *  hard-DELETE exactly that note's rec_id -- never "the ${label} position". */
  async function removeNoteRow(note: DirectSendNote) {
    if (note.removing) return;
    if (!window.confirm(removeConfirmText(note))) return;
    const { patchNote, removeNote } = useDirectSendNotesStore.getState();
    patchNote(note.recId, { removing: true, status: null });
    try {
      // A 404 is final across all note kinds (including SAVE-UNCONFIRMED: Kenneth 2026-10-15 decision, #171).
      await removeTrackedRow(note.recId, true);
      removeNote(note.recId);
    } catch (e) {
      patchNote(note.recId, {
        removing: false,
        status: `Remove failed: ${whyOf(e)}. Try again.`,
      });
    }
  }

  /* The keyed reads. Anything that wants "the live quote for the card on
   * screen" goes through these; the raw state is never read directly, so a
   * quote left standing for a different contract can only ever be ignored. */
  const liveQuoteForCard = canQuote && liveQuote && liveQuote.key === contractKey ? liveQuote : null;
  const liveStockPriceForCard =
    liveStockPrice && liveStockPrice.symbol === effectiveCard?.symbol
      ? liveStockPrice.price
      : null;

  const marketBlocked = directOrderBlock('MKT', selectedBroker);

  /* #581 — the review's draft for the card on screen. Built by the same
   * builder, from the same resolved inputs, that Track basket (at the dialog's
   * seeded quantity) and the direct sends (with the send-time quote) submit.
   * Every distinct request gets a new generation; an async consumer captures
   * `activeSubmissionToken` and applies a response only while it is current. */
  const activeDraft = effectiveCard && planReady && identity.actions.canPlace
    ? buildSubmissionDraft(
      submissionInputsFor(effectiveCard, Math.max(1, orderContractsBySymbol[effectiveCard.symbol] ?? 1), liveQuoteForCard?.price ?? null),
      { broker: selectedBroker, globalPremiumStopPct },
    )
    : null;
  const draftGenerationRef = useRef<{ fingerprint: string | null; generation: number }>({ fingerprint: null, generation: 0 });
  if (activeDraft && draftGenerationRef.current.fingerprint !== activeDraft.fingerprint) {
    draftGenerationRef.current = { fingerprint: activeDraft.fingerprint, generation: draftGenerationRef.current.generation + 1 };
  }
  const activeSubmissionToken = activeDraft ? submissionToken(activeDraft, draftGenerationRef.current.generation) : null;

  // Fix #3 (review, High). The backend sets `earningsVeto` when earnings fall
  // inside the scan's reject window (and forces finalStatus REJECT).
  //
  // Audit round 1, F4 (Kenneth 2026-10-03): that flag is a scan-time snapshot
  // and the scan result is persisted, so a card reopened days later still
  // carried the scan day's distance. `earningsGateFor` ages `earningsDays` by
  // the scan's age in calendar days and re-judges it against the scan's own
  // window; a distance aged below zero reads as UNKNOWN (D4), not a veto.
  // F8: `armBlockedReason` also refuses the Arm for a single stock whose date
  // is unknown -- every fire of it would be refused. The rail reads the same
  // helper.
  // STOCKS-HORIZON-P0B B7: the window is the scan's own (`scanVetoDays`,
  // `scanHoldCautionDays`); the yellow zone also refuses the Arm.
  // EARNINGS-HOLD-TIERS: a per-symbol override opens Pin and Track on a red
  // card and nothing else -- the direct sends keep reading `earningsVeto`.
  const {
    gate: earningsGate, override: earningsOverride, holdWarning, actions: earningsActions,
  } = earningsFor(effectiveCard);
  const earningsVeto = earningsGate.veto;
  const bearishUnvalidated = isBearishUnvalidated(effectiveCard?.direction);

  const idx = symbols.indexOf(active);

  const goPrev = () => { if (idx > 0) setActive(symbols[idx - 1]!); };
  const goNext = () => { if (idx >= 0 && idx < symbols.length - 1) setActive(symbols[idx + 1]!); };

  const togglePin = () => {
    // Fix #3 (review). A vetoed card enters the basket only under an earnings
    // override (un-pinning is always fine).
    if ((!earningsActions.canPin || !identity.actions.canPin) && !basket.includes(active)) return;
    setBasket((b) => (b.includes(active) ? b.filter((s) => s !== active) : [...b, active]));
  };
  const removePin = (sym: string) => setBasket((b) => b.filter((s) => s !== sym));

  /* #582 — Track basket's request for one row at the dialog's one-off
   * quantity: the SAME draft builder the review renders. ROUND 10 finding 7 --
   * the LIVE mid, for the active symbol only; the rest legitimately fall back
   * to their scan mid. The dialog has the server review exactly this request. */
  const trackingDraftFor = (card: TradeCardData, contracts: number) => {
    const draft = buildSubmissionDraft(
      submissionInputsFor(card, contracts, card.symbol === effectiveCard?.symbol ? liveQuoteForCard?.price ?? null : null),
      { broker: null, globalPremiumStopPct },
    );
    // EARNINGS-HOLD-TIERS: the mark goes on exactly the rows that need the
    // override to be tracked. It is part of the fingerprint, so a change of
    // override is a new request and a new server review.
    const { gate, override } = earningsFor(card);
    if (gate.zone !== 'red' || !override) return draft;
    const earningsOverrideReason = override.reason.slice(0, 300);
    return {
      ...draft,
      fingerprint: `${draft.fingerprint}|earningsOverride:${earningsOverrideReason}`,
      tracking: { ...draft.tracking, earningsOverride: true, earningsOverrideReason },
    };
  };
  /* What the Track dialog says about each row's earnings, and whether the row
   * may be tracked at all. */
  const trackingEarningsNote = (card: TradeCardData): TrackingEarningsNote | null => {
    const { gate, override, holdWarning, actions } = earningsFor(card);
    if (!actions.canTrack) {
      return { tone: 'reject', blocked: true, text: `${gate.reason}. Confirm the earnings override on its card, or remove it from the basket.` };
    }
    if (gate.zone === 'red' && override) {
      return { tone: 'reject', blocked: false, text: `Earnings override confirmed: ${override.reason}. Saved with an earnings override mark.` };
    }
    return holdWarning ? { tone: 'caution', blocked: false, text: holdWarning } : null;
  };
  /* One canonical recId per symbol (recIdMap): a reviewed row keeps it from
   * review to confirmation and through any retry, so an ambiguous save is
   * resolved by recId, never by its contract alone. */
  const trackingStampsFor = (symbol: string) => ({
    entryDate: todayISO(), orderedAt: nowISOLocal(), recId: recIdMap[symbol] ?? generateRecId(),
  });

  const handleSubmit = async (orders: ReviewedTrackingOrder[], _riskOverridden: boolean): Promise<TrackingSubmitResult> => {
    usePortfolioStore.getState().clearSyncError();
    // Same reason as the two order paths: this submit's outcome, not the last
    // one's. Basket notes are symbol-qualified because several land at once.
    //
    // ALL of them, matching placeDirectOrder. Clearing only
    // the notes left the red banner standing: a basket that partly failed
    // set its banner, and a second basket that fully succeeded then rendered
    // "Some orders were not saved" over a submit in which everything was.
    // `orderError` too: a direct path's error is about an earlier send, not
    // this one (A8b split the basket's banner into `basketError`).
    // NOT `paperOrderId` (P1b-i): the basket never sets it, so clearing it here
    // only erased a direct send's still-true confirmation. NOT the direct-send
    // notes either: they outlive every send until their row is removed.
    setSaveNotes([]);
    setBasketNotes([]);
    setBasketError(null);
    setOrderError(null);
    let saved = 0, queued = 0;
    const failures: string[] = [];
    const adjusted: string[] = [];
    // #582 — rows left in the basket: review-required (nothing saved; the
    // dialog shows the new server values) or whose request changed since review.
    const reviewRequired: Record<string, TrackingPreview> = {};
    const remaining: string[] = [];

    for (const o of orders) {
      // EARNINGS-HOLD-TIERS: a row pinned under an override is saved only
      // while that override is still active. The dialog's button is disabled
      // for it; this protects the SAVE.
      const rowIdentity = identityFor(o.card);
      if (!rowIdentity.actions.canTrack) {
        failures.push(`${o.card.symbol}: ${rowIdentity.blockReason}`);
        continue;
      }
      if (!earningsFor(o.card).actions.canTrack) {
        failures.push(`${o.card.symbol}: earnings override not confirmed`);
        continue;
      }
      // #582 — the request the SERVER REVIEWED (the #581 draft at this row's
      // basket quantity, stamped with this symbol's canonical recId), posted
      // unchanged with the reviewed fingerprint. Its `scanStockPrice` (ROUND 10
      // finding 2) and raw invalidation flag (finding 6) are the draft's.
      // A request that no longer matches the current draft is not sent: the
      // dialog re-reviews it.
      if (trackingDraftFor(o.card, o.contracts).fingerprint !== o.draftFingerprint) {
        remaining.push(o.card.symbol);
        continue;
      }
      const recId = o.request.recId;
      const res = await addPosition(o.request, { review: { fingerprint: o.preview.fingerprint, preview: o.preview } });

      if (res.status === 'review_required') {
        // Nothing was saved. Earlier rows may have changed its capacity, or the
        // quote moved: the trader reviews the new values before anything saves.
        if (res.preview) reviewRequired[o.card.symbol] = res.preview;
        remaining.push(o.card.symbol);
        continue;
      }
      if (res.status === 'rejected') {
        // Backend refused it and the optimistic row was dropped — a real failure.
        failures.push(`${o.card.symbol}: ${res.detail ?? 'not saved'}`);
        continue;
      }
      // ROUND 9 — the basket path could not report a dropped premium stop at
      // all: `addPosition`'s result carried no premium-stop outcome, so the
      // only two paths that told the user were placeLimitPaper and
      // placeMarketNow. Same fallback, same silence, one of four create paths
      // away. Symbol-qualified because a basket submits several at once.
      if (res.premiumStopDropReason != null) {
        const note = `${o.card.symbol}: ${droppedStopNote(res.premiumStopDropped ?? null, res.premiumStopDropReason, res.premiumStopKeptPct)}`;
        setBasketNotes((prev) => (prev.includes(note) ? prev : [...prev, note]));
      }
      if (res.status === 'pending') {
        // Optimistically added but not yet confirmed by the backend. Don't count it
        // toward the daily cap or write an APPROVE audit entry until it lands — a
        // premature APPROVE that a later retry rejects would be a false audit trail.
        queued++;
        continue;
      }
      // status === 'ok' — confirmed saved by the backend.
      incrementDaily();
      saved++;
      if (res.savedDiffers && res.savedDiffers.length > 0) {
        // Resolved by recId after an ambiguous answer: the saved row is this
        // row's own, but it was saved with values other than the ones just
        // reviewed (an earlier confirmation of the same recId). Adopted as saved.
        const note = `${o.card.symbol}: already saved under this row's id with different values (${res.savedDiffers.join(', ')}) — the Portfolio shows the saved row.`;
        setBasketNotes((prev) => (prev.includes(note) ? prev : [...prev, note]));
      }
      if (res.adjustedQty != null) {
        adjusted.push(`${o.card.symbol}: ${res.adjustedQty} contract${res.adjustedQty === 1 ? '' : 's'}`);
      }
      logAudit('APPROVE', recId, {
        symbol: o.card.symbol,
        contract: o.card.contract,
        contracts: o.contracts,
      });
    }
    // Saved, queued and hard-failed rows leave the basket; the rest stay for
    // re-review in the still-open dialog.
    setBasket(remaining);
    if (remaining.length === 0) setDialogOpen(false);

    // Toast covers placed orders (saved or queued-for-retry); the red error banner
    // covers hard rejections. They describe DIFFERENT orders, so both may show for
    // a mixed basket — but a network-only submit shows just the toast (no
    // contradictory red banner) with the queued count reported distinctly.
    if (saved + queued > 0) {
      setToast({ saved, queued, adjusted });
      window.setTimeout(() => setToast(null), 6000);
    }
    if (failures.length) {
      setBasketError(`Some orders were not saved — ${failures.join('; ')}`);
    }
    return { reviewRequired };
  };

  const basketEmpty = basket.length === 0;
  const sendLabel = basketEmpty ? 'Track basket' : `Track basket (${basket.length})`;

  // #608 — the page's broker execution and auto-trade, handed to the
  // TradeCard as its `destinations` so they sit inside the one grouped
  // decision section with the method/target choice and the card's own
  // Track basket / Export actions. Page-owned, exactly as before: the same
  // handlers, guards, notices and state. While a selected contract's plan is
  // still being prepared no TradeCard is mounted, so the same panel renders
  // on its own below the card column instead (its notices must not vanish).
  // The live-quote notices moved in from the card column: the no-live-quote
  // confirmation gates these sends, so it belongs beside them.
  const executionActions = effectiveCard ? <>
      <BrokerPicker selected={selectedBroker} onChange={setSelectedBroker} />
      {selectedBroker && (
          <div className={paperStyles.paperButtons}>
            <button
              type="button"
              className={paperStyles.paperBtnLimit}
              onClick={placeLimitPaper}
              disabled={!identity.actions.canPlace || !riskReady || limitPlacing || marketPlacing || !planReady || stopMissing || pickMissing || earningsVeto || bearishUnvalidated}
              title={
                !identity.actions.canPlace ? identity.blockReason!
                : bearishUnvalidated ? BEARISH_UNVALIDATED_MESSAGE
                : !riskReady ? RISK_UNAVAILABLE_MESSAGE
                : earningsVeto ? EARNINGS_VETO_MESSAGE
                : stopMissing ? MISSING_INVALIDATION_TITLE
                : pickMissing ? MISSING_METHOD_PICK_TITLE
                : undefined
              }
            >
              {limitPlacing ? 'Placing…' : planReady && identity.actions.canPlace ? `Place Limit @ $${entryLimitFor(effectiveCard).toFixed(2)}` : 'Place Limit'}
            </button>
            <button
              type="button"
              className={paperStyles.paperBtnMarket}
              onClick={placeMarketNow}
              disabled={!identity.actions.canPlace || !riskReady || limitPlacing || marketPlacing || !planReady || stopMissing || pickMissing || earningsVeto || bearishUnvalidated || marketBlocked != null}
              title={
                // Identity, direction and broker refusals cannot be cured by filling a field.
                !identity.actions.canPlace ? identity.blockReason!
                : bearishUnvalidated ? BEARISH_UNVALIDATED_MESSAGE
                : marketBlocked != null ? marketBlocked
                : !riskReady ? RISK_UNAVAILABLE_MESSAGE
                : earningsVeto ? EARNINGS_VETO_MESSAGE
                : stopMissing ? MISSING_INVALIDATION_TITLE
                : pickMissing ? MISSING_METHOD_PICK_TITLE
                : undefined
              }
            >
              {marketPlacing ? 'Placing…' : 'Right Now — Market'}
            </button>
          </div>
      )}
      {selectedBroker && holdWarning && <Text size={11} tone="caution">{holdWarning}</Text>}
  </> : null;

  /* EARNINGS-HOLD-TIERS -- the reason line under the card's Final Status, and
   * on a red card the override control. */
  const earningsNote = effectiveCard && earningsGate.zone !== 'none' ? (
    <div className={paperStyles.earningsNote} data-earnings-zone={earningsGate.zone}>
      <Text size={12} weight={500} tone={earningsVeto ? 'reject' : 'caution'}>
        {`${earningsVeto ? 'REJECT' : 'CAUTION'} — ${earningsGate.reason}`}
      </Text>
      {earningsVeto && (earningsOverride ? (
        <Text size={11} tone="caution">
          {`Earnings override confirmed for ${effectiveCard.symbol} — Pin to basket and Track basket are open until the next scan. Sending and auto-trade stay blocked.`}
        </Text>
      ) : (
        <>
          <button
            type="button"
            className={paperStyles.earningsOverrideBtn}
            onClick={() => {
              if (scanResult?.timestamp) {
                useEarningsOverrideStore.getState().confirm(effectiveCard.symbol, earningsGate.reason!, scanResult.timestamp);
              }
            }}
            disabled={!scanResult?.timestamp}
          >
            {`Confirm earnings override: ${earningsGate.reason}`}
          </button>
          <Text size={11} tone="secondary">
            {`Opens Pin to basket and Track basket for ${effectiveCard.symbol} only. Sending and auto-trade stay blocked.`}
          </Text>
        </>
      ))}
    </div>
  ) : null;

  const executionPanel = effectiveCard ? (
    <div className={paperStyles.paperSection} role="group" aria-label="Broker execution and auto-trade">
      {activeDraft && <SubmissionReviewWarnings draft={activeDraft} /> }
      {fetchingQuote && (
        <Text size={12} tone="secondary">Fetching live price…</Text>
      )}
      {identity.actions.canPlace && quoteWarning(liveQuoteForCard) && (
        <div role="status">
          <Text size={12} tone="caution">{quoteWarning(liveQuoteForCard)}</Text>
          <label><input type="checkbox" aria-label="Confirm sending without a live quote" checked={!!contractKey && quoteConfirmation?.contractKey === contractKey} onChange={(e) => updateQuoteConfirmation(e.target.checked && contractKey ? { contractKey } : null)} /> I understand this contract has no confirmed live quote and want to send anyway.</label>
        </div>
      )}
      {liveQuoteForCard?.quoteLive === true && !fetchingQuote && (
        <Text size={12} tone="secondary">Live mid: ${liveQuoteForCard.price.toFixed(2)}</Text>
      )}
      {liveStockPriceForCard != null && !fetchingQuote && (
        <Text size={12} tone="secondary">Live stock: ${liveStockPriceForCard.toFixed(2)}</Text>
      )}
      {isOverride && !planReady && <div className={paperStyles.executionActions}>{executionActions}</div>}
      {selectedBroker && (
        <>
          {/* #583 — the destination-specific review. Nothing is saved or
            * sent until its final action, which posts the request shown. */}
          {brokerReview && (() => {
            const review = brokerReview;
            const qtyDiff = differenceFor(review.preview, 'qty');
            return (
              <BrokerOrderReview
                data={{
                  label: review.label,
                  expiry: review.pos.expiry || null,
                  brokerLabel: review.brokerLabel,
                  account: review.account,
                  request: review.request,
                  requestedQuantity: review.contracts,
                  quantityNote: qtyDiff ? reasonText(qtyDiff.reason) : null,
                  marketMid: review.marketMid,
                  savedEntry: review.preview.position.entryPrice,
                  lines: reviewLines(review.pos, review.preview, review.globalPremiumStopPct),
                  changedSinceReview: review.changedSinceReview,
                }}
                stale={brokerReviewStaleness(review)}
                busy={limitPlacing || marketPlacing}
                onConfirm={() => { void confirmBrokerReview(); }}
                onCancel={() => setBrokerReview(null)}
                onRefresh={() => { void reviewDirectOrder(review.orderType); }}
              />
            );
          })()}
          {/* Fix #3 (review). Said, not merely disabled; independent of the
            * stop / pick refusals below for the same reason they are
            * independent of each other. */}
          {identity.blockReason && (
            <Text size={11} tone="reject">{identity.blockReason}</Text>
          )}
          {bearishUnvalidated && (
            <Text size={11} tone="reject">{BEARISH_UNVALIDATED_MESSAGE}</Text>
          )}
          {earningsVeto && (
            <Text size={11} tone="reject">
              {EARNINGS_VETO_MESSAGE}
            </Text>
          )}
          {/* Audit round 1, F8. AutoTradeArm prints no sentence of its own
            * (title only -- see its armBlockedReason NOTE), so the
            * unknown-earnings refusal is said here, beside the veto's.
            * Manual sends stay enabled: D4 caps the card at CAUTION, it
            * does not veto it. */}
          {!earningsVeto && earningsGate.armBlockedReason && (
            <Text size={11} tone="caution">
              {earningsGate.armBlockedReason}
            </Text>
          )}
          {!riskReady && (
            <Text size={11} tone="caution">
              {RISK_UNAVAILABLE_MESSAGE}
            </Text>
          )}
          {!planReady && (
            <Text size={11} tone="caution">
              Recomputing the plan for your selected contract — ordering enabled once it&apos;s ready.
            </Text>
          )}
          {/* Said, not merely disabled. A greyed button with no reason
            * beside it reads as a bug; the `title` above is a tooltip and
            * a tooltip is not a disclosure. Rendered independently of
            * `!planReady` rather than as its `else`, because the two are
            * unrelated conditions and can hold at once -- an overridden
            * contract still recomputing on a restored candidate -- and
            * suppressing this one behind the other would hide the only
            * refusal the user can actually act on. */}
          {stopMissing && (
            <Text size={11} tone="reject">
              {MISSING_INVALIDATION_MESSAGE}
            </Text>
          )}
          {/* Phase G piece 5, build step 4 (§7.1). Independent of
            * `stopMissing` above for the same reason that one is
            * independent of `!planReady` — a card can be missing both a
            * stop and a pick at once, and suppressing this behind the
            * other would hide a refusal the user can act on right now. */}
          {pickMissing && (
            <Text size={11} tone="reject">
              {MISSING_METHOD_PICK_MESSAGE}
            </Text>
          )}
          {paperOrderId && <Text size={12} tone="pass">{paperOrderId.label}: Order placed — ID: {paperOrderId.id}</Text>}
          {orderOutcome && <BrokerOrderOutcome outcome={orderOutcome} />}
          {/* Task 10c (Kenneth, 2026-10-03): rendered on a vetoed card too.
            * Hiding it also hid Disarm for a strategy already armed; the
            * veto now refuses Arm / Fire now inside the component, and the
            * sentence is the one printed above. */}
          {planReady && (
            <details className={disclosure.disclosureRow} open={armed || autoMode !== 'manual' ? true : undefined} data-execution-details>
              <summary>Execution requirements, tracking &amp; auto-trade{armed ? ' · Armed' : ''}</summary>
            <AutoTradeArm
              // #936 — Arm only: Fire now and Disarm of an already-armed
              // strategy are not touched (decision 3).
              identityBlockedReason={identity.actions.canArm ? null : identity.blockReason}
              armBlockedReason={bearishUnvalidated ? BEARISH_UNVALIDATED_MESSAGE : earningsGate.armBlockedReason}
              // The same live quote TradeCard gets as `liveMid` and the
              // page prints as "Live mid" -- it was in scope here all
              // along and simply never handed down, leaving the arm path
              // (and the daily-loss gate behind it) on the scan-time mid.
              liveMid={liveQuoteForCard?.price ?? null}
              card={effectiveCard}
              broker={selectedBroker}
              contracts={orderContractsBySymbol[effectiveCard.symbol] ?? 1}
              // Piece 4 — the same resolution both send paths use, so a
              // trade that is armed and a trade that is sent cannot end up
              // at two different premium stops.
              premiumStopDollar={premiumStopDollarFor(effectiveCard)}
              // Same resolution as every other send path, for the same
              // reason: an armed trade and a sent trade must not go out at
              // two different limit prices.
              entryLimit={entryLimitFor(effectiveCard)}
              // DIRECT-SEND-STOP-GATE-2026-09-09, and since O4 step 6 also
              // the booked stop: AutoTradeArm gates on this value AND posts
              // it as `stop`, so the fired trade is booked at the level
              // the card shows. The same resolution `stopMissing` is
              // derived from, passed rather than recomputed, so Arm and
              // the two direct buttons cannot refuse on two different
              // readings of one field.
              resolvedInvalidation={resolvedInvalidationForCard}
              // O4 step 6 -- the booking fields, each resolved by the SAME
              // expression `buildPaperPosition` uses for this card, so an
              // armed trade books what Place Limit would have stored.
              // `optionSymbol` is the booked `contract` (a unique column)
              // and what the broker receives; `stopIsUserSet` tells the
              // booking not to re-anchor a typed stop. Both are required
              // props for that reason.
              optionSymbol={toOptionSymbol(effectiveCard)}
              stopIsUserSet={invalidationIsUserSetFor(effectiveCard)}
              structuralStop={structuralStopPriceFor(effectiveCard)}
              exitPlan={exitPlanFor(effectiveCard)}
              maxLossOverride={maxLossOverrideBySymbol[effectiveCard.symbol] ?? null}
              // Phase G piece 5, build step 4 (§7.1). The same resolution
              // `pickMissing` is derived from, passed rather than
              // recomputed, so Arm and the two direct buttons cannot
              // refuse on two different readings of one field.
              methodPick={resolvedMethodPickForCard}
            />
            </details>
          )}
        </>
      )}
      {/* OUTSIDE the `selectedBroker` gate, deliberately.
        *
        * ROUND 12 finding 2 -- the lines below are the ONLY channel for
        * two things the basket path produces: the "premium stop could not
        * be applied" disclosure (`droppedStopNote`, written by
        * `handleSubmit` for every order the backend re-anchored) and the
        * hard-rejection banner (`basketError` since A8b; `orderError`
        * before it, on a failed save). The
        * basket reaches `handleSubmit` through TradeCard's Send button,
        * which never touches BrokerPicker -- so a user who pins a basket
        * and sends it without selecting a paper broker got neither
        * message. A required disclosure that renders only when an
        * unrelated control happens to be set is a disclosure that does not
        * exist.
        *
        * `paperOrderId` stays inside the gate above: only the two direct
        * paths set it, and both require a selected broker. */}
      {saveNotes.map((n) => (
        <Text key={n} size={12} tone="caution">{n}</Text>
      ))}
      {basketNotes.map((n) => (
        <Text key={`basket:${n}`} size={12} tone="caution">{n}</Text>
      ))}
      {basketError && <Text size={12} tone="reject">{basketError}</Text>}
      {orderError && <Text size={12} tone="reject">{orderError}</Text>}
      {/* P1b-i -- the direct sends' persistent notes. Outside the broker
        * gate like the lines above; each Remove acts on its own rec_id. */}
      {directNotes.map((n) => (
        <div key={`direct:${n.recId}`} className={paperStyles.directNote}>
          <Text size={12} tone="reject">{directSendNoteText(n)}</Text>
          <button
            type="button"
            className={paperStyles.directNoteRemove}
            onClick={() => { void removeNoteRow(n); }}
            disabled={n.removing}
          >
            {`Remove (${n.label})`}
          </button>
          {n.status && <Text size={11} tone="caution">{n.status}</Text>}
        </div>
      ))}
    </div>
  ) : null;

  return (
    <div className={`${styles.main} ${paperStyles.presentationPage}`}>
      <div className={styles.stepHeader}>
        <Text size={11} tone="secondary" weight={500}>STEP 7 OF 7</Text>
        <Title as="h1" size={24}>Trade Card</Title>
        {/* #610 G2/G13 — the card's shared disclosure row, default closed. */}
        <details className={`${paperStyles.pageExplanation} ${disclosure.disclosureRow}`}>
          <summary>How this page works</summary>
        <Text size={13} tone="secondary">
          Cycle candidates with Prev / Next. Pin multiple to the basket to track them in the Portfolio. Pinning
          only selects a candidate — it freezes no values. Track basket shows each row&apos;s server-resolved values for
          review before anything is saved. Tracking places no broker order, and a tracked row reserves its contract
          and symbol: to trade one, send it from its card instead of tracking it, or close the tracked row first.
        </Text>
        </details>
      </div>

      {effectiveCard && <MarketSentiment s={effectiveCard.sentiment} compact />}
      {/* #577 — Fundamental Health directly beneath Market Sentiment, once.
          It keeps the lifetime it had inside the TradeCard: mounted exactly
          when the card is (not while a selected contract's plan is still
          being prepared), fed from the same card object the TradeCard gets. */}
      {effectiveCard && !(isOverride && !planReady) && (
        <FundamentalHealthCard f={(cardForDisplay ?? effectiveCard).fundamentals} compact />
      )}

      <CandidateNav
        symbols={symbols}
        activeSymbol={active}
        basket={basket}
        onPrev={goPrev}
        onNext={goNext}
        onSelect={setActive}
        onTogglePin={togglePin}
        onRemovePin={removePin}
        pinDisabled={!earningsActions.canPin || !identity.actions.canPin}
        pinDisabledReason={identity.blockReason ?? EARNINGS_VETO_MESSAGE}
        pinNote={identity.actions.canPin ? undefined
          : identity.scan.primary.status === 'unverified' ? 'Unverified contract — cannot be pinned'
          : 'Blocked contract — cannot be pinned'}
      />

      {cards.length === 0 && (
        <Text size={13} tone="dim">Run a scan to generate trade cards.</Text>
      )}

      <div className={paperStyles.presentationLayout}>
        <div className={paperStyles.cardColumn}>
      {effectiveCard && (
        <>
          {effectiveCard._userOverride && (
            <StatusBadge status="PENDING" label="User-selected" tooltip="Manually pinned as the active trade card — not a scoring verdict." />
          )}
          {/* For an overridden contract, don't render the card until its plan is
              recomputed — otherwise the Exit Plan / R-R would briefly show the
              auto-pick's numbers next to the selected contract. */}
          {isOverride && !planReady ? (
            <div aria-busy={!activePlanError}>
              {activePlanError ? (
                <>
                  <Text size={12} tone="reject">{activePlanError}</Text>
                  <button
                    type="button"
                    className={paperStyles.paperBtnMarket}
                    onClick={() => retryPlan(effectiveCard.symbol)}
                  >
                    Retry
                  </button>
                </>
              ) : (
                <Text size={12} tone="secondary">Preparing the plan for your selected contract…</Text>
              )}
            </div>
          ) : (
            <TradeCard
              showMarketSentiment={false}
              earningsZone={earningsGate.zone}
              earningsReason={earningsGate.reason}
              finalStatusNote={earningsNote}
              showFundamentalHealth={false}
              onRrStaleChange={onRrStaleChange}
              data={cardForDisplay ?? effectiveCard}
              recId={recIdMap[effectiveCard.symbol]}
              contractBlockedReason={identity.actions.canQuote ? null : identity.shown.reason}
              identity={identity}
              onSendToBroker={() => identity.actions.canTrack && !basketEmpty && !basketPlansPending && setDialogOpen(true)}
              sendLabel={sendLabel}
              sendDisabled={!identity.actions.canTrack || basketEmpty || basketPlansPending || !riskReady}
              sendBlockedReason={identity.actions.canTrack ? null : identity.blockReason}
              contracts={orderContractsBySymbol[effectiveCard.symbol] ?? 1}
              // `editKeyFor(effectiveCard)`, not the strict `contractKey`:
              // the readers key off the effective card too, and a null key
              // used to drop the edit entirely (see editKeyFor).
              onEditsChange={(overlay, meta) => handleEditsChange(effectiveCard.symbol, editKeyFor(effectiveCard), overlay, meta)}
              // Piece 4 — round-tripped like `contracts` above. The card's
              // reset on a contract change does not call `onEditsChange`, so
              // without this the field fell back to its seed while this cache
              // kept the user's edit, and the two send paths posted a number
              // the card was no longer showing.
              // `editKeyFor`, matching the writer and both send-path readers.
              // Keyed off the strict `contractKey` these restored nothing on a
              // card whose contractDetails lack a strike/expiry/right, which is
              // exactly the card whose edits used to be dropped entirely.
              initialPremiumStop={editKey ? premiumStopByContract[editKey] ?? null : null}
              // These two round-trip for the same reason the premium stop does:
              // the card's reset on a candidate change would otherwise put the
              // seed back on screen while these caches kept the edit, so the
              // card showed $2.50 / $140.00 while the order went out at $2.71
              // with a stop of 132.
              initialEntryLimit={editKey ? entryLimitByContract[editKey] ?? null : null}
              initialInvalidation={invalidationBySymbol[effectiveCard.symbol] ?? null}
              // Anchors for the three fields' bounds. `data.price` and
              // `contractDetails.mid` come off a scanResult that scanStore
              // persists, so after a reload they can be days old; these two are
              // the same numbers the "Live stock:" / "Live mid:" lines below
              // are rendered from.
              liveStockPrice={liveStockPriceForCard}
              liveMid={liveQuoteForCard?.price ?? null}
              resetKey={scanEpoch}
              onStructuralStopChange={(stop, stockPrice) => handleStructuralStopChange(contractKey, stop, stockPrice)}
              onFirstPassageChange={(estimate, context) => handleFirstPassageChange(contractKey, estimate, context)}
              onExitPlanChange={(plan) => handleExitPlanChange(contractKey, plan)}
              initialMaxLossOverride={maxLossOverrideBySymbol[effectiveCard.symbol] ?? null}
              onMaxLossOverrideChange={(v) => handleMaxLossOverrideChange(effectiveCard.symbol, v)}
              initialMethodPick={methodPickFor(effectiveCard)}
              onMethodPickChange={(pick) => handleMethodPickChange(effectiveCard, pick)}
              submissionReview={activeDraft && activeSubmissionToken
                ? <SubmissionReview draft={activeDraft} generation={activeSubmissionToken.generation} />
                : undefined}
              executionActions={executionActions}
              destinations={executionPanel}
            />
          )}
          {!basketEmpty && basketPlansPending && basketPlanErrors.length === 0 && (
            <Text size={11} tone="caution">
              Computing the plan for an overridden contract in your basket — Track basket enables once it&apos;s ready.
            </Text>
          )}
          {basketPlanErrors.map(({ symbol, error }) => (
            <div key={symbol} style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
              <Text size={11} tone="reject">{symbol}: {error}</Text>
              <button type="button" className={paperStyles.paperBtnMarket} onClick={() => retryPlan(symbol)}>
                Retry {symbol}
              </button>
            </div>
          ))}
        </>
      )}

        </div>

      {/* The execution panel stands alone only while no TradeCard is mounted
          (a selected contract's plan is still being prepared); otherwise it
          is inside the card's decision section (#608). */}
      {effectiveCard && isOverride && !planReady && executionPanel}

      </div>

      {dialogOpen && (
        <SendToBrokerDialog
          cards={basketCards}
          quoteWarningsByContract={Object.fromEntries(basketCards.map((c) => {
            const key = contractKeyFor(c);
            return [key ?? c.contract, quoteWarning(key === contractKey ? liveQuoteForCard : null)];
          }))}
          contractsBySymbol={orderContractsBySymbol}
          overridesBySymbol={maxLossOverrideBySymbol}
          invalidationBySymbol={Object.fromEntries(
            basketCards.map((c) => [c.symbol, invalidationFor(c)]),
          )}
          methodPickBySymbol={Object.fromEntries(
            basketCards.map((c) => [c.symbol, methodPickFor(c)]),
          )}
          trackingDraftFor={trackingDraftFor}
          earningsNotesBySymbol={Object.fromEntries(basketCards.map((c) => [c.symbol, trackingEarningsNote(c)]))}
          identityBlockedBySymbol={Object.fromEntries(basketCards.map((c) => {
            const gate = identityFor(c);
            return [c.symbol, gate.actions.canTrack ? null : gate.blockReason];
          }))}
          stampsFor={trackingStampsFor}
          globalPremiumStopPct={globalPremiumStopPct}
          onClose={() => setDialogOpen(false)}
          onSubmit={handleSubmit}
        />
      )}

      {toast && (
        <div className={toastStyles.toast} role="status" aria-live="polite">
          <div>
            <Text size={13} weight={500}>{toast.saved + toast.queued} added to Portfolio</Text>
            <Text size={11} tone="caution">No broker order was placed. Tracked rows reserve their contract — to trade one, close the row and send from its card.</Text>
            {toast.queued > 0 && <Text size={11} tone="secondary">{toast.queued} awaiting backend sync</Text>}
            {toast.adjusted.length > 0 && (
              <Text size={11} tone="caution">
                Size reduced to fit exposure limits — {toast.adjusted.join(', ')}
              </Text>
            )}
          </div>
          <Link href="/portfolio" className={toastStyles.link}>
            View Portfolio →
          </Link>
        </div>
      )}
    </div>
  );
}
