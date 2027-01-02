'use client';

/*
 * TradeCardScreen — one candidate's read-only trade card (MOBILE-SCAN-RESULTS-812).
 * It prints what the server stored, as it is stored: a missing value is a dash,
 * nothing is worked out, no null is shown as a zero. It is a reading screen apart
 * from the "Paper order" box at the top (MOBILE-ORDER-BLOCK-REASONS): the server's
 * order check, in its words, with "Check again" and, when the card can be ordered,
 * "Prepare paper order" (MOBILE-P3-PAPER-TRADE), which only opens the order screen C.
 * A stock card's box asks nothing. Asked once, never polled; needs a connection and
 * keeps nothing.
 */

import { useMemo, type ReactNode } from 'react';
import { OrderCheckBox, StockOrderBox, useOrderCheck } from '@/components/mobile/Order';
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Data, Text } from '@/components/primitives';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { orderRefOf, scanJobHash, scanManualHash, scanRunHash } from '@/lib/mobile/router';
import {
  fetchCard, type CardSource, type OptionsCard, type ScanResult, type StockCard, type TradeCardView,
} from '@/lib/mobile/scanJobs';
import { DASH, Field, STATUS_TONE, show, yesNo } from './CardFields';
import { GoneNotice } from './Notices';
import { useScanData } from './useScanData';
import styles from './ScanJobs.module.css';

type Loaded = { gone: true; detail: string | null } | { gone: false; view: TradeCardView };

const neverLive = () => false;
const GONE_TEXT = 'Trade card not available';

async function load(source: CardSource): Promise<ScanResult<Loaded>> {
  const got = await fetchCard(source);
  if (got.status === 'gone') return { status: 'ok', data: { gone: true, detail: got.detail } };
  return got.status === 'ok' ? { status: 'ok', data: { gone: false, view: got.data } } : got;
}

/** The list the card was opened from. */
const backHash = (source: CardSource): string => {
  switch (source.kind) {
    case 'manual': return scanManualHash(source.mode);
    case 'job': return scanJobHash(source.jobId);
    case 'scheduled': return scanRunHash(source.runId);
  }
};

function Section({ name, children }: { name: string; children: ReactNode }) {
  return (
    <section aria-label={name} className={styles.card}>
      <Text size={14} weight={500}>{name}</Text>
      {children}
    </section>
  );
}

function Note({ children }: { children: ReactNode }) {
  return <Text size={12} tone="dim">{children}</Text>;
}

interface Sentiment { conviction_pct: number | null; state: string | null; conviction_label: string | null; interpretation: string | null }

function SentimentSection({ s }: { s: Sentiment | null }) {
  return (
    <Section name="Regime sentiment">
      <Field label="Regime" value={show(s?.state)} />
      <Field label="Conviction" value={show(s?.conviction_pct)} />
      <Field label="Conviction label" value={show(s?.conviction_label)} />
      <Field label="Interpretation" value={show(s?.interpretation)} />
    </Section>
  );
}

function Head({ symbol, company, price, direction, status, score }: {
  symbol: string; company: string | null; price: number | null; direction: string | null;
  status: string | null; score: number | null;
}) {
  const tone = status === null ? undefined : STATUS_TONE[status];
  return (
    <article className={styles.card} aria-label={symbol}>
      <div className={styles.head}>
        <Data size={14} weight={500}>{symbol}</Data>
        <Data size={13} weight={500} tone={tone ?? 'dim'}>{status ?? DASH}</Data>
      </div>
      {company !== null && company !== '' && <Text size={12} tone="secondary">{company}</Text>}
      <Field label="Price" value={show(price)} />
      <Field label="Direction" value={show(direction)} />
      <Field label="Final status" value={show(status)} tone={status === 'BLOCKED' ? 'reject' : undefined} />
      <Field label="Score" value={show(score)} />
    </article>
  );
}

const SINGLE_ONLY = 'Selected single contract only - not the spread';

