'use client';

/*
 * Income / Wheel scanner screen (INCOME-SCANNER-T1, #915). Scan and display only.
 * No send dialog, no broker, no auto-trade: this screen cannot place an order.
 * T1 shows the empty result shape; later tickets fill candidates, paused, waiting and the
 * dropped list (each drop names the gate that dropped the stock).
 */

import { useState, useCallback } from 'react';
import { Title, Text, Data } from '@/components/primitives';
import {
  INCOME_MODES, INCOME_NOTHING_SENT_TEXT, INCOME_UNVALIDATED_LABEL, runIncomeScan,
  type IncomeCandidate, type IncomeIvThresholds, type IncomeMode, type IncomePut, type IncomeRsiTier,
  type IncomeScanResult,
} from '@/lib/incomeScan';
import styles from './page.module.css';

export default function IncomeScanPage() {
  const [mode, setMode] = useState<IncomeMode>('monthly_churn');
  const [beginnerOnly, setBeginnerOnly] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [result, setResult] = useState<IncomeScanResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const onRun = useCallback(async () => {
    setScanning(true);
    setError(null);
    try {
      setResult(await runIncomeScan(mode, undefined, beginnerOnly));
    } catch (e) {
      setResult(null);
      setError(e instanceof Error ? e.message : 'Income scan failed');
    } finally {
      setScanning(false);
    }
  }, [mode, beginnerOnly]);

  const label = result?.label ?? INCOME_UNVALIDATED_LABEL;
  const nothingSent = result?.nothing_sent_text ?? INCOME_NOTHING_SENT_TEXT;
  const empty = result && result.candidates.length === 0 && result.paused.length === 0
    && result.waiting.length === 0 && result.dropped.length === 0;

  return (
    <div className={styles.main}>
      <div className={styles.header}>
        <div className={styles.badges}>
          <Title as="h1" size={20}>Income scanner</Title>
          <span className={styles.unvalidated}><Text size={11} weight={500} tone="caution">{label}</Text></span>
        </div>
        <Text size={12} tone="secondary">Look for puts to sell (cash-secured puts). Research only.</Text>
      </div>

      <div className={styles.notice}><Text size={12} tone="secondary">{nothingSent}</Text></div>

      <div className={styles.controls}>
        <label className={styles.field}>
          <Text size={11} tone="dim">Mode</Text>
          <select
            aria-label="Mode"
            className={styles.select}
            value={mode}
            onChange={(e) => setMode(e.target.value as IncomeMode)}
          >
            {INCOME_MODES.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
          </select>
        </label>
        <label className={styles.checkboxField}>
          <input
            type="checkbox"
            checked={beginnerOnly}
            onChange={(e) => setBeginnerOnly(e.target.checked)}
          />
          <Text size={12} weight={400}>Beginner list (ETFs only)</Text>
        </label>
        <button type="button" className={styles.runBtn} onClick={onRun} disabled={scanning}>
          {scanning ? 'Scanning…' : 'Run Income Scan'}
        </button>
      </div>

      {error && (
        <div role="alert" className={`${styles.notice} ${styles.error}`}>
          <Text size={12} tone="reject">{error}</Text>
        </div>
      )}

      {result && result.unverified_ripster_clouds.length > 0 && (
        <div className={`${styles.notice} ${styles.warn}`}>
          <Text size={12} tone="caution">
            Ripster periods for {result.unverified_ripster_clouds.join(', ')} are unverified defaults.
            Confirm them in your TradingView indicator settings.
          </Text>
        </div>
      )}

      {result && result.config_warnings.map((w) => (
        <div key={w} className={`${styles.notice} ${styles.warn}`}><Text size={12} tone="caution">{w}</Text></div>
      ))}

      {result && result.market_safety.verdict === 'safe' && (
        <div className={`${styles.notice} ${styles.safe}`}>
          <Text size={12} weight={500} tone="pass">Market safe</Text>
          <MarketSafetyDetails ms={result.market_safety} />
        </div>
      )}

      {result && result.market_safety.verdict === 'unsafe' && (
        <div className={`${styles.notice} ${styles.error}`}>
          <Text size={12} weight={500} tone="reject">Market unsafe: scan stopped</Text>
          {result.market_safety.reasons.map((r) => <div key={r}><Text size={12} tone="reject">{r}</Text></div>)}
          <MarketSafetyDetails ms={result.market_safety} />
        </div>
      )}

      {result && empty && result.market_safety.verdict !== 'unsafe' && (
        <Text size={12} tone="secondary">No candidates yet. The scan gates arrive in later tickets.</Text>
      )}

      {result && result.candidates.length > 0 && (
        <Section title="Candidates">
          {result.candidates.map((c) => {
            const capText = typeof c.market_cap_billion === 'number'
              ? `$${c.market_cap_billion.toFixed(2)}B`
              : '—';
            const fundParts = [
              typeof c.fundamentals_score === 'number' && Number.isFinite(c.fundamentals_score)
                ? `${c.fundamentals_score}/100`
                : '—',
              ...(c.fundamentals_quality ? [c.fundamentals_quality] : []),
              ...(c.fundamentals_risk ? [`Risk: ${c.fundamentals_risk}`] : []),
            ];
            const fundText = fundParts.join(' · ');
            const ivText = formatCandidateIv(c, result.iv_thresholds);
            const entryText = formatEntry(c);
            const rsiText = formatRsi(c);
            const parts = [
              `Cap: ${capText}`,
              `Fundamentals: ${fundText}`,
              `IV: ${ivText}`,
              ...(entryText ? [`Entry: ${entryText}`] : []),
              ...(rsiText ? [`RSI: ${rsiText}`] : []),
              ...(c.mapped_from ? [`mapped from ${c.mapped_from}`] : []),
              ...(!c.put && c.put_note ? [c.put_note] : []),
            ];
            return (
              <Row
                key={c.symbol}
                symbol={c.symbol}
                tag={c.qualification ?? 'candidate'}
                text={parts.join(' · ')}
                flags={c.fundamentals_flags}
              >
                {c.put && (
                  <PutCard symbol={c.symbol} put={c.put} rank={c.put_rank ?? null} nothingSent={nothingSent} />
                )}
              </Row>
            );
          })}
        </Section>
      )}
      {result && result.waiting.length > 0 && (
        <Section title="Waiting">
          {result.waiting.map((s) => <Row key={s.symbol} symbol={s.symbol} tag="waiting" text={s.reason} />)}
        </Section>
      )}
      {result && result.paused.length > 0 && (
        <Section title="Paused">
          {result.paused.map((s) => <Row key={s.symbol} symbol={s.symbol} tag="paused" text={s.reason} />)}
        </Section>
      )}
      {result && result.dropped.length > 0 && (
        <Section title="Dropped">
          {result.dropped.map((s) => <Row key={`${s.symbol}-${s.gate}`} symbol={s.symbol} tag={s.gate} text={s.reason} />)}
        </Section>
      )}
    </div>
  );
}

const RSI_TIER_LABEL: Record<IncomeRsiTier, string> = {
  wait: 'wait',
  otm_put: 'OTM put',
  atm_put: 'ATM put',
  buy_shares: 'buy shares',
  long_call: 'long-dated call',
  below_tiers: 'below every tier',
};

function finite(v: number | null | undefined): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

/** Gate 4 (T8): which entry rule hit, with its number; null when the gate did not run. */
function formatEntry(c: IncomeCandidate): string | null {
  const parts: string[] = [];
  for (const t of c.entry_triggers ?? []) {
    if (t === 'day_drop' && finite(c.day_change_pct)) parts.push(`last session ${c.day_change_pct.toFixed(2)}%`);
    if (t === 'pullback' && finite(c.pullback_pct)) parts.push(`${c.pullback_pct.toFixed(2)}% below the recent high`);
  }
  return parts.length > 0 ? parts.join(' and ') : null;
}

/** Gate 5 (T8): weekly RSI with its tier, daily RSI shown too; a missing value is a dash, never 0. */
function formatRsi(c: IncomeCandidate): string | null {
  if (!c.rsi_tier && !finite(c.weekly_rsi)) return null;
  const weekly = finite(c.weekly_rsi) ? c.weekly_rsi.toFixed(2) : '—';
  const tier = c.rsi_tier ? ` (${RSI_TIER_LABEL[c.rsi_tier]})` : '';
  const daily = finite(c.daily_rsi) ? c.daily_rsi.toFixed(2) : '—';
  return `weekly ${weekly}${tier} · daily ${daily}`;
}

const money = (v: number | null | undefined): string => (finite(v) ? v.toFixed(2) : '—');
const pct = (v: number | null | undefined): string => (finite(v) ? `${v.toFixed(2)}%` : '—');

/**
 * Gate 6 (T9): the put to sell, numbers exactly as the backend rounded them (none computed
 * here). Shows that earnings are not yet checked (T11) and that nothing is sent anywhere.
 */
function PutCard({ symbol, put, rank, nothingSent }: {
  symbol: string; put: IncomePut; rank: number | null; nothingSent: string;
}) {
  const fill = finite(put.credit_fill_pct) && put.credit_fill_pct > 0
    ? `${put.credit_fill_pct}% from bid to ask`
    : 'bid';
  const collateral = finite(put.collateral)
    ? `$${put.collateral.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
    : '—';
  const contracts = `${put.contracts} contract${put.contracts === 1 ? '' : 's'}`;
  const days = finite(put.dte) ? `${put.dte} days` : '— days';
  const lines = [
    `${rank != null ? `#${rank} · ` : ''}Sell the ${put.strike} put, ${put.expiry ?? '—'} (${days})`,
    `Credit ${money(put.credit)} (${fill}) · Yield ${pct(put.yield_pct)} · `
      + `Chance of profit ${pct(put.chance_of_profit_pct)} (approximation: 1 − |delta|)`,
    `If assigned ${money(put.assigned_price)} · Breakeven ${pct(put.breakeven_distance_pct)} below the price · `
      + `Collateral ${collateral} (${contracts})`,
    `Buy back at ${money(put.buy_back_price)} for ${put.profit_take_pct}% profit · `
      + `Open interest ${finite(put.open_interest) ? put.open_interest : '—'} · Spread ${pct(put.spread_pct)} · `
      + `Put IV ${pct(put.iv_pct)}`,
    'Earnings: not yet checked',
  ];
  return (
    <div className={styles.putCard} data-testid={`income-put-${symbol}`}>
      {lines.map((l) => <div key={l}><Text size={12} tone="secondary">{l}</Text></div>)}
      {!put.quote_live && (
        <span className={styles.flagPill}><Text size={11} tone="caution">not live</Text></span>
      )}
      <div><Text size={11} tone="dim">{nothingSent}</Text></div>
    </div>
  );
}

function formatCandidateIv(c: IncomeCandidate, thresholds?: IncomeIvThresholds | null): string {
  const status = c.iv_status ?? 'not_checked';
  if (status === 'no_iv') return 'no IV';
  if (status === 'no_chain') return 'no chain';
  if (status === 'no_expiry_in_window') return 'no expiry in window';
  if (status === 'not_checked') return '—';

  const display = c.atm_iv_display
    ?? (typeof c.atm_iv_pct === 'number' && Number.isFinite(c.atm_iv_pct) ? `${c.atm_iv_pct}%` : null);
  if (!display) return '—';

  const notes: string[] = [];
  if (status === 'below_min') {
    notes.push(thresholds?.min_iv_pct != null ? `below ${String(thresholds.min_iv_pct)}%` : 'below minimum');
  }
  if (c.iv_in_sweet_spot === true) notes.push('sweet spot');
  if (c.iv_flags?.some((f) => f.startsWith('iv_above_'))) {
    notes.push(
      thresholds?.iv_flag_above_pct != null
        ? `quality check >${String(thresholds.iv_flag_above_pct)}%`
        : 'quality check',
    );
  }
  if (c.quote_live === false || c.iv_flags?.includes('not live')) notes.push('not live');
  return notes.length > 0 ? `${display} (${notes.join(', ')})` : display;
}

function MarketSafetyDetails({ ms }: { ms: IncomeScanResult['market_safety'] }) {
  const clouds = ms.qqq_weekly_clouds
    ? Object.entries(ms.qqq_weekly_clouds).map(([id, c]) => `${id} ${c.state}`).join(', ')
    : null;
  const vixPct = typeof ms.vix_change_pct === 'number'
    ? `${ms.vix_change_pct >= 0 ? '+' : ''}${ms.vix_change_pct.toFixed(2)}% 1d`
    : null;
  return (
    <div className={styles.safetyMeta}>
      {typeof ms.qqq_weekly_green_clouds === 'number' && (
        <div>
          <Text size={12} tone="secondary">
            QQQ weekly: {ms.qqq_weekly_green_clouds}/3 green{clouds ? ` (${clouds})` : ''}
          </Text>
        </div>
      )}
      {typeof ms.vix_latest === 'number' && (
        <div>
          <Text size={12} tone="secondary">
            VIX: {ms.vix_latest.toFixed(2)}{vixPct ? ` (${vixPct})` : ''}
          </Text>
        </div>
      )}
      {ms.cash_reserve_text && (
        <div>
          <Text size={12} tone="secondary">{ms.cash_reserve_text}</Text>
        </div>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className={styles.section}>
      <Text size={12} weight={500}>{title}</Text>
      <div className={styles.tableWrap}>{children}</div>
    </div>
  );
}

function Row({ symbol, tag, text, flags, children }: {
  symbol: string; tag: string; text: string; flags?: string[]; children?: React.ReactNode;
}) {
  return (
    <div className={styles.row}>
      <Data size={12}>{symbol}</Data>
      <Text size={11} tone="dim">{tag}</Text>
      <div className={styles.rowContent}>
        <Text size={12} tone="secondary">{text}</Text>
        {flags && flags.length > 0 && (
          <div className={styles.flagList}>
            {flags.map((flag) => (
              <span key={flag} className={styles.flagPill}>
                <Text size={11} tone="caution">{flag.replace(/_/g, ' ')}</Text>
              </span>
            ))}
          </div>
        )}
        {children}
      </div>
    </div>
  );
}
