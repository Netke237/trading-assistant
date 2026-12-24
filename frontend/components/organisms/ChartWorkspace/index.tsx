'use client';
import { useEffect, useRef, useState, useCallback, useMemo } from 'react';
import { useSearchParams } from 'next/navigation';
import { api } from '@/lib/api';
import { useChartStore, type IndicatorConfig, type Interval, type ChartType } from '@/lib/chartStore';
import { ChartWSClient, type WSMessage, type ConnectionState } from '@/lib/chartWS';
import { computeAlertIndicatorPoints } from '@/lib/alertIndicators';
import { calcEMA, calcSMA, calcRSI, calcMACD, calcBB, calcATR, calcVWAP, type Candle, type Point } from '@/lib/indicators';
import { calcAnchoredVWAP, calcKeyLevels, calcCrossSignals, calcSignalMarkers, calcVolumeProfile, resample } from '@/lib/chart/overlays';
import { VolumeProfilePrimitive } from '@/lib/chartPrimitives/VolumeProfilePrimitive';
import MtfDashboard from '@/components/organisms/MtfDashboard';
import { buildMtfRow } from '@/lib/chart/mtf';
import type { MtfRow } from '@/types/overlays';
import { useStructureStore } from '@/lib/structureStore';
import type { StructureSignal } from '@/types/structure';
import { useChartAlertStore } from '@/lib/chartAlertStore';
import { browserJudgesInterval, evaluateRules, type RegimeSnapshot } from '@/lib/chartAlertEngine';
import AlertRuleBuilder from '@/components/organisms/AlertRuleBuilder';
import AlertToast from '@/components/organisms/AlertToast';
import ChartClickPopover from '@/components/molecules/ChartClickPopover';
import TextInputPopover from '@/components/molecules/TextInputPopover';
import DrawingEditBar from '@/components/molecules/DrawingEditBar';
import { ConfirmDialog } from '@/components/molecules/ConfirmDialog';
import type { SeriesConfig } from '@/components/organisms/ChartPane';
import ChartPane from '@/components/organisms/ChartPane';
import { mainSeriesId } from '@/lib/chart/mainSeriesId';
import ChartTopBar from '@/components/organisms/ChartTopBar';
import DrawingToolbar from '@/components/organisms/DrawingToolbar';
import IndicatorPanel from '@/components/organisms/IndicatorPanel';
import StructurePanel from '@/components/organisms/StructurePanel';
import { ChartOverlays } from '@/components/organisms/ChartOverlays';
import { ChartLevels } from '@/components/organisms/ChartLevels';
import LevelsPanel from '@/components/organisms/LevelsPanel';
import LevelsButton from '@/components/atoms/LevelsButton';
import { useLevelsStore } from '@/lib/levelsStore';
import { useDailyLevels } from '@/lib/useDailyLevels';
import { useLevelTargets } from '@/lib/levelTargets';
import { buildTargetLines } from '@/lib/chartTargets';
import DrawingOverlays from '@/components/organisms/DrawingOverlays';
import ChartRightPanel, { type DataValues } from '@/components/organisms/ChartRightPanel';
import { useChartDrawings } from '@/lib/chart/useChartDrawings';
import { channelText } from '@/lib/chart/channel';
import { usePortfolioStore } from '@/lib/portfolioStore';
import { buildPaperStockPosition } from '@/lib/paperTrade';
import type { IChartApi, ISeriesApi } from 'lightweight-charts';
import { HistogramSeries, createSeriesMarkers, type Time, type ISeriesMarkersPluginApi } from 'lightweight-charts';
import styles from './ChartWorkspace.module.css';

// ── Indicator computation helpers ─────────────────────────────────────────────