/** Long and short are how the stored leg sides read; any other stored value is shown as it is. */
const SIDE: Record<string, string> = { BUY: 'Long', SELL: 'Short' };

function OptionsBody({ c, background }: { c: OptionsCard; background: boolean }) {
  const d = c.contractDetails;
  const e = c.exit;
  // #1105: a blocked contract shows BLOCKED (Option A: header badge = final status) and hides contract confidence.
  const blocked = c.contractBlockedReason !== null;
  const finalStatus = blocked ? 'BLOCKED' : c.finalStatus;
  // The contract, entry, exit and reward/risk figures are the one selected option's, even on a spread card.
  const spread = c.spreadType !== null && c.spreadType !== 'single';
  const single = spread ? <Note>{SINGLE_ONLY}</Note> : null;
  return (
    <>
      <Head symbol={c.symbol} company={c.company} price={c.price} direction={c.direction} status={finalStatus} score={c.stockScore} />
      <Section name="Contract">
        {single}
        <Field label="Contract" value={show(c.contract)} />
        {background && c.contract === null && c.contractBlockedReason === null && <Note>Contract name not stored for background runs</Note>}
        {c.contractBlockedReason !== null && <Field label="Blocked" value={c.contractBlockedReason} />}
        <Field label="Strike" value={show(d?.strike)} />
        <Field label="Right" value={show(d?.right)} />
        <Field label="Expiry" value={show(d?.expiry)} />
        <Field label="Days to expiry" value={show(d?.dte)} />
        <Field label="Mid" value={show(d?.mid)} />
        <Field label="Delta" value={show(d?.delta)} />
        <Field label="Theta" value={show(d?.theta)} />
        <Field label="IV rank" value={show(d?.ivRank)} />
        <Field label="IV" value={show(d?.iv)} />
        <Field label="IV percentile" value={show(d?.ivPercentile)} />
      </Section>
      <Section name="Entry">
        {single}
        <Field label="Limit" value={show(c.entry?.limit)} />
        <Field label="Max fill" value={show(c.entry?.maxFill)} />
        <Field label="Limit type" value={show(c.entry?.orderType)} />
      </Section>
      <Section name="Exit and targets">
        {single}
        <Field label="Stock stop price" value={show(e?.invalidation)} />
        <Field label="Option loss at stock stop (per share)" value={show(e?.stockStopLoss)} />
        <Field label="Premium stop (loss per share)" value={show(e?.premiumStop)} />
        <Note>Time exit alert: 3 days to expiry or fewer</Note>
        <Field label="Target" value={show(e?.target)} />
        <Field label="Target source" value={show(e?.targetSource)} />
        <Field label="Risk basis" value={show(e?.rrRiskBasis)} />
        {e?.targets?.map((t, i) => (
          <Text key={i} size={12} tone="secondary">
            {`Target ${i + 1}: price ${show(t.targetPrice)} · stock ${show(t.stockPrice)} · option ${show(t.estimatedOptionPrice)}`}
          </Text>
        ))}
        <Field label="Stop cost" value={show(c.stopCostPct)} />
        <Field label="Stop cost status" value={show(c.stopCostStatus)} />
      </Section>
      <Section name="Reward and risk">
        {single}
        <Field label="Reward/risk" value={show(c.rrRatio)} />
      </Section>
      <Section name="Event">
        <Field label="Next event" value={show(c.nextEventLabel)} />
        <Field label="Days to event" value={show(c.nextEventDays)} />
        <Field label="Days to earnings" value={show(c.earningsDays)} />
      </Section>
      <Section name="Flags">
        <Field label="Earnings veto" value={yesNo(c.earningsVeto)} />
        <Field label="Earnings date unknown" value={yesNo(c.earningsUnknown)} />
        <Field label="ETF" value={yesNo(c.isEtf)} />
        <Field label="No live quote" value={yesNo(c.noLiveQuote)} />
        <Field label="Unvalidated reason" value={show(c.unvalidatedReason)} />
      </Section>
      <Section name="Spread">
        <Field label="Spread type" value={show(c.spreadType)} />
        {c.legs?.map((l, i) => (
          <Text key={i} size={12} tone="secondary">
            {`${l.action === null ? DASH : SIDE[l.action] ?? l.action} ${show(l.qty)} × ${show(l.strike)} ${show(l.right)} ${show(l.expiry)} · bid ${show(l.bid)} · ask ${show(l.ask)}`}
          </Text>
        ))}
        <Field label="Net debit/credit" value={show(c.netDebitCredit)} />
        <Field label="Max profit" value={show(c.maxProfit)} />
        <Field label="Max loss" value={show(c.maxLoss)} />
        <Field label="Breakeven" value={show(c.breakeven)} />
      </Section>
      <Section name="Alternative contracts">
        <Field label="Alternatives" value={show(c.alternativesCount)} />
      </Section>
      <SentimentSection s={c.sentiment} />
      <Section name="Score breakdown">
        <Field label="Stock score" value={show(c.stockScore)} />
        <Field label="Contract score" value={show(c.contractScore)} />
        <Field label="Status before gates" value={show(c.status)} />
        <Field label="Stock confidence" value={show(c.stockConfidence)} />
        <Field label="Contract confidence" value={blocked ? DASH : show(c.contractConfidence)} tone={blocked ? 'dim' : undefined} />
        <Field label="Trend" value={show(c.stockBreakdown?.trend)} />
        <Field label="Pullback" value={show(c.stockBreakdown?.pullback)} />
        <Field label="Trigger" value={show(c.stockBreakdown?.trigger)} />
        <Field label="Event score" value={show(c.stockBreakdown?.event)} />
        <Field label="Volatility" value={show(c.stockBreakdown?.volatility)} />
        <Field label="DTE fit" value={show(c.contractBreakdown?.dteFit)} />
        <Field label="Delta score" value={show(c.contractBreakdown?.delta)} />
        <Field label="IV attractiveness" value={show(c.contractBreakdown?.ivAttractiveness)} />
        <Field label="Liquidity" value={show(c.contractBreakdown?.liquidity)} />
        <Field label="Spread score" value={show(c.contractBreakdown?.spread)} />
      </Section>
    </>
  );
}

