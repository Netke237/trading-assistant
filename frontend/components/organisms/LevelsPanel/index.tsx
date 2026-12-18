'use client';
/**
 * Levels panel on /chart (CHART-LEVELS-ATR T4). Plan:
 * docs/superpowers/plans/2026-12-09-chart-levels-atr-targets-plan.md, Design item 6.
 *
 * - On/off toggle for the zones and lines (levelsStore.levelsVisible).
 * - Settings popover for levelsStore.settings; the store rejects values out of
 *   range, and the field then shows the stored value again.
 * - Status: "levels unavailable (<reason>)" when useDailyLevels is not ok;
 *   otherwise the hidden-zone count (D4). Lines that cannot be drawn are
 *   counted with buildTargetLines, the same function ChartLevels draws from.
 * - "+ ATR line": a multiple (1, 2, 3 or custom, finite, above 0, at most 20)
 *   from the last daily close or the entry price, or a typed price checked by
 *   validateTypedPrice (D6, D14). The entry option appears only when
 *   `entryAnchor` is not null (see entryAnchorFor in lib/levelTargets.ts).
 * - The symbol's entries with a remove button each and a "saved" mark on
 *   typed prices (D8). At 4 entries (saved + multiples, D7) the form is
 *   disabled with a note.
 * Every control that writes to the store is disabled until it is hydrated (D15).
 */
import { useState } from 'react';
import { Text } from '@/components/primitives/Text';
import { Data } from '@/components/primitives/Data';
import { buildTargetLines, type TargetLineInput } from '@/components/organisms/ChartLevels';
import { normalizeSymbolKey, validateMultiple, validateTypedPrice } from '@/lib/chartTargets';
import {
  MAX_ENTRIES_PER_SYMBOL,
  useLevelsStore,
  type LevelSettings,
  type LineAnchor,
} from '@/lib/levelsStore';
import type { DailyLevels } from '@/lib/useDailyLevels';
import styles from './LevelsPanel.module.css';

const SETTING_FIELDS: { key: keyof LevelSettings; label: string }[] = [
  { key: 'pivotSide', label: 'Bars each side' },
  { key: 'clusterAtr', label: 'Cluster width (ATR)' },
  { key: 'minPivots', label: 'Pivots per zone' },
  { key: 'halfLifeBars', label: 'Half-life (bars)' },
  { key: 'windowAtr', label: 'Window (ATR)' },
  { key: 'shownPerSide', label: 'Zones per side' },
];

const MULTIPLE_ERROR = 'multiple must be above 0 and at most 20';

