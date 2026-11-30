/*
 * RiskPanel — dashboard bento card showing portfolio risk metrics.
 * Reads from riskStore and portfolioStore. Auto-computes metrics on mount.
 */

'use client';

import { useEffect } from 'react';
import { Text, Data } from '@/components/primitives';
import { RiskBadge } from '@/components/atoms/RiskBadge';
import { Tooltip } from '@/components/atoms/Tooltip';
import { riskStatusTooltip } from '@/lib/statusTooltips';
import { useRiskStore, RISK_UNAVAILABLE_MESSAGE } from '@/lib/riskStore';
import { usePortfolioStore } from '@/lib/portfolioStore';
import styles from './RiskPanel.module.css';

export function RiskPanel() {
  const positions = usePortfolioStore((s) => s.positions);
  const metrics = useRiskStore((s) => s.metrics);
  const limits = useRiskStore((s) => s.limits);
  const computeMetrics = useRiskStore((s) => s.computeMetrics);
  const riskReady = useRiskStore((s) => s.riskStatus === 'ready');

  useEffect(() => {
    computeMetrics(positions);
  }, [positions, computeMetrics]);

  // MOBILE-P0 T3b: no exposure figure, tone or verdict without the backend's limits.
  if (!riskReady) {
    return (
      <div className={styles.wrap}>
        <Text size={12} tone="caution">{RISK_UNAVAILABLE_MESSAGE}</Text>
      </div>
    );
  }

  return (
    <div className={styles.wrap}>
      <div className={styles.grid}>
        {/* STOCK-SENDS: options and stocks each against their own caps. */}
        <Stat
          label="Option exposure"
          value={`${(metrics.totalExposurePct * 100).toFixed(1)}%`}
          tone={metrics.totalExposurePct > limits.maxTotalExposurePct ? 'reject' : metrics.totalExposurePct > limits.maxTotalExposurePct * 0.8 ? 'caution' : 'pass'}
          tooltip={riskStatusTooltip(metrics, limits, 'exposure')}
        />
        <Stat
          label="Positions"
          value={`${metrics.concurrentPositions} / ${limits.maxConcurrentPositions}`}
          tone={metrics.concurrentPositions >= limits.maxConcurrentPositions ? 'reject' : metrics.concurrentPositions >= Math.floor(limits.maxConcurrentPositions * 0.8) ? 'caution' : 'pass'}
          tooltip={riskStatusTooltip(metrics, limits, 'positions')}
        />
        <Stat
          label="Largest option"
          value={`${(metrics.largestConcentrationPct * 100).toFixed(1)}% ${metrics.largestConcentrationSymbol}`}
          tone={metrics.largestConcentrationPct > limits.maxSingleTradeExposurePct ? 'reject' : metrics.largestConcentrationPct > limits.maxSingleTradeExposurePct * 0.8 ? 'caution' : 'pass'}
          tooltip={riskStatusTooltip(metrics, limits, 'concentration')}
        />
        <Stat
          label="Stock exposure"
          value={`${(metrics.stockExposurePct * 100).toFixed(1)}%`}
          tone={metrics.stockExposurePct > limits.maxTotalStockExposurePct ? 'reject' : metrics.stockExposurePct > limits.maxTotalStockExposurePct * 0.8 ? 'caution' : 'pass'}
          tooltip={riskStatusTooltip(metrics, limits, 'stockExposure')}
        />
        <Stat
          label="Largest stock"
          value={`${(metrics.largestStockConcentrationPct * 100).toFixed(1)}% ${metrics.largestStockConcentrationSymbol}`}
          tone={metrics.largestStockConcentrationPct > limits.maxSingleStockPositionPct ? 'reject' : metrics.largestStockConcentrationPct > limits.maxSingleStockPositionPct * 0.8 ? 'caution' : 'pass'}
          tooltip={riskStatusTooltip(metrics, limits, 'stockConcentration')}
        />
        <Stat
          label="Daily"
          value={`${metrics.dailyRecommendations} / ${limits.maxDailyRecommendations}`}
          tone={metrics.dailyRecommendations >= limits.maxDailyRecommendations ? 'reject' : metrics.dailyRecommendations >= Math.floor(limits.maxDailyRecommendations * 0.8) ? 'caution' : 'pass'}
          tooltip={riskStatusTooltip(metrics, limits, 'daily')}
        />
      </div>
      <div className={styles.status}>
        <RiskBadge status={metrics.status} label={metrics.status} tooltip={riskStatusTooltip(metrics, limits)} />
      </div>
    </div>
  );
}

function Stat({
  label,
  value,
  tone,
  tooltip,
}: {
  label: string;
  value: string;
  tone?: 'pass' | 'caution' | 'reject';
  tooltip?: string;
}) {
  const stat = (
    <div className={styles.stat}>
      <Text size={11} tone="secondary">{label}</Text>
      <Data size={16} weight={500} tone={tone}>{value}</Data>
    </div>
  );
  return tooltip ? <Tooltip text={tooltip}>{stat}</Tooltip> : stat;
}