function StockBody({ c, background }: { c: StockCard; background: boolean }) {
  const s = c.strategy;
  const b = c.backtest;
  const v = c.cell_verdict;
  return (
    <>
      <Head symbol={c.symbol} company={c.company} price={c.price} direction={c.direction} status={c.stock_status} score={c.stock_score} />
      <Section name="Strategy">
        <Field label="Strategy" value={show(s?.strategy)} />
        <Field label="Entry" value={show(s?.entry_price)} />
        <Field label="Stop" value={show(s?.stop_price)} />
        <Field label="Target" value={show(s?.target_price)} />
        {s?.targets?.map((t, i) => <Text key={i} size={12} tone="secondary">{`Target ${i + 1}: ${t}`}</Text>)}
        <Field label="Reward/risk" value={show(s?.rr_ratio)} />
        <Field label="ATR" value={show(s?.atr)} />
        <Field label="Sector RS" value={show(c.sector_rs_pct)} />
        <Field label="Horizon" value={show(c.params_horizon)} />
        <Field label="Parameters from" value={show(c.params_source)} />
      </Section>
      <Section name="Backtest">
        <Field label="Trades" value={show(b?.n_trades)} />
        <Field label="Win rate" value={show(b?.win_rate)} />
        <Field label="Expectancy" value={show(b?.expectancy)} />
        <Field label="Total return" value={show(b?.total_return_pct)} />
        <Field label="Max drawdown" value={show(b?.max_drawdown_pct)} />
        <Field label="Sharpe" value={show(b?.sharpe)} />
        <Field label="Confidence" value={show(b?.confidence)} />
        <Field label="Time exits" value={show(b?.n_time_exits)} />
        <Field label="Hold max days" value={show(b?.hold_max_days)} />
        <Field label="Passes gate" value={yesNo(b?.passes_gate)} />
        <Field label="Summary" value={show(b?.summary_text)} />
        <Field label="Signal confidence" value={show(c.confidence)} />
        <Field label="Confidence note" value={show(c.confidence_text)} />
      </Section>
      <Section name="Size">
        <Field label="Shares" value={show(c.shares)} />
        <Field label="Dollar risk" value={show(c.dollar_risk)} />
        <Field label="Dollar size" value={show(c.dollar_size)} />
        <Field label="Sizing basis" value={show(c.sizing_basis)} />
      </Section>
      <Section name="Gate flags">
        {c.gate_flags?.map((g, i) => (
          <Text key={i} size={12} tone="secondary">{`${show(g.gate)} · ${show(g.status)} · ${show(g.detail)}`}</Text>
        ))}
        {(c.gate_flags === null || c.gate_flags.length === 0) && <Field label="Gates" value={DASH} />}
        <Field label="Earnings veto" value={yesNo(c.earnings_veto)} />
        <Field label="Profile overridden" value={yesNo(c.profile_overridden)} />
      </Section>
      <Section name="Cell verdict">
        <Field label="State" value={show(v?.state)} />
        {background && (v?.state ?? null) === null && <Note>Not stored for background runs</Note>}
        <Field label="Reason" value={show(v?.reason)} />
        <Field label="Failed criteria" value={v?.failed_criteria ? v.failed_criteria.join(', ') || DASH : DASH} />
      </Section>
      <Section name="Event">
        <Field label="Next event" value={show(c.next_event_label)} />
        <Field label="Days to event" value={show(c.next_event_days)} />
        <Field label="Days to earnings" value={show(c.earnings_days)} />
      </Section>
      <SentimentSection s={c.sentiment} />
    </>
  );
}