function buildMainSeries(candles: Candle[], indicators: IndicatorConfig[], chartType: ChartType, interval: Interval): SeriesConfig[] {
  const mainType: SeriesConfig['type'] =
    chartType === 'bar'  ? 'Bar'  :
    chartType === 'line' ? 'Line' :
    'Candlestick';

  const mainData: SeriesConfig['data'] = chartType === 'line'
    ? candles.map(c => ({ time: c.time, value: c.close } as Point))
    : candles;

  const series: SeriesConfig[] = [
    { id: mainSeriesId(chartType), type: mainType, data: mainData },
  ];
  for (const ind of indicators) {
    if (ind.pane !== 'main') continue;
    if (ind.type === 'EMA')  series.push({ id: ind.id, type: 'Line', data: calcEMA(candles, ind.params.period ?? 20), color: ind.color });
    if (ind.type === 'SMA')  series.push({ id: ind.id, type: 'Line', data: calcSMA(candles, ind.params.period ?? 20), color: ind.color });
    if (ind.type === 'VWAP' && interval !== '1D' && interval !== '1W') {
      series.push({ id: ind.id, type: 'Line', data: calcVWAP(candles), color: ind.color });
    }
    if (ind.type === 'BB') {
      const bb = calcBB(candles, ind.params.period ?? 20, ind.params.stdDev ?? 2);
      series.push({ id: `${ind.id}-upper`, type: 'Line', data: bb.upper,  color: '#4caf50' }); // green
      series.push({ id: `${ind.id}-mid`,   type: 'Line', data: bb.middle, color: '#2196f3' }); // blue
      series.push({ id: `${ind.id}-lower`, type: 'Line', data: bb.lower,  color: '#f44336' }); // red
    }
    if (ind.type === 'MASUITE') {
      const lens = [ind.params.ma1, ind.params.ma2, ind.params.ma3, ind.params.ma4].filter((n) => n && n > 0);
      const cols = ['#4f8ef7', '#e0a030', '#e0e040', '#e040e0'];
      lens.forEach((len, i) => series.push({ id: `${ind.id}-ma${i}`, type: 'Line', data: calcEMA(candles, len), color: cols[i] }));
    }
    if (ind.type === 'AVWAP') {
      series.push({ id: ind.id, type: 'Line', data: calcAnchoredVWAP(candles, ind.params.anchorMs), color: ind.color });
    }
    if (ind.type === 'KEYLEVELS') {
      const lv = calcKeyLevels(candles, interval);
      const flat = (v: number | null): Point[] => v == null ? [] : candles.map((c) => ({ time: c.time, value: v }));
      if (ind.params.day)  { series.push({ id: `${ind.id}-pdh`, type: 'Line', data: flat(lv.pdh), color: '#808080' }); series.push({ id: `${ind.id}-pdl`, type: 'Line', data: flat(lv.pdl), color: '#808080' }); }
      if (ind.params.week) { series.push({ id: `${ind.id}-pwh`, type: 'Line', data: flat(lv.pwh), color: '#4a90a4' }); series.push({ id: `${ind.id}-pwl`, type: 'Line', data: flat(lv.pwl), color: '#4a90a4' }); }
    }
    if (ind.type === 'HTFLEVELS') {
      const htf = resample(candles, ind.params.tfMin || 240);
      const lastBar = htf[htf.length - 1];
      const flatN = (v: number | undefined): Point[] => v == null ? [] : candles.map((c) => ({ time: c.time, value: v }));
      series.push({ id: `${ind.id}-hh`, type: 'Line', data: flatN(lastBar?.high), color: '#30a060' });
      series.push({ id: `${ind.id}-hl`, type: 'Line', data: flatN(lastBar?.low),  color: '#c04040' });
      series.push({ id: `${ind.id}-hc`, type: 'Line', data: flatN(lastBar?.close), color: '#808080' });
    }
  }
  return series;
}

function buildIndicatorLabels(indicators: IndicatorConfig[]): Record<string, string> {
  const labels: Record<string, string> = {};
  for (const ind of indicators) {
    const period = ind.params?.period;
    const p = period ? `(${period})` : '';
    if (ind.type === 'SMA')  labels[ind.id] = `SMA${p}`;
    if (ind.type === 'EMA')  labels[ind.id] = `EMA${p}`;
    if (ind.type === 'VWAP') labels[ind.id] = 'VWAP';
    if (ind.type === 'RSI')  labels[ind.id] = `RSI${p}`;
    if (ind.type === 'ATR')  labels[ind.id] = `ATR${p}`;
    if (ind.type === 'BB') {
      labels[`${ind.id}-upper`] = 'BB Upper';
      labels[`${ind.id}-mid`]   = 'BB Mid';
      labels[`${ind.id}-lower`] = 'BB Lower';
    }
    if (ind.type === 'MACD') {
      labels[`${ind.id}-line`] = 'MACD';
      labels[`${ind.id}-sig`]  = 'Signal';
      labels[`${ind.id}-hist`] = 'Histogram';
    }
    if (ind.type === 'VOL') labels[`${ind.id}-vol`] = 'Volume';
  }
  return labels;
}

