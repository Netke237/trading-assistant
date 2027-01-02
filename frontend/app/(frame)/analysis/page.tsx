'use client';

import { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { Title, Text, Data } from '@/components/primitives';
import { StatusBadge } from '@/components/atoms/StatusBadge';
import { WatchStar } from '@/components/atoms/WatchStar';
import { SymbolHeader } from '@/components/molecules/SymbolHeader';
import { CandlestickChart } from '@/components/organisms/CandlestickChart';
import { FundamentalHealthCard } from '@/components/molecules/FundamentalHealthCard';
import { useAnalysisStore } from '@/lib/analysisStore';
import { useWatchlistStore } from '@/lib/watchlistStore';
import { alignmentVerdict, descriptorFromState } from '@/lib/regimeAlignment';
import { formatRegimeAge, formatRegimeAverage } from '@/lib/regimeDuration';
import { GENERIC_STATUS_TOOLTIP, regimeStatusTooltip, regimeNoDataTooltip, ruleContributionTooltip } from '@/lib/statusTooltips';
import type { FundamentalsOut } from '@/types/domain';
import { api } from '@/lib/api';
import type { StockAnalysis, GateFlag } from '@/lib/api';
import type { Candle } from '@/types/chart';
import type { NewsItem } from '@/types/domain';
import styles from './page.module.css';

/* ── Regime helpers (mirrors step-1-regime) ─────────────────────────── */
function ommStateIcon(state: string): string {
  if (state === 'Bull') return '↑';
  if (state === 'Bear') return '↓';
  return '≈';
}
function toneForOmmState(state: string): 'pass' | 'caution' | 'reject' {
  if (state === 'Bull') return 'pass';
  if (state === 'Bear') return 'reject';
  return 'caution';
}
function hmmStateIcon(state: string): string {
  if (state === 'Trending') return '▲';
  if (state === 'Mean-reverting') return '↕';
  return '≈';
}
function pct(p: number): string { return `${Math.round(p * 100)}%`; }

/* ── Score-card signal helper ────────────────────────────────────────── */
function signalFromStatus(status: string): 'pos' | 'neu' | 'neg' {
  if (status === 'PASS')    return 'pos';
  if (status === 'REJECT')  return 'neg';
  return 'neu';
}
function signalLabel(sig: 'pos' | 'neu' | 'neg'): string {
  if (sig === 'pos') return 'Positive';
  if (sig === 'neg') return 'Negative';
  return 'Neutral';
}

/* ── Verdict block (ANALYSIS-REDESIGN-P1 T7) ─────────────────────────────
   Read-only view of `result.verdict`. The scan status badge and the market
   backdrop moved here from the header strip (shown once); the gate flags moved
   here as "what held it back" with the full list one click away. */
type Tone = 'pass' | 'caution' | 'reject';
function outcomeTone(outcome: string): Tone {
  if (outcome === 'Buy now' || outcome === 'Short now') return 'pass';
  if (outcome === 'Avoid') return 'reject';
  return 'caution';
}

const DECISION_TABLE: { lane: string; key: 'setup' | 'valuation' | 'timing'; rule: string }[] = [
  {
    lane: 'Setup', key: 'setup',
    rule: 'Scan status after its gates: PASS = Buy now (Short now for a bearish scan), CAUTION = Watch, REJECT = Avoid. An unvalidated cell can show at most Watch. Only this lane can say Avoid.',
  },
  {
    lane: 'Valuation', key: 'valuation',
    rule: 'Can only lower Buy now / Short now to Watch, when the price is stretched against the company’s own history. Counts fully for Position and longer; informational for Swing; ignored for Intraday. No valuation or stale earnings = not assessed, no effect.',
  },
  {
    lane: 'Timing', key: 'timing',
    rule: 'Can only lower Buy now / Short now to Watch, when the next earnings date falls inside the holding window (the scan’s own earnings zones). Unknown date = no change, shown as unknown.',
  },
];

/* T11: one click on a Watch verdict adds the stock to the watchlist (existing
   store only: no order, no broker, no alert call). Idempotent. */
function WatchAction({ symbol }: { symbol: string }) {
  const addSymbol = useWatchlistStore((s) => s.addSymbol);
  const watched = useWatchlistStore((s) => s.added.includes(symbol.trim().toUpperCase()));
  return (
    <button
      type="button"
      className={styles.chartLinkBtn}
      data-testid="watch-action"
      disabled={watched}
      aria-label={watched ? `${symbol} is already on your watchlist` : `Add ${symbol} to watchlist`}
      onClick={() => { void addSymbol(symbol); }}
    >
      {watched ? 'On your watchlist' : 'Add to watchlist'}
    </button>
  );
}

function VerdictBlock({ result }: { result: StockAnalysis }) {
  const v = result.verdict ?? null;
  const heldBack: { gate: string; status: GateFlag['status']; detail: string }[] =
    v
      ? v.held_back.map((g) => ({ ...g, status: (g.status === 'PASS' || g.status === 'REJECT' ? g.status : 'CAUTION') as GateFlag['status'] }))
      : result.gate_flags.filter((g) => g.status !== 'PASS');
  const rr = result.reward_risk ?? null;
  return (
    <section className={styles.verdictBlock} data-testid="verdict-block" aria-label="Verdict">
      <div className={styles.verdictTop}>
        {v ? (
          <span data-testid="verdict-outcome" className={`${styles.verdictOutcome} ${styles[`outcome_${outcomeTone(v.outcome)}`]}`}>
            {v.outcome}
          </span>
        ) : (
          <Text size={12} tone="dim">Verdict not available from this backend.</Text>
        )}
        <span data-testid="scan-status">
          <StatusBadge status={result.stock_status} tooltip={GENERIC_STATUS_TOOLTIP[result.stock_status]} />
        </span>
        {v && <Text size={11} tone="dim">{v.direction} · {v.horizon}</Text>}
        {v?.outcome === 'Watch' && <WatchAction symbol={result.symbol} />}
        {result.market_backdrop && (
          <span className={styles.backdropChip}>
            Market: <StatusBadge
              status={result.market_backdrop.overall as 'PASS' | 'CAUTION' | 'REJECT' | 'PENDING' | 'NO_DATA'}
              tooltip={regimeStatusTooltip(result.market_backdrop.overall as 'PASS' | 'CAUTION' | 'REJECT' | 'PENDING' | 'NO_DATA')}
            />
          </span>
        )}
      </div>

      {v && v.reasons.length > 0 && (
        <div data-testid="verdict-reason">
          <Text size={13}>{v.reasons.join(' · ')}</Text>
        </div>
      )}

      <div className={styles.verdictGrid}>
        <div className={styles.verdictCol}>
          <Text size={11} tone="dim" weight={500}>WHAT HELD IT BACK</Text>
          <div className={styles.verdictCol} data-testid="held-back">
            {heldBack.length === 0 && <Text size={12} tone="secondary">Nothing: no gate flagged.</Text>}
            {heldBack.map((g, i) => (
              <span key={i} className={styles.gateFlag}>
                <StatusBadge status={g.status} tooltip={g.detail} />
                <Text size={12} tone="secondary">{g.gate}</Text>
              </span>
            ))}
          </div>
          <details className={styles.allGates} data-testid="all-gates">
            <summary>Show all gates ({result.gate_flags.length})</summary>
            {result.gate_flags.length === 0 && <Text size={11} tone="dim">No gate flags.</Text>}
            {result.gate_flags.map((g, i) => (
              <span key={i} className={styles.gateFlag}>
                <StatusBadge status={g.status} tooltip={g.detail} />
                <Text size={11} tone="secondary">{g.gate}: {g.detail}</Text>
              </span>
            ))}
          </details>
        </div>

        <div className={styles.verdictCol}>
          <Text size={11} tone="dim" weight={500}>ENTRY</Text>
          {v ? <Text size={12}>{v.entry_note}</Text> : <Text size={12} tone="dim">—</Text>}
          <div data-testid="reward-risk" className={styles.rewardRisk}>
            <Text size={11} tone="dim" weight={500}>REWARD / RISK</Text>
            {rr && rr.available && rr.ratio != null ? (
              <Text size={12}>
                Target {rr.target_distance_pct?.toFixed(1)}% away · stop {rr.stop_distance_pct?.toFixed(1)}% away · ratio {rr.ratio.toFixed(1)}
              </Text>
            ) : (
              <Text size={12} tone="dim">{rr?.reason ?? 'Not available.'}</Text>
            )}
          </div>
        </div>

        <div className={styles.verdictCol}>
          {([
            ['row-maturity', 'Setup maturity', v?.maturity],
            ['row-reversal-risk', 'Reversal risk', v?.reversal_risk],
          ] as const).map(([id, label, row]) => (
            <div key={id} data-testid={id} className={styles.naRow}>
              <Text size={12} weight={500}>{label}</Text>
              <Text size={12} tone="dim">
                not available yet{row?.reason ? ` — ${row.reason}` : ''}
              </Text>
            </div>
          ))}
        </div>
      </div>

      <table className={styles.decisionTable} data-testid="decision-table">
        <caption>How the verdict is decided (fixed rules; the lowest lane wins)</caption>
        <thead>
          <tr><th>Lane</th><th>Rule</th><th>This stock</th></tr>
        </thead>
        <tbody>
          {DECISION_TABLE.map((row) => {
            const lane = v?.[row.key];
            return (
              <tr key={row.key}>
                <td>{row.lane}</td>
                <td>{row.rule}</td>
                <td>{lane ? `${lane.outcome ?? lane.state}${lane.reason ? ` — ${lane.reason}` : ''}` : '—'}</td>
              </tr>
            );
          })}
        </tbody>
      </table>

      <Text size={11} tone="dim">
        Valuation is a separate lane and is not part of the 0-100 score; it never changes the score.
      </Text>
    </section>
  );
}

/* ── Earnings, quarterly trend, freshness (ANALYSIS-REDESIGN-P1 T8) ────────
   Read-only views of `earnings_detail`, `quarterly_trend` and `valuation`
   freshness. Each renders nothing when its section is absent (older backend).
   A null number is always a gap ("—"), never zero. */
const GAP = '—';
function fmtPct(v: number | null | undefined, signed = false): string {
  if (v == null) return GAP;
  return `${signed && v > 0 ? '+' : ''}${v.toFixed(1)}%`;
}

function EarningsCard({ result }: { result: StockAnalysis }) {
  const e = result.earnings_detail;
  if (!e) return null;
  const known = e.date != null;
  return (
    <article className={styles.ctxCard} data-testid="earnings-card">
      <Text size={11} tone="dim">Next earnings</Text>
      {known ? (
        <>
          <Data size={14}>{e.date}</Data>
          <Text size={12} tone="secondary">
            {e.days_away != null ? `${e.days_away} days away` : 'days away not stated'}
          </Text>
          {e.inside_window === true && <Text size={12} tone="caution">Inside the holding window</Text>}
          {e.inside_window === false && <Text size={12} tone="secondary">Outside the holding window</Text>}
        </>
      ) : (
        <Data size={14} tone="caution">Date unknown</Data>
      )}
      <Text size={11} tone="secondary">Date status: {e.confirmed || 'not stated'}</Text>
      <Text size={11} tone="dim">
        Past earnings-day moves: {e.past_moves.available ? 'see backend' : 'not available'}
        {!e.past_moves.available && e.past_moves.reason ? ` — ${e.past_moves.reason}` : ''}
      </Text>
    </article>
  );
}

function QuarterlyTrendCard({ result }: { result: StockAnalysis }) {
  const t = result.quarterly_trend;
  if (!t) return null;
  return (
    <article className={`${styles.ctxCard} ${styles.trendCard}`} data-testid="trend-card">
      <Text size={11} tone="dim">Quarterly trend (last 8 quarters)</Text>
      {!t.available ? (
        <Text size={12} tone="dim">{t.reason ?? 'Not available.'}</Text>
      ) : (
        <>
          <table className={styles.trendTable}>
            <thead>
              <tr><th>Quarter</th><th>Revenue growth</th><th>EPS</th><th>Operating margin</th><th>Gross margin</th></tr>
            </thead>
            <tbody>
              {t.quarters.map((r, i) => (
                <tr key={i} data-testid="trend-row">
                  {r.end == null ? (
                    <td colSpan={5}>Missing quarter — no data</td>
                  ) : (
                    <>
                      <td>{r.end}{r.implied ? ' (implied Q4)' : ''}</td>
                      <td>{fmtPct(r.revenue_growth_pct, true)}</td>
                      <td>{r.eps == null ? GAP : r.eps.toFixed(2)}</td>
                      <td>{fmtPct(r.operating_margin_pct)}</td>
                      <td>{fmtPct(r.gross_margin_pct)}</td>
                    </>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
          {t.eps_note && <Text size={11} tone="caution">{t.eps_note}</Text>}
        </>
      )}
      {t.note && <Text size={11} tone="dim">{t.note}</Text>}
    </article>
  );
}

function FreshnessLine({ result }: { result: StockAnalysis }) {
  const v = result.valuation;
  if (!v) return null;
  return (
    <div className={styles.freshness} data-testid="freshness">
      <Text size={11} tone="dim">
        {v.price_as_of ? `Prices as of ${v.price_as_of}` : 'Price date not stated'}
        {v.available && v.eps_as_of ? ` · EPS as of ${v.eps_as_of}` : ''}
      </Text>
      {v.available && v.stale_eps && (
        <span data-testid="stale-warning">
          <Text size={11} tone="caution">Warning: the latest earnings figure is stale, so valuation is treated as not assessed.</Text>
        </span>
      )}
      {!v.available && (
        <Text size={11} tone="caution">
          Valuation unavailable: {v.reason_text ?? v.reason ?? 'no reason given'}
        </Text>
      )}
    </div>
  );
}

/* ── Valuation states (ANALYSIS-REDESIGN-P1 T9) ────────────────────────────
   The overlay itself lives on the chart. This card is the plain-words side:
   why there is no valuation, that Intraday ignores it, the long-history rank
   and, for a bearish scan, the mirrored wording. Absent section = nothing. */
function valuationPlan(result: StockAnalysis): 'none' | 'unavailable' | 'intraday' | 'ready' {
  const v = result.valuation;
  if (!v) return 'none';
  if (!v.available) return 'unavailable';
  if (result.verdict?.horizon === 'Intraday') return 'intraday';
  return 'ready';
}

function ValuationCard({ result }: { result: StockAnalysis }) {
  const v = result.valuation;
  const plan = valuationPlan(result);
  if (!v || plan === 'none') return null;
  const bearish = result.direction === 'Bearish';
  if (plan === 'unavailable') {
    return (
      <article className={styles.ctxCard} data-testid="valuation-card" data-state="unavailable">
        <Text size={11} tone="dim">Valuation</Text>
        <Text size={12} tone="caution">No valuation reading: {v.reason_text ?? v.reason ?? 'no reason given'}</Text>
      </article>
    );
  }
  if (plan === 'intraday') {
    return (
      <article className={`${styles.ctxCard} ${styles.dimmed}`} data-testid="valuation-card" data-state="intraday">
        <Text size={11} tone="dim">Valuation</Text>
        <Text size={12} tone="dim">Not used for Intraday, so the valuation overlay is hidden.</Text>
      </article>
    );
  }
  const p = v.percentile;
  return (
    <article className={styles.ctxCard} data-testid="valuation-card" data-state="ready">
      <Text size={11} tone="dim">Valuation (against the company’s own history)</Text>
      {p ? (
        <Text size={12} tone="secondary" >
          <span data-testid="valuation-rank">
            Richer than {Math.round(p.richer_than * 100)}% of the last {p.years.toFixed(1)} years
          </span>
        </Text>
      ) : (
        <Text size={12} tone="dim">Long-history rank not available.</Text>
      )}
      <Text size={11} tone="dim">
        {bearish
          ? 'Bearish scan: a rich reading is the favourable side for a short; a cheap reading is stretched against it.'
          : 'Bullish scan: a cheap reading is the favourable side for a long; a rich reading is stretched against it.'}
      </Text>
    </article>
  );
}

export default function AnalysisPage() {
  const router = useRouter();
  const { result, basis, loading, error, analyze, openedFrom } = useAnalysisStore();
  const [input, setInput] = useState('');
  const [candles, setCandles] = useState<Candle[]>([]);
  const [stockNews, setStockNews] = useState<NewsItem[]>([]);
  const [marketNews, setMarketNews] = useState<NewsItem[]>([]);

  useEffect(() => {
    if (!result?.symbol) return;
    let cancelled = false;
    (async () => {
      try {
        const [c, sn, mn] = await Promise.all([
          api.getCandles(result.symbol),
          api.getNews([result.symbol]),
          api.getNews(['SPY', 'QQQ']),
        ]);
        if (!cancelled) { setCandles(c); setStockNews(sn); setMarketNews(mn); }
      } catch { /* non-fatal */ }
    })();
    return () => { cancelled = true; };
  }, [result?.symbol]);

  function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    analyze(input);
  }

  return (
    <div className={styles.main}>
      <div className={styles.header}>
        <Title as="h1" size={24}>Analysis</Title>
        <Text size={13} tone="secondary">Analyse any stock or index on demand — regime, sentiment, fundamentals, and score.</Text>
        <form className={styles.searchRow} onSubmit={onSubmit}>
          <input
            className={styles.search}
            placeholder="Search ticker or index (e.g. AMD, SPY)…"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            aria-label="Symbol search"
          />
          <button type="submit" className={styles.searchBtn} disabled={loading}>
            {loading ? 'Analysing…' : 'Analyse'}
          </button>
        </form>
      </div>

      {error && <Text size={12} tone="reject">{error}</Text>}

      {/* T10: shown only when opened by Deep dive from a scan row. */}
      {openedFrom && (
        <Text size={11} tone="dim">Opened from scan: {openedFrom.horizon}, {openedFrom.direction}</Text>
      )}

      {/* A5: which settings this analysis ran on — the last stock scan's own
          request, or (no request on record) the current settings, said aloud. */}
      {result && basis === 'last-scan' && (
        <Text size={11} tone="dim">Settings: the last stock scan&apos;s</Text>
      )}
      {result && basis === 'current-settings' && (
        <Text size={11} tone="caution">
          Settings: current Step-3 and saved settings — no stock scan request on record; re-run the scan to mirror it.
        </Text>
      )}

      {result && (
        <>
          {/* ── Header strip ─────────────────────────────────────────── */}
          <div className={styles.headerStrip}>
            <WatchStar symbol={result.symbol} />
            <div className={styles.symbolName}>
              <Data size={18} weight={500}>{result.symbol}</Data>
              <Text size={14} tone="secondary">{result.company}</Text>
            </div>
            <Data size={14}>${result.price.toFixed(2)}</Data>
            <span className={styles.dirPill}>{result.direction}</span>
            <button
              className={styles.chartLinkBtn}
              title="Open in Chart"
              onClick={() => window.open(`/chart?symbol=${result.symbol}`, '_blank')}
            >
              Open in Chart ↗
            </button>
          </div>

          <VerdictBlock result={result} />

          <FreshnessLine result={result} />
          <div className={styles.contextRow}>
            <EarningsCard result={result} />
            <QuarterlyTrendCard result={result} />
          </div>

          {/* ── Context row ──────────────────────────────────────────── */}
          <div className={styles.contextRow}>
            <article className={styles.ctxCard}>
              <Text size={11} tone="dim">EMA / IV</Text>
              {result.ema_trend ? (
                <Data size={14} tone={result.ema_trend.state === 'Above' ? 'pass' : 'caution'}>
                  {result.ema_trend.state} 200-EMA
                </Data>
              ) : <Text size={12} tone="dim">N/A</Text>}
              <Text size={11} tone="secondary">
                IV rank: {result.iv_rank != null ? result.iv_rank.toFixed(0) : (result.is_index ? 'N/A' : '—')}
              </Text>
            </article>

            <article className={styles.ctxCard}>
              <Text size={11} tone="dim">Stock regime</Text>
              {result.sentiment ? (() => {
                const descriptor = descriptorFromState(result.sentiment.state);
                const verdict = alignmentVerdict(result.direction as 'Bullish' | 'Bearish', descriptor);
                const verdictLabel = verdict === 'PASS' ? 'Tailwind' : verdict === 'REJECT' ? 'Headwind' : 'Choppy';
                const verdictTone = verdict === 'PASS' ? 'pass' : verdict === 'REJECT' ? 'reject' : 'caution';
                return (
                  <>
                    <Data
                      size={14}
                      tone={verdictTone}
                      title={`Regime ${result.sentiment.state} vs. a ${result.direction} scan direction → ${verdictLabel}. Tailwind = regime supports the direction, Headwind = opposes it, Choppy = unclear.`}
                    >
                      {ommStateIcon(result.sentiment.state)} {result.sentiment.state} · {verdictLabel}
                    </Data>
                    <Text size={11} tone="secondary">
                      Conviction: {result.sentiment.conviction_pct > 0 ? '+' : ''}{result.sentiment.conviction_pct}% ({result.sentiment.conviction_label})
                    </Text>
                    <Text size={11} tone="dim">
                      {formatRegimeAge(result.sentiment.regime_age_days)} · {result.sentiment.stability}
                    </Text>
                  </>
                );
              })() : <Text size={12} tone="dim">—</Text>}
            </article>

            <FundamentalHealthCard f={result.is_index ? null : (result.fundamentals as FundamentalsOut | null)} />

            <article className={styles.ctxCard}>
              <Text size={11} tone="dim">Sector vs stock</Text>
              <Data size={13}>{result.sector?.name ?? 'Unknown'}</Data>
              {result.sector_rs ? (
                <>
                  <Text size={11} tone="secondary">
                    Stock return minus {result.sector_rs.benchmark} ETF return:
                  </Text>
                  <div className={styles.rsStrip}>
                    {(['d1', 'w1', 'm1'] as const).map((k) => {
                      const v = result.sector_rs![k];
                      const lbl = k === 'd1' ? '1D' : k === 'w1' ? '1W' : '1M';
                      const verdict = v == null ? null : v > 0.5 ? 'outperforming' : v < -0.5 ? 'lagging' : 'in line';
                      return (
                        <span key={k} className={styles.rsCell}>
                          <Text size={10} tone="dim">{lbl}</Text>
                          <Data
                            size={12}
                            tone={v == null ? 'dim' : v > 0.5 ? 'pass' : v < -0.5 ? 'reject' : 'secondary'}
                            title={v == null ? undefined : `Stock ${lbl} return minus ${result.sector_rs!.benchmark} ETF return. >+0.5% outperforming, <-0.5% lagging, else in line.`}
                          >
                            {v == null ? '—' : `${v > 0 ? '+' : ''}${v.toFixed(1)}%`}
                          </Data>
                          {verdict && (
                            <Text size={10} tone={v! > 0.5 ? 'pass' : v! < -0.5 ? 'reject' : 'dim'}>
                              {verdict}
                            </Text>
                          )}
                        </span>
                      );
                    })}
                  </div>
                </>
              ) : (
                <Text size={11} tone="dim">No sector data</Text>
              )}
            </article>
          </div>

          {/* ── Regime by horizon — same text / colour as Market Regime step ── */}
          <div className={styles.sectionHeader}>
            <Text size={13} weight={600}>Regime by Horizon</Text>
            <Text size={12} tone="secondary">Same macro signal — emphasis varies by timeframe</Text>
          </div>
          <div className={styles.horizonCard}>
            {(['Intraday', 'Swing', 'Position'] as const).map((h) => {
              const blk = result.regime_by_horizon[h];
              return (
                <div key={h} className={styles.horizonCol}>
                  <Text size={11} tone="dim" weight={500}>{h.toUpperCase()}</Text>
                  {blk && !blk.insufficient_data ? (
                    <>
                      <Data size={14} weight={500} tone={toneForOmmState(blk.state)}>
                        {ommStateIcon(blk.state)} {blk.state}
                      </Data>
                      <Text size={12} tone="secondary">
                        {formatRegimeAge(blk.regime_age_days)} · avg {formatRegimeAverage(blk.avg_regime_duration)} · {blk.stability}
                      </Text>
                      <Text size={12} tone="secondary">
                        {pct(blk.p_stay)} chance of staying in this regime
                      </Text>
                      {blk.state_order.map((s, i) => {
                        const prob = blk.transition_row[i] ?? 0;
                        if (s === blk.state || prob < 0.08) return null;
                        return (
                          <Text key={s} size={11} tone={toneForOmmState(s)}>
                            {pct(prob)} chance of switching to {s}
                          </Text>
                        );
                      })}
                      {blk.hmm_state && (
                        <Text size={11} tone="dim">
                          {hmmStateIcon(blk.hmm_state)} HMM {blk.hmm_state} · {blk.alignment}
                        </Text>
                      )}
                    </>
                  ) : (
                    <StatusBadge status="NO_DATA" label="Insufficient data" tooltip={regimeNoDataTooltip('insufficient_data')} />
                  )}
                </div>
              );
            })}
          </div>

          {/* ── Chart + single-symbol table ───────────────────────────── */}
          <div className={styles.chartRegion}>
            <div className={styles.tableCol}>
              <div className={styles.tableHeader}>
                <Text size={11} tone="dim">SYMBOL</Text>
                <Text size={11} tone="dim">SCORE</Text>
                <Text size={11} tone="dim">WIN %</Text>
                <Text size={11} tone="dim">TRADES</Text>
                <Text size={11} tone="dim">RETURN</Text>
                <Text size={11} tone="dim">MAX DD</Text>
                <Text size={11} tone="dim">HEALTH</Text>
              </div>
              <div className={styles.row}>
                <Data size={12} weight={500}>{result.symbol}</Data>
                <Data size={12}>{result.stock_score ?? 'Unavailable'}</Data>
                <Data size={12}>{result.backtest ? `${(result.backtest.win_rate * 100).toFixed(0)}%` : 'N/A'}</Data>
                <Data size={12}>{result.backtest?.n_trades ?? 'N/A'}</Data>
                <Data size={12}>{result.backtest ? `${result.backtest.total_return_pct.toFixed(1)}%` : 'N/A'}</Data>
                <Data size={12}>{result.backtest ? `${Math.abs(result.backtest.max_drawdown_pct).toFixed(1)}%` : 'N/A'}</Data>
                <Data size={12}>{result.fundamentals?.score ?? (result.is_index ? 'N/A' : '—')}</Data>
              </div>
            </div>

            <div className={styles.chartCol}>
              <SymbolHeader
                ticker={result.symbol}
                company={result.company}
                price={result.price}
                direction={result.direction as 'Bullish' | 'Bearish'}
                status={result.stock_status}
                size={14}
              />
              <div className={styles.chartBox}>
                <CandlestickChart
                  data={candles}
                  height="auto"
                  defaultIndicators={['volume', 'rsi']}
                  valuation={valuationPlan(result) === 'ready' ? result.valuation : undefined}
                  valuationDirection={result.direction === 'Bearish' ? 'Bearish' : 'Bullish'}
                />
              </div>
              <ValuationCard result={result} />
            </div>
          </div>

          {/* ── Score breakdown — same card style as Stock Ranking page ── */}
          {result.rules.length > 0 && (
            <>
              <div className={styles.detailsHeader}>
                <Text size={13} weight={600}>{result.symbol} · Score details</Text>
                <Text size={12} tone="secondary">
                  Points = raw score per component
                </Text>
              </div>
              <div className={styles.components}>
                {result.rules.map((r) => {
                  const sig = signalFromStatus(r.status);
                  return (
                    <article key={r.name} className={`${styles.compCard} ${styles[`compCard_${sig}`]}`}>
                      <header className={styles.compHeader}>
                        <Text size={13} weight={600}>{r.name}</Text>
                        <Text size={11} weight={500} tone={sig === 'pos' ? 'pass' : sig === 'neg' ? 'reject' : 'caution'}>
                          {signalLabel(sig)}
                        </Text>
                      </header>
                      <div className={styles.meter} aria-hidden>
                        {r.score != null && (
                          <div
                            className={`${styles.meterFill} ${styles[`meterFill_${sig}`]}`}
                            style={{ width: `${r.score}%` }}
                          />
                        )}
                      </div>
                      <div className={styles.compMeta}>
                        <div className={styles.compMetaCell}>
                          <Text size={10} tone="dim">RAW</Text>
                          <Data size={13} weight={500}>{r.score == null ? '—' : `${r.score}/100`}</Data>
                        </div>
                        <div className={styles.compMetaCell}>
                          <Text size={10} tone="dim">STATUS</Text>
                          <StatusBadge status={r.status} tooltip={ruleContributionTooltip(r.name, r.status, r.detail)} />
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>
            </>
          )}

          {/* ── News ─────────────────────────────────────────────────── */}
          <div className={styles.newsRegion}>
            <div className={styles.newsCol}>
              <Text size={12} weight={500}>{result.symbol} news</Text>
              {stockNews.length === 0 && <Text size={11} tone="dim">No headlines.</Text>}
              {stockNews.map((n) => (
                <Text key={n.id} size={12} tone="secondary">{n.headline}</Text>
              ))}
            </div>
            <div className={styles.newsCol}>
              <Text size={12} weight={500}>Market news</Text>
              {marketNews.length === 0 && <Text size={11} tone="dim">No headlines.</Text>}
              {marketNews.map((n) => (
                <Text key={n.id} size={12} tone="secondary">{n.headline}</Text>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
