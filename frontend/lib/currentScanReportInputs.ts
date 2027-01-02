import { useScanStore } from './scanStore';
import { useUniverseStore } from './universeStore';
import { useWatchlistStore } from './watchlistStore';
import { useSettingsStore } from './settingsStore';
import { useScanParamsStore } from './scanParamsStore';
import { useRiskStore, readyLimits } from './riskStore';
import { buildOptionsScanRequestBody } from './resolveOptionsScanRequest';
import { buildStockScanRequestBody } from './resolveStockScanRequest';
import { presetByKey, resolveParamsHorizon, tunedParamsHorizon, readHorizon } from './horizonPresets';
import { resolveUniverseSymbols } from './universeResolution';
import type { ScanReportCategory } from './scanReports';

/** Read controls through the same pure request builders used at dispatch. Never mutates trading state. */
export function useCurrentScanReportInputs(category: ScanReportCategory): Record<string, unknown> | undefined {
    const scan = useScanStore();
    const universe = useUniverseStore();
    const watch = useWatchlistStore();
    const settings = useSettingsStore();
    const params = useScanParamsStore();
    const risk = useRiskStore();
    const context = scan.context;
    // Comparison is read-only: malformed saved settings must not prevent
    // durable report inspection or bypass the scan path's own refusal.
    try {
        const activePick = universe.pick;
        const symbols = resolveUniverseSymbols(activePick, universe.customRaw, watch.added);
        if (category === 'options') {
            const preset = context?.horizonPreset ?? 'Swing';
            const holdMax = context?.holdMax ?? presetByKey('Swing').holdMax;
            const holdMin = context?.holdMin ?? presetByKey('Swing').holdMin;
            const horizonSettings = readHorizon({ horizonPreset: preset, holdMin, holdMax });
            return { ...buildOptionsScanRequestBody({ horizonSettings, universe: symbols, direction: context?.direction ?? 'Bullish', horizon: presetByKey(resolveParamsHorizon(preset, holdMax)).scoringHorizon, horizonPreset: preset, holdMinDays: holdMin, holdMaxDays: holdMax, minPriceRaw: universe.minPriceRaw, maxPriceRaw: universe.maxPriceRaw, minCapRaw: universe.minCapRaw, maxCapRaw: universe.maxCapRaw, capUnit: universe.capUnit, scanOverrides: scan.scanOverrides, confidenceGate: settings.confidenceGate, fundamentalsGate: settings.fundamentalsGate, shortlistMaxCandidates: settings.shortlistMaxCandidates, spreads: settings.spreads }) };
        }
        if (category === 'stocks') {
            // No scan request is described from placeholder limits.
            const ready = readyLimits(risk);
            if (!ready) return undefined;
            const contract = context ? readHorizon(context) : undefined;
            return { ...buildStockScanRequestBody({ horizonSettings: contract, universe: symbols, direction: context?.direction ?? 'Bullish', horizon: contract?.scoringHorizon ?? (context?.horizon ?? 'Swing').split(' ')[0], strategy: scan.activeStrategy ?? 'pullback_ema', params, paramsHorizon: contract ? contract.tunedParamsHorizon : context ? tunedParamsHorizon(context.horizonPreset, context.holdMax) : null, requireReversal: (scan.scanOverrides.pullback_require_reversal as boolean | undefined) ?? false, scanOverrides: scan.scanOverrides, confidenceGate: settings.confidenceGate, accountSize: ready.portfolioValue, riskPct: ready.maxLossPerTradePct, holdMinDays: context?.holdMin, holdMaxDays: context?.holdMax, minPriceRaw: universe.minPriceRaw, maxPriceRaw: universe.maxPriceRaw, minCapRaw: universe.minCapRaw, maxCapRaw: universe.maxCapRaw, capUnit: universe.capUnit }) };
        }
    }
    catch {
        return undefined;
    }
    return undefined;
}
