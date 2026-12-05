'use client';

/*
 * ChartScreen — daily or hourly candles of one symbol (MOBILE-P1b B6, #764). No
 * drawing tools, no alerts. Needs a connection; the bars are as old as the
 * printed request time and are never called live.
 */

import { useEffect, useRef, useState } from 'react';
import { CandlestickSeries, createChart, type Time } from 'lightweight-charts';
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Text } from '@/components/primitives';
import { fetchChart, type ChartBar, type ChartInterval, type ChartResult } from '@/lib/mobile/chartData';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import styles from './ChartScreen.module.css';

const INTERVALS: ChartInterval[] = ['1D', '1H'];

/** Read a CSS custom property off :root. */
const token = (name: string, fallback: string): string =>
  getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;

/** Hourly times are printed in UTC, which is what the axis shows. */
const candleTime = (time: ChartBar['time']): string => (typeof time === 'string'
  ? time
  : `${new Date(time * 1000).toISOString().slice(0, 16).replace('T', ' ')} UTC`);

function Candles({ bars, intraday }: { bars: ChartBar[]; intraday: boolean }) {
  const container = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!container.current) return;
    const grid = token('--border-subtle', '#2A2E42');
    const up = token('--pass', '#26A69A');
    const down = token('--reject', '#EF5350');
    const chart = createChart(container.current, {
      autoSize: true,
      layout: {
        background: { color: token('--bg-surface', '#1E2335') },
        textColor: token('--text-secondary', '#787B86'),
        fontSize: 11,
      },
      grid: { vertLines: { color: grid }, horzLines: { color: grid } },
      rightPriceScale: { borderColor: grid },
      timeScale: { borderColor: grid, timeVisible: intraday },
    });
    chart.addSeries(CandlestickSeries, {
      upColor: up, downColor: down, borderUpColor: up, borderDownColor: down, wickUpColor: up, wickDownColor: down,
    }).setData(bars.map((bar) => ({ ...bar, time: bar.time as Time })));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [bars, intraday]);
  return <div ref={container} className={styles.chart} />;
}

/**
 * One request and its drawing. Keyed by symbol and interval, so that no answer
 * can be drawn under another one.
 */
function ChartView({ symbol, interval }: { symbol: string; interval: ChartInterval }) {
  const [result, setResult] = useState<ChartResult | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    void fetchChart(symbol, interval, controller.signal).then((next) => {
      if (!controller.signal.aborted) setResult(next);
    });
    return () => controller.abort();
  }, [symbol, interval]);

  if (!result) return <Text size={13} tone="dim">Loading chart…</Text>;
  if (result.status === 'offline') return <Text size={13} tone="caution">The chart needs a connection</Text>;
  if (result.status === 'unavailable') return <Text size={13} tone="caution">Chart unavailable</Text>;
  const last = result.bars[result.bars.length - 1];
  if (!last) return <Text size={13} tone="dim">{`No chart data for ${symbol}`}</Text>;
  return (
    <>
      <Candles bars={result.bars} intraday={interval === '1H'} />
      <Text size={12} tone="secondary">{`Last candle ${candleTime(last.time)}`}</Text>
      {/* With the date always (`now` 0): nothing here re-renders at midnight. */}
      <Text size={12} tone="secondary">{`Requested ${formatLocalTime(result.requestedAt, 0)}`}</Text>
    </>
  );
}

export function ChartScreen({ symbol }: { symbol: string }) {
  const [interval, setChartInterval] = useState<ChartInterval>('1D');
  return (
    <ScreenFrame title={symbol}>
      <div className={styles.intervals} role="group" aria-label="Interval">
        {INTERVALS.map((value) => (
          <button
            key={value}
            type="button"
            className={styles.interval}
            aria-pressed={value === interval}
            onClick={() => setChartInterval(value)}
          >
            <Text size={13} tone={value === interval ? 'accent' : 'secondary'}>{value}</Text>
          </button>
        ))}
      </div>
      <ChartView key={`${symbol}:${interval}`} symbol={symbol} interval={interval} />
    </ScreenFrame>
  );
}