function buildSubSeries(candles: Candle[], ind: IndicatorConfig): SeriesConfig[] {
  if (ind.type === 'VOL')  return [{ id: `${ind.id}-vol`,  type: 'Histogram', data: candles.map(c => ({ time: c.time, value: c.volume })), color: ind.color }];
  if (ind.type === 'RSI')  return [{ id: `${ind.id}-rsi`,  type: 'Line',      data: calcRSI(candles, ind.params.period ?? 14), color: ind.color }];
  if (ind.type === 'ATR')  return [{ id: `${ind.id}-atr`,  type: 'Line',      data: calcATR(candles, ind.params.period ?? 14), color: ind.color }];
  if (ind.type === 'MACD') {
    const m = calcMACD(candles, ind.params.fast ?? 12, ind.params.slow ?? 26, ind.params.signal ?? 9);
    return [
      { id: `${ind.id}-line`, type: 'Line',      data: m.macd,      color: ind.color },
      { id: `${ind.id}-sig`,  type: 'Line',      data: m.signal,    color: '#e0a030' },
      { id: `${ind.id}-hist`, type: 'Histogram', data: m.histogram, color: '#4a4a6a' },
    ];
  }
  return [];
}


// ── Component ─────────────────────────────────────────────────────────────────

const NO_SIGNALS: StructureSignal[] = [];

const rid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 6);