/** The box of an options card: the check is asked once the card is there. */
function OptionsOrderBox({ source }: { source: CardSource }) {
  const order = useMemo(() => orderRefOf(source), [source]);
  const { view, again, online } = useOrderCheck(order, { ask: true, reuse: false });
  return order === null
    ? <StockOrderBox />
    : <OrderCheckBox order={order} view={view} again={again} online={online} withButton />;
}

export function TradeCardScreen({ source }: { source: CardSource }) {
  const { result } = useScanData(() => load(source), neverLive);
  const loaded = result?.status === 'ok' ? result.data : null;
  const view = loaded && !loaded.gone ? loaded.view : null;
  const at = view?.finished_at ? Date.parse(view.finished_at) : NaN;
  const background = view !== null && view.origin !== 'manual';
  return (
    <ScreenFrame title="Trade card">
      <a className={styles.link} href={backHash(source)}>Back to the results</a>
      {result === null && <Text size={13} tone="dim">Loading…</Text>}
      {result?.status === 'offline' && <GoneNotice text="Trade cards need a connection" />}
      {result?.status === 'unavailable' && <GoneNotice text={GONE_TEXT} />}
      {loaded?.gone && <GoneNotice text={loaded.detail ?? GONE_TEXT} />}
      {view && (
        <>
          <div role="note" className={styles.banner}>
            <Text size={12} tone="caution">
              {Number.isNaN(at)
                ? 'Scan-time figures (time not stored) - not a live quote.'
                : `Scan-time figures from ${formatLocalTime(at)} - not a live quote.`}
            </Text>
          </div>
          {view.mode === 'options' && view.identity_unverified === true && (
            <div role="status" className={styles.banner}>
              <Text size={12} weight={600} tone="caution">
                Unverified scan — saved before contracts were checked
              </Text>
            </div>
          )}
          {view.mode === 'options' ? <OptionsOrderBox source={source} /> : <StockOrderBox />}
          {view.mode === 'options'
            ? <OptionsBody c={view.card} background={background} />
            : <StockBody c={view.card} background={background} />}
        </>
      )}
    </ScreenFrame>
  );
}