interface Props {
  symbol: string;
  levels: DailyLevels;
  livePrice: number | null;
  /** The same memoised inputs ChartLevels draws. */
  targets: TargetLineInput[];
  /** Entry-price anchor, or null when no valid entry exists for the symbol. */
  entryAnchor: number | null;
  onClose: () => void;
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? '' : 's'}`;
}

export default function LevelsPanel({ symbol, levels, livePrice, targets, entryAnchor, onClose }: Props) {
  const hydrated = useLevelsStore(s => s.hydrated);
  const levelsVisible = useLevelsStore(s => s.levelsVisible);
  const settings = useLevelsStore(s => s.settings);
  const savedTargets = useLevelsStore(s => s.savedTargets);
  const allLines = useLevelsStore(s => s.lines);

  const [showSettings, setShowSettings] = useState(false);
  const [drafts, setDrafts] = useState<Partial<Record<keyof LevelSettings, string>>>({});
  const [multipleChoice, setMultipleChoice] = useState('1');
  const [customMultiple, setCustomMultiple] = useState('');
  const [anchor, setAnchor] = useState<LineAnchor>('close');
  const [priceText, setPriceText] = useState('');
  const [error, setError] = useState<string | null>(null);

  const key = normalizeSymbolKey(symbol);
  const saved = key === null ? [] : savedTargets[key] ?? [];
  const lines = key === null ? [] : allLines.filter(l => l.symbol === key);
  const full = saved.length + lines.length >= MAX_ENTRIES_PER_SYMBOL;
  const formDisabled = !hydrated || key === null || full || levels.status !== 'ok';
  const effectiveAnchor: LineAnchor = anchor === 'entry' && entryAnchor !== null ? 'entry' : 'close';
  const hiddenLines = buildTargetLines(levels, livePrice, targets).hiddenCount;

  const applySetting = (k: keyof LevelSettings) => {
    const text = drafts[k];
    if (text !== undefined && text.trim() !== '') {
      useLevelsStore.getState().setSettings({ [k]: Number(text) });
    }
    setDrafts(d => {
      const next = { ...d };
      delete next[k];
      return next;
    });
  };

  const addMultiple = () => {
    if (formDisabled || key === null) return;
    const text = multipleChoice === 'custom' ? customMultiple.trim() : multipleChoice;
    const k = text === '' ? NaN : Number(text);
    if (!validateMultiple(k)) { setError(MULTIPLE_ERROR); return; }
    const ok = useLevelsStore.getState().addLine(key, k, effectiveAnchor);
    setError(ok ? null : 'line not added');
  };

  const addPrice = () => {
    if (formDisabled || key === null || levels.status !== 'ok') return;
    const res = validateTypedPrice(priceText, levels.lastDailyClose);
    if (!res.ok) { setError(res.reason); return; }
    if (saved.includes(res.price)) { setError('price already saved'); return; }
    const ok = useLevelsStore.getState().addSavedTarget(key, res.price);
    if (ok) { setPriceText(''); setError(null); } else { setError('price not saved'); }
  };

  return (
    <div className={styles.panel}>
      <div className={styles.header}>
        <Text size={13} weight={500} tone="primary" className={styles.title}>Levels</Text>
        <button
          className={`${styles.toggle} ${levelsVisible ? styles.toggleOn : ''}`}
          onClick={() => useLevelsStore.getState().toggleLevels()}
          disabled={!hydrated}
          type="button"
          aria-label="Show / hide levels"
          title="Show / hide levels"
        >
          <div className={styles.toggleKnob} />
        </button>
        <button
          className={styles.iconBtn}
          onClick={() => setShowSettings(v => !v)}
          type="button"
          aria-label="Level settings"
          title="Level settings"
        >
          ⚙
        </button>
        <button className={styles.iconBtn} onClick={onClose} type="button" aria-label="Close levels panel">
          x
        </button>
      </div>

      {showSettings && (
        <div className={styles.settings}>
          {SETTING_FIELDS.map(({ key: k, label }) => (
            <div key={k} className={styles.settingRow}>
              <Text size={11} tone="secondary">{label}</Text>
              <input
                className={styles.numInput}
                type="number"
                aria-label={label}
                disabled={!hydrated}
                value={drafts[k] ?? String(settings[k])}
                onChange={e => setDrafts(d => ({ ...d, [k]: e.target.value }))}
                onBlur={() => applySetting(k)}
                onKeyDown={e => { if (e.key === 'Enter') applySetting(k); }}
              />
            </div>
          ))}
        </div>
      )}

      <div className={styles.status}>
        {levels.status === 'ok' ? (
          <Text size={11} tone="dim">
            {plural(levels.hiddenCount, 'zone')} hidden
            {hiddenLines > 0 ? ` · ${plural(hiddenLines, 'line')} hidden` : ''}
          </Text>
        ) : (
          <>
            <Text size={11} tone="caution">levels unavailable ({levels.reason})</Text>
            {hiddenLines > 0 && <Text size={11} tone="dim">{plural(hiddenLines, 'line')} hidden</Text>}
          </>
        )}
      </div>

      {(saved.length > 0 || lines.length > 0) && (
        <ul className={styles.entries}>
          {saved.map(p => (
            <li key={`saved-${p}`} className={styles.entry}>
              <Data size={11}>{p.toFixed(2)}</Data>
              <Text size={10} tone="accent">saved</Text>
              <button
                type="button"
                className={styles.remove}
                disabled={!hydrated}
                aria-label={`Remove ${p.toFixed(2)}`}
                onClick={() => useLevelsStore.getState().removeSavedTarget(symbol, p)}
              >
                x
              </button>
            </li>
          ))}
          {lines.map(l => {
            const label = `${l.multiple}× ATR from ${l.anchor === 'entry' ? 'entry' : 'last close'}`;
            return (
              <li key={l.id} className={styles.entry}>
                <Text size={11} tone="secondary">{label}</Text>
                <button
                  type="button"
                  className={styles.remove}
                  disabled={!hydrated}
                  aria-label={`Remove ${label}`}
                  onClick={() => useLevelsStore.getState().removeLine(l.id)}
                >
                  x
                </button>
              </li>
            );
          })}
        </ul>
      )}

      <div className={styles.form}>
        <Text size={11} weight={500} tone="secondary">+ ATR line</Text>
        <div className={styles.formRow}>
          <select
            className={styles.select}
            aria-label="Multiple"
            value={multipleChoice}
            disabled={formDisabled}
            onChange={e => setMultipleChoice(e.target.value)}
          >
            <option value="1">1×</option>
            <option value="2">2×</option>
            <option value="3">3×</option>
            <option value="custom">custom</option>
          </select>
          {multipleChoice === 'custom' && (
            <input
              className={styles.numInput}
              aria-label="Custom multiple"
              inputMode="decimal"
              value={customMultiple}
              disabled={formDisabled}
              onChange={e => setCustomMultiple(e.target.value)}
            />
          )}
          <select
            className={styles.select}
            aria-label="Anchor"
            value={effectiveAnchor}
            disabled={formDisabled}
            onChange={e => setAnchor(e.target.value === 'entry' ? 'entry' : 'close')}
          >
            <option value="close">last close</option>
            {entryAnchor !== null && <option value="entry">entry price {entryAnchor.toFixed(2)}</option>}
          </select>
          <button type="button" className={styles.addBtn} disabled={formDisabled} onClick={addMultiple}>
            Add multiple
          </button>
        </div>
        <div className={styles.formRow}>
          <input
            className={styles.priceInput}
            aria-label="Target price"
            inputMode="decimal"
            placeholder="price"
            value={priceText}
            disabled={formDisabled}
            onChange={e => setPriceText(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') addPrice(); }}
          />
          <button type="button" className={styles.addBtn} disabled={formDisabled} onClick={addPrice}>
            Add price
          </button>
        </div>
        {full && (
          <Text size={10} tone="dim">{MAX_ENTRIES_PER_SYMBOL} entries max: remove one to add another.</Text>
        )}
        {error !== null && (
          <div role="alert">
            <Text size={10} tone="reject">{error}</Text>
          </div>
        )}
      </div>
    </div>
  );
}