export default function ChartWorkspace() {
  const params = useSearchParams();
  const { symbol, interval, chartType, activeIndicators, setSymbol, setInterval } = useChartStore();
  const paneLayoutsByCount = useChartStore((s) => s.paneLayoutsByCount);
  const setPaneRatios = useChartStore((s) => s.setPaneRatios);
  const subPaneCount = activeIndicators.filter((i) => i.pane === 'sub').length;
  const paneCount = 1 + subPaneCount;
  const paneRatios = useMemo(() => paneLayoutsByCount[paneCount], [paneLayoutsByCount, paneCount]);
  const handlePaneRatiosChange = useCallback(
    (ratios: number[]) => { setPaneRatios(ratios.length, ratios); },
    [setPaneRatios],
  );
  const [candles, setCandles] = useState<Candle[]>([]);
  // CHART-LEVELS-ATR D13: the symbol the current `candles` belong to (set with them).
  const [candlesSymbol, setCandlesSymbol] = useState<string | null>(null);
  const [showIndicators, setShowIndicators] = useState(false);
  const [showStructure, setShowStructure] = useState(false);
  const [showLevels, setShowLevels] = useState(false);
  const [showAlerts, setShowAlerts] = useState(false);
  const [clickPopover, setClickPopover] = useState<{ kind: 'alert' | 'buy'; price: number; time: number } | null>(null);
  const [prefillPrice, setPrefillPrice] = useState<number | null>(null);
  const [buyQty, setBuyQty] = useState(1);
  const [crosshair, setCrosshair] = useState<DataValues>({ time: null, indicators: {} });
  const [connState, setConnState] = useState<ConnectionState>('connecting');
  const [chartApi, setChartApi] = useState<IChartApi | null>(null);
  const [mainSeries, setMainSeries] = useState<ISeriesApi<'Candlestick'> | null>(null);
  const [showRegime, setShowRegime] = useState(false);
  const [regimeModel, setRegimeModel] = useState<'OMM' | 'HMM'>('OMM');
  const regimeSeriesRef = useRef<ISeriesApi<'Histogram'> | null>(null);
  const regimeDataRef = useRef<Array<{ time: string; state: string }>>([]);
  const [wsError, setWsError] = useState<string | null>(null);
  const wsRef = useRef<ChartWSClient | null>(null);
  const chartApiRef = useRef<IChartApi | null>(null);
  const mainSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const handleSeriesReady = useCallback(
    (chart: IChartApi, series: ISeriesApi<'Candlestick'>) => {
      chartApiRef.current = chart;
      mainSeriesRef.current = series;
      setChartApi(chart);
      setMainSeries(series);
    },
    // chartApiRef and mainSeriesRef are stable refs — no deps needed
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  const vpPrimRef = useRef<VolumeProfilePrimitive | null>(null);
  const markersApiRef = useRef<ISeriesMarkersPluginApi<Time> | null>(null);

  const candleTimes = useMemo(
    () => candles.map((c) => (typeof c.time === 'number' ? c.time : Number(c.time))).filter(Number.isFinite),
    [candles],
  );

  const {
    drawingTool,
    setDrawingTool,
    drawingColor,
    setDrawingColor,
    textDraft,
    textDraftInitial,
    saveTextDraft,
    cancelTextDraft,
    clearDrawings,
    clearConfirm,
    confirmClearDrawings,
    cancelClearDrawings,
    drawingsHidden,
    toggleDrawingsHidden,
    filteredDrawings,
    selectedDrawing,
    updateSelectedDrawing,
    editSelectedText,
    duplicateSelectedDrawing,
    deleteSelectedDrawing,
    toX: drawingToX,
    measureLabel,
  } = useChartDrawings({
    chartApi,
    mainSeries,
    symbol,
    interval,
    candleTimes,
    onToolPopover: setClickPopover,
  });

  const structureVisible = useStructureStore((s) => s.structureVisible);
  const structureVisibility = useStructureStore((s) => s.visibility);

  // Map UI interval to backend interval for WS + store key consistency
  const backendInterval =
    interval === '1D' ? 'daily' :
    interval === '1W' ? 'weekly' :
    interval;

  const structureSignals = useStructureStore((s) => s.signals[`${symbol}:${backendInterval}`] ?? NO_SIGNALS);
  // CHART-LEVELS-ATR: daily zones + ATR lines; useLevelTargets clears multiples on a symbol change.
  const livePrice = candles.length > 0 ? candles[candles.length - 1].close : null;
  const levels = useDailyLevels(symbol, livePrice, candlesSymbol);
  const { targets: levelTargets, entryAnchor } = useLevelTargets(symbol, levels, livePrice);
  const hiddenLevelLines = useMemo(
    () => buildTargetLines(levels, livePrice, levelTargets).hiddenCount,
    [levels, livePrice, levelTargets],
  );
  const levelsTitle = useMemo(() => {
    const lineNote = hiddenLevelLines > 0
      ? ` · ${hiddenLevelLines} ${hiddenLevelLines === 1 ? 'line' : 'lines'} hidden`
      : '';
    if (levels.status !== 'ok') return `levels unavailable (${levels.reason})${lineNote}`;
    return `${levels.hiddenCount} ${levels.hiddenCount === 1 ? 'zone' : 'zones'} hidden${lineNote}`;
  }, [levels, hiddenLevelLines]);
  const levelsHydrated = useLevelsStore((s) => s.hydrated);
  const levelsVisible = useLevelsStore((s) => s.levelsVisible);

  // Deep-link: read ?symbol= and ?interval= query params once on mount
  useEffect(() => {
    const sym = params?.get('symbol');
    const iv  = params?.get('interval');
    if (sym) setSymbol(sym.toUpperCase());
    if (iv)  setInterval(iv as Interval);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []); // intentionally run only once on mount

  // Sync alert rules from backend on mount
  useEffect(() => {
    useChartAlertStore.getState().syncRules();
  }, []);

  // On intraday charts the model toggle is irrelevant — always use intraday HMM.
  // Using effectiveRegimeModel in the dep array prevents a pointless re-fetch+flash
  // when the user clicks OMM↔HMM while viewing a sub-daily interval.
  const effectiveRegimeModel = interval !== '1D' && interval !== '1W' ? 'HMM' : regimeModel;

  // Regime background overlay
  useEffect(() => {
    const chart = chartApi;
    if (!chart) return;

    if (regimeSeriesRef.current) {
      try { chart.removeSeries(regimeSeriesRef.current); } catch { /* already removed */ }
      regimeSeriesRef.current = null;
    }

    if (!showRegime) {
      regimeDataRef.current = [];
      return;
    }

    let cancelled = false;
    const isIntraday = interval !== '1D' && interval !== '1W';

    const STATE_COLOR: Record<string, string> = {
      // OMM + daily directional HMM states
      Bull:             'rgba(38,166,154,0.18)',
      Bear:             'rgba(239,83,80,0.18)',
      Choppy:           'rgba(251,192,45,0.12)',
      Sideways:         'rgba(251,192,45,0.12)',
      // Intraday HMM states
      Trending:         'rgba(38,166,154,0.18)',
      'Mean-reverting': 'rgba(120,86,210,0.14)',
    };

    async function loadRegime() {
      try {
        const rawData: Array<{ time: string; state: string }> = isIntraday
          ? await api.getIntradayRegimeSeries(symbol, interval)
          : await api.getRegimeSeries(symbol, undefined, effectiveRegimeModel);

        if (cancelled || !chart) return;

        regimeDataRef.current = rawData;

        const rs = chart.addSeries(HistogramSeries, {
          priceScaleId: 'regime',
          lastValueVisible: false,
          priceLineVisible: false,
          color: 'rgba(128,128,128,0.1)',
        }, 0);

        chart.priceScale('regime').applyOptions({
          visible: false,
          scaleMargins: { top: 0, bottom: 0 },
        });

        rs.setData(rawData.map(d => ({
          time: d.time as Time,
          value: 1,
          color: STATE_COLOR[d.state] ?? 'rgba(128,128,128,0.10)',
        })));

        regimeSeriesRef.current = rs;
      } catch {
        // regime data unavailable — silent fail
      }
    }

    loadRegime();
    return () => {
      cancelled = true;
      // Remove the series on cleanup (effect re-run or unmount)
      if (regimeSeriesRef.current) {
        try { chart.removeSeries(regimeSeriesRef.current); } catch { /* chart may already be destroyed */ }
        regimeSeriesRef.current = null;
      }
    };
  }, [showRegime, effectiveRegimeModel, symbol, interval, chartApi]);

  // Connect/reconnect WebSocket when symbol or interval changes
  useEffect(() => {
    wsRef.current?.destroy();

    const client = new ChartWSClient(symbol, backendInterval);
    client.onStateChange(setConnState);
    const unsubscribe = client.onMessage((msg: WSMessage) => {
      if (msg.type === 'history') {
        setCandles(msg.candles);
        setCandlesSymbol(symbol);
        setWsError(null);
      }
      if (msg.type === 'error') {
        setWsError(msg.message ?? 'Connection error');
      }
      if (msg.type === 'tick') {
        setCandles(prev => {
          if (!prev.length) return prev;
          const last = prev[prev.length - 1];
          if (last.time === msg.data.timestamp) {
            return [
              ...prev.slice(0, -1),
              { ...last, close: msg.data.price, high: Math.max(last.high, msg.data.price), low: Math.min(last.low, msg.data.price), volume: last.volume + msg.data.volume },
            ];
          }
          return [...prev, { time: msg.data.timestamp, open: msg.data.price, high: msg.data.price, low: msg.data.price, close: msg.data.price, volume: msg.data.volume }];
        });
      }
      if (msg.type === 'structure') {
        const key = `${msg.symbol}:${msg.interval}`;
        useStructureStore.getState().setSignals(key, msg.signals);
      }
      if (msg.type === 'alert_triggered') {
        // skipApiSync=true: backend already persisted this entry and sent
        // email/telegram notifications. Re-posting would create a duplicate
        // DB row and fire double notifications.
        useChartAlertStore.getState().addHistory(msg.entry, true);
        // P4a A4: the backend already wrote last_triggered_at for this fire;
        // record it locally only (the old full PUT could overwrite a server edit).
        useChartAlertStore.getState().stampRuleTriggered(msg.entry.rule_id, msg.entry.triggered_at, { persist: false });
        useChartAlertStore.getState().pushToast({
          id: msg.entry.id,
          message: `${msg.entry.symbol} \u00b7 ${msg.entry.reason}`,
          timestamp: Date.now(),
        });
      }
    });
    client.connect();
    wsRef.current = client;

    return () => {
      unsubscribe();
      client.destroy();
    };
  }, [symbol, interval]);

  // Alert evaluation on candle-close
  const prevCandleCount = useRef(candles.length);
  useEffect(() => {
    // CHART-WS-1D-1W-RULES: 1D/1W rules are judged by the backend only.
    if (candles.length > prevCandleCount.current && prevCandleCount.current > 0 && browserJudgesInterval(interval)) {
      const closedCandle = candles[prevCandleCount.current - 1];
      const alertRules = useChartAlertStore.getState().rules.filter(
        r => r.symbol === symbol && r.interval === interval
      );
      if (alertRules.length > 0) {
        const indicatorPoints = computeAlertIndicatorPoints(candles, alertRules.flatMap(r => r.group.conditions));
        const regimeEntry = regimeDataRef.current.find(
          (d) => d.time === String(closedCandle.time),
        );
        const _isIntraday = interval !== '1D' && interval !== '1W';
        const currentRegime: RegimeSnapshot | null = regimeEntry
          ? { state: regimeEntry.state, model: _isIntraday ? 'HMM' : regimeModel }
          : null;
        const triggered = evaluateRules(
          alertRules,
          closedCandle,
          candles,
          indicatorPoints,
          structureSignals,
          new Date(),
          symbol,
          interval,
          currentRegime,
        );
        for (const history of triggered) {
          useChartAlertStore.getState().addHistory(history);
          // P4a A4: a browser-side fire -- nothing else writes this stamp to
          // the server, so PATCH it (only the stamp, never the whole rule).
          useChartAlertStore.getState().stampRuleTriggered(history.rule_id, history.triggered_at, { persist: true });
          useChartAlertStore.getState().pushToast({
            id: history.id,
            message: `${history.symbol} · ${history.reason}`,
            timestamp: Date.now(),
          });
        }
      }
    }
    prevCandleCount.current = candles.length;
  }, [candles.length, symbol, interval, activeIndicators, structureSignals]);

  const candlesRef = useRef(candles);
  useEffect(() => { candlesRef.current = candles; }, [candles]);

  const handleCrosshair = useCallback((time: string | null, values: Record<string, number>) => {
    if (!time) { setCrosshair({ time: null, indicators: {} }); return; }
    const last = candlesRef.current.find(c => c.time === time);
    setCrosshair({
      time,
      open:   last?.open,
      high:   last?.high,
      low:    last?.low,
      close:  last?.close,
      volume: last?.volume,
      indicators: values,
    });
  }, []);

  const allSeries = useMemo(() => {
    const main = buildMainSeries(candles, activeIndicators, chartType, interval); // pane 0
    const subs: SeriesConfig[] = [];
    let pane = 1;
    for (const ind of activeIndicators.filter((i) => i.pane === 'sub')) {
      for (const s of buildSubSeries(candles, ind)) subs.push({ ...s, paneIndex: pane });
      pane += 1;
    }
    return [...main, ...subs];
  }, [candles, activeIndicators, chartType, interval]);

  const indicatorLabels = useMemo(
    () => buildIndicatorLabels(activeIndicators),
    [activeIndicators],
  );

  const mtfRows: MtfRow[] = useMemo(
    () => activeIndicators.some((i) => i.type === 'MTF') ? [buildMtfRow(interval, candles, 14)] : [],
    [activeIndicators, interval, candles],
  );

  // Reset markers plugin ref when series changes (chart-type switch).
  // Separate from the markers+VP effect to avoid resetting on candle ticks.
  useEffect(() => {
    markersApiRef.current = null;
  }, [mainSeries]);

  useEffect(() => {
    const series = mainSeries;
    if (!series) return;
    // markers
    const markers: { time: Time; position: 'aboveBar' | 'belowBar'; color: string; shape: 'arrowUp' | 'arrowDown'; text: string }[] = [];
    for (const ind of activeIndicators) {
      if (ind.type === 'XSIGNAL') for (const m of calcCrossSignals(candles, ind.params.emaLen, ind.params.smaLen)) markers.push({ time: m.time as Time, position: m.position, color: m.color, shape: m.shape, text: m.text });
      if (ind.type === 'SIGNALS') for (const m of calcSignalMarkers(candles, ind.params.fast, ind.params.slow, ind.params.rsi)) markers.push({ time: m.time as Time, position: m.position, color: m.color, shape: m.shape, text: m.text });
    }
    markers.sort((a, b) => Number(a.time) - Number(b.time));
    if (!markersApiRef.current) markersApiRef.current = createSeriesMarkers(series, []);
    markersApiRef.current.setMarkers(markers);
    // volume profile
    if (vpPrimRef.current) { try { series.detachPrimitive(vpPrimRef.current); } catch { /* ignore */ } vpPrimRef.current = null; }
    const vpCfg = activeIndicators.find((i) => i.type === 'VPROFILE');
    if (vpCfg) {
      const vp = calcVolumeProfile(candles, vpCfg.params.lookback, vpCfg.params.rows);
      vpPrimRef.current = new VolumeProfilePrimitive(vp);
      series.attachPrimitive(vpPrimRef.current);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [candles, activeIndicators, mainSeries]);

  return (
    <div className={styles.workspace}>
      <ChartTopBar
        onToggleIndicators={() => setShowIndicators(v => !v)}
        onToggleStructure={() => setShowStructure(v => !v)}
        onToggleAlerts={() => setShowAlerts(v => !v)}
        onToggleRegime={() => setShowRegime(v => !v)}
        showRegime={showRegime}
        regimeModel={regimeModel}
        onSetRegimeModel={setRegimeModel}
        connState={connState}
        wsError={wsError}
        levelsButton={
          <LevelsButton
            onClick={() => setShowLevels(v => !v)}
            disabled={!levelsHydrated}
            active={levelsVisible}
            title={levelsTitle}
          />
        }
      />
      {showIndicators && <IndicatorPanel onClose={() => setShowIndicators(false)} />}
      <div className={styles.body}>
        <DrawingToolbar active={drawingTool} onChange={setDrawingTool} onClear={clearDrawings} color={drawingColor} onColorChange={setDrawingColor} drawingsHidden={drawingsHidden} onToggleHidden={toggleDrawingsHidden} />
        <div className={styles.charts}>
          <div className={styles.mainPane}>
            <ChartPane
              series={allSeries}
              onCrosshairMove={handleCrosshair}
              chartApiRef={chartApiRef}
              mainSeriesRef={mainSeriesRef}
              onSeriesReady={handleSeriesReady}
              paneRatios={paneRatios}
              onPaneRatiosChange={handlePaneRatiosChange}
            />
            <ChartOverlays
              chart={chartApi}
              mainSeries={mainSeries}
              signals={structureSignals}
              visibility={structureVisibility}
              visible={structureVisible}
            />
            <ChartLevels chart={chartApi} mainSeries={mainSeries} levels={levels} livePrice={livePrice} targets={levelTargets} visible={levelsVisible} />
            <DrawingOverlays
              chart={chartApi}
              mainSeries={mainSeries}
              drawings={filteredDrawings}
              selectedDrawing={selectedDrawing}
              toX={drawingToX}
              measureLabel={measureLabel}
            />
            {selectedDrawing && (
              <DrawingEditBar
                drawing={selectedDrawing}
                onColorChange={(color) => updateSelectedDrawing({ color })}
                onWidthChange={(width) => updateSelectedDrawing({ width })}
                onEditText={editSelectedText}
                onDuplicate={duplicateSelectedDrawing}
                onDelete={deleteSelectedDrawing}
                onToggleLock={() => updateSelectedDrawing({ locked: !selectedDrawing.locked })}
                onExtendRightChange={(on) => updateSelectedDrawing({ text: channelText(on) })}
              />
            )}
            {mtfRows.length > 0 && <MtfDashboard rows={mtfRows} />}
            {showStructure && <StructurePanel onClose={() => setShowStructure(false)} />}
            {showLevels && (
              <LevelsPanel symbol={symbol} levels={levels} livePrice={livePrice} targets={levelTargets} entryAnchor={entryAnchor} onClose={() => setShowLevels(false)} />
            )}
          </div>
        </div>
        <ChartRightPanel crosshairData={crosshair} symbol={symbol} structureSignals={structureSignals} indicatorLabels={indicatorLabels} />
      </div>
      {showAlerts && (
        <AlertRuleBuilder
          onClose={() => { setShowAlerts(false); setPrefillPrice(null); }}
          prefill={prefillPrice != null ? { price: prefillPrice } : null}
        />
      )}
      {clickPopover && clickPopover.kind === 'alert' && (
        <ChartClickPopover
          kind="alert"
          price={clickPopover.price}
          qty={1}
          onCancel={() => setClickPopover(null)}
          onConfirm={() => { setPrefillPrice(clickPopover.price); setShowAlerts(true); setClickPopover(null); }}
        />
      )}
      {clickPopover && clickPopover.kind === 'buy' && (
        <ChartClickPopover
          kind="buy"
          price={clickPopover.price}
          qty={buyQty}
          onQty={setBuyQty}
          onCancel={() => setClickPopover(null)}
          onConfirm={() => {
            const price = clickPopover.price;
            const qty = buyQty;
            // This toast is the FAST path — it only renders if the user is still
            // on a page mounting ChartWorkspace (this toast lives in AlertToast,
            // mounted here) when the POST resolves. If they navigate away first,
            // the toast never shows, but nothing is lost, for either outcome —
            // just via two DIFFERENT backstops:
            //  - rejected: addPosition already set portfolioStore's lastSyncError
            //    synchronously, which the Portfolio page's banner renders
            //    independently of navigation (Step 7's handleSubmit relies on
            //    that same synchronous-on-resolution guarantee from its own
            //    addPosition() call, not on reading lastSyncError itself).
            //  - pending:  the row stays 'pending' in local state and is
            //    auto-retried by syncFromBackend's poll (~30s) — it either lands
            //    silently (promoted to synced) or, if THAT retry is also
            //    rejected, surfaces via lastSyncError at that point instead.
            // (StockPositionCard and StockSendDialog now handle res.status ===
            // 'pending' too — StockPositionCard shows a "Queued — will sync" state,
            // StockSendDialog keeps the dialog open with a per-row queued note.)
            // Chart-click buy popover has no direction context to draw from — it's a
            // manual point-and-click entry, always long (there is no "sell"/"short"
            // popover kind; see ChartClickPopover's `kind: 'alert' | 'buy'` above).
            void usePortfolioStore.getState().addPosition(buildPaperStockPosition(symbol, price, qty, 'Bullish')).then((res) => {
              if (res.status === 'rejected') {
                useChartAlertStore.getState().pushToast({
                  id: `add-position-rejected-${rid()}`,
                  message: `${symbol} was not saved: ${res.detail ?? 'rejected by the backend'}`,
                  timestamp: Date.now(),
                });
              } else if (res.status === 'pending') {
                useChartAlertStore.getState().pushToast({
                  id: `add-position-pending-${rid()}`,
                  message: `${symbol} queued — backend unreachable, will sync automatically.`,
                  timestamp: Date.now(),
                });
              }
            });
            setClickPopover(null);
          }}
        />
      )}
      {textDraft && (
        <TextInputPopover
          initial={textDraftInitial}
          onSave={saveTextDraft}
          onCancel={cancelTextDraft}
        />
      )}
      {clearConfirm && (
        <ConfirmDialog
          title={clearConfirm.title}
          confirmLabel={clearConfirm.kept > 0 ? 'Remove' : 'Remove all'}
          onConfirm={confirmClearDrawings}
          onCancel={cancelClearDrawings}
        />
      )}
      <AlertToast />
    </div>
  );
}
