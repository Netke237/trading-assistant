'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { Text } from '@/components/primitives/Text';
import { CellVerdictPanel } from '@/components/molecules/CellVerdictPanel';
import { api } from '@/lib/api';
import { TUNED_HORIZONS, type TunedHorizon } from '@/lib/horizonPresets';
import { TUNED_STRATEGIES } from '@/lib/strategyProfilesStore';
import {
  CRITERIA, STANDARD_SURVIVORSHIP_LABEL, adoptDisabledReason, universeFrozenLabel,
} from '@/lib/cellVerdict';
import type { CellVerdict } from '@/types/stockDomain';
import styles from './HorizonCellAdopt.module.css';

type Direction = 'Bullish' | 'Bearish';
interface CellView { verdict: CellVerdict; stateVersion: string }

/** The backend's own words out of an `API <path> → <status>: {"detail":{"code","message"}}` error. */
function readableError(e: unknown): string {
  const text = e instanceof Error ? e.message : String(e);
  const m = /"message"\s*:\s*"([^"]*)"/.exec(text);
  return m ? m[1] : text;
}

/**
 * STOCKS-HORIZON-T2 (decision Q2): the one place a cell is Adopted. Pick strategy x direction x horizon;
 * the backend's verdict is shown read-only; Adopt is Kenneth's explicit click and opens a confirm dialog
 * (the five criteria, the chance count, the survivorship label) before anything is sent. Disabled, with the
 * reason, for every state the backend would refuse. Nothing here adopts on load, on a timer or by itself.
 */
export function HorizonCellAdopt() {
  const [strategy, setStrategy] = useState<string>(TUNED_STRATEGIES[0]);
  const [direction, setDirection] = useState<Direction>('Bullish');
  const [horizon, setHorizon] = useState<TunedHorizon>(TUNED_HORIZONS[0]);
  const [view, setView] = useState<CellView | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [adoptError, setAdoptError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const sending = useRef(false);
  const [busy, setBusy] = useState(false);
  const latest = useRef(0);

  const load = useCallback(async (s: string, d: Direction, h: TunedHorizon) => {
    const ticket = ++latest.current;
    setLoadError(null);
    try {
      const res = await api.getHorizonCell(s, d, h);
      if (ticket !== latest.current) return;
      setView({ verdict: res.cell_verdict, stateVersion: res.state_version });
    } catch (e) {
      if (ticket !== latest.current) return;
      setView(null);
      setLoadError(`Could not load the cell verdict: ${readableError(e)}`);
    }
  }, []);

  useEffect(() => {
    setView(null);
    setAdoptError(null);
    setConfirming(false);
    void load(strategy, direction, horizon);
  }, [strategy, direction, horizon, load]);

  const verdict = view?.verdict ?? null;
  const disabledReason = adoptDisabledReason(verdict);
  const ref = verdict?.evidence_ref ?? null;

  async function confirm() {
    if (sending.current || !view || !ref) return;
    sending.current = true;
    setBusy(true);
    setAdoptError(null);
    try {
      const res = await api.adoptHorizonCell(strategy, direction, horizon, {
        evidence_sha256: ref.evidence_sha256, expected_state_version: view.stateVersion,
      });
      setView({ verdict: res.cell_verdict, stateVersion: res.state_version });
      setConfirming(false);
    } catch (e) {
      setConfirming(false);
      setAdoptError(readableError(e));
      // The cell changed under the click (repeated, concurrent or new evidence): show what is true now.
      await load(strategy, direction, horizon);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  const chance = ref?.chance_count ?? null;

  return (
    <section className={styles.root} aria-label="Adopt a validated cell">
      <Text size={14} weight={500}>Adopt a validated cell</Text>
      <Text size={12} tone="secondary">
        A cell is strategy x direction x horizon. Only an Adopted cell can lift a stock candidate to PASS, arm, or open a position.
        Adopting is never automatic: it writes the validated parameters for this cell and records the evidence.
      </Text>

      <div className={styles.pickers}>
        <label className={styles.field}>
          <Text size={11} tone="dim" weight={400}>Strategy</Text>
          <select className={styles.select} value={strategy} onChange={(e) => setStrategy(e.target.value)}>
            {TUNED_STRATEGIES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <label className={styles.field}>
          <Text size={11} tone="dim" weight={400}>Direction</Text>
          <select className={styles.select} value={direction} onChange={(e) => setDirection(e.target.value as Direction)}>
            <option value="Bullish">Bullish</option>
            <option value="Bearish">Bearish</option>
          </select>
        </label>
        <label className={styles.field}>
          <Text size={11} tone="dim" weight={400}>Horizon</Text>
          <select className={styles.select} value={horizon} onChange={(e) => setHorizon(e.target.value as TunedHorizon)}>
            {TUNED_HORIZONS.map((h) => <option key={h} value={h}>{h}</option>)}
          </select>
        </label>
      </div>

      {loadError && <Text size={12} tone="reject">{loadError}</Text>}
      {verdict && <CellVerdictPanel verdict={verdict} label={`${strategy} ${direction} ${horizon}`} />}

      <div className={styles.actions}>
        <button type="button" className={styles.adoptBtn} disabled={disabledReason !== null || busy}
          onClick={() => { setAdoptError(null); setConfirming(true); }}>
          Adopt
        </button>
        {disabledReason && <span data-testid="adopt-disabled-reason"><Text size={12} tone="secondary">{disabledReason}</Text></span>}
      </div>
      {adoptError && <div role="alert"><Text size={12} tone="reject">{adoptError}</Text></div>}

      {confirming && verdict && ref && (
        <div className={styles.overlay} role="dialog" aria-modal aria-labelledby="adopt-dialog-title">
          <div className={styles.dialog}>
            <Text as="div" size={14} weight={600}><span id="adopt-dialog-title">Adopt {strategy} / {direction} / {horizon}?</span></Text>
            <Text size={12} tone="secondary">
              This writes the validated parameters as the active parameters of this cell and lets its candidates reach PASS and
              open orders. It stays in force until the evidence goes stale or the parameters change.
            </Text>
            <div>
              <Text size={11} tone="dim">The five adoption criteria (all passed)</Text>
              <ul className={styles.list}>
                {CRITERIA.map((c) => <li key={c.key}><Text size={12}>{c.label}</Text></li>)}
              </ul>
            </div>
            {chance ? (
              <div>
                <Text size={12}>
                  Chance count: {chance.bullish_cells_passed} of {chance.bullish_cells_evaluated} bullish cells passed;{' '}
                  {chance.expected_by_chance.toFixed(2)} expected by chance.
                </Text>
                {chance.formula && <Text size={11} tone="dim">{chance.formula}</Text>}
              </div>
            ) : (
              <Text size={12} tone="caution">Chance count: not recorded in this evidence. Read it in the tuning report before adopting.</Text>
            )}
            <Text size={12}>Survivorship / bull-market label: {ref.survivorship_label ?? STANDARD_SURVIVORSHIP_LABEL}</Text>
            <Text size={11} tone="dim">{universeFrozenLabel(verdict)}</Text>
            <Text size={11} tone="dim">Evidence: {ref.report_path}</Text>
            <div className={styles.dialogActions}>
              <button type="button" className={styles.cancelBtn} onClick={() => setConfirming(false)} disabled={busy}>Cancel</button>
              <button type="button" className={styles.adoptBtn} onClick={() => void confirm()} disabled={busy}>Adopt this cell</button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
