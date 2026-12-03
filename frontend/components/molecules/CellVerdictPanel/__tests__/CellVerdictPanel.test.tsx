import '@testing-library/jest-dom';
import { render, screen } from '@testing-library/react';
import { CellVerdictPanel } from '../index';
import {
  ADOPTED, PASSES_NOT_ADOPTED, FAILS_BAR, STALE, NO_EVIDENCE, RESEARCH_ONLY, PARAMS_MISMATCH, BLOCKED_BEARISH,
} from '../../../../test-utils/cellVerdictFixtures';

/*
 * STOCKS-HORIZON-T2 (T2-E): the read-only cell verdict panel renders ONLY the backend cell_verdict.
 * One test per state; no state is derived here.
 */
const state = () => screen.getByTestId('cell-verdict-state');
const reason = () => screen.queryByTestId('cell-verdict-reason');

describe('CellVerdictPanel', () => {
  it('ADOPTED: states Adopted, the adoption time and the frozen universe', () => {
    render(<CellVerdictPanel verdict={ADOPTED} />);
    expect(state()).toHaveTextContent('Adopted');
    expect(reason()).toBeNull();
    expect(screen.getByText(/Adopted at 2026-12-01/)).toBeInTheDocument();
    expect(screen.getByText('universe frozen at d15620d8')).toBeInTheDocument();
    expect(screen.getByText(/tuning_report\.md/)).toBeInTheDocument();
  });

  it('UNVALIDATED no_evidence', () => {
    render(<CellVerdictPanel verdict={NO_EVIDENCE} />);
    expect(state()).toHaveTextContent('Unvalidated');
    expect(reason()).toHaveTextContent('No published tuning evidence for this cell');
    expect(screen.queryByText(/universe frozen/)).toBeNull();
  });

  it('UNVALIDATED fails_bar lists the failed criteria', () => {
    render(<CellVerdictPanel verdict={FAILS_BAR} />);
    expect(reason()).toHaveTextContent('Failed the validation bar');
    expect(screen.getByText('OOS CI lower bound > 0')).toBeInTheDocument();
    expect(screen.getByText('Fire rate at or above the horizon floor')).toBeInTheDocument();
    expect(screen.queryByText('Held-out expectancy > 0')).toBeNull();
  });

  it('UNVALIDATED passes_bar_not_adopted', () => {
    render(<CellVerdictPanel verdict={PASSES_NOT_ADOPTED} />);
    expect(state()).toHaveTextContent('Unvalidated');
    expect(reason()).toHaveTextContent('Passed the bar; not Adopted yet');
  });

  it('UNVALIDATED stale_evidence', () => {
    render(<CellVerdictPanel verdict={STALE} />);
    expect(reason()).toHaveTextContent('Evidence is stale');
  });

  it('UNVALIDATED research_only', () => {
    render(<CellVerdictPanel verdict={RESEARCH_ONLY} />);
    expect(reason()).toHaveTextContent('Research only');
  });

  it('UNVALIDATED params_mismatch', () => {
    render(<CellVerdictPanel verdict={PARAMS_MISMATCH} />);
    expect(reason()).toHaveTextContent('Active parameters differ from the validated parameters');
  });

  it('BLOCKED_BEARISH', () => {
    render(<CellVerdictPanel verdict={BLOCKED_BEARISH} />);
    expect(state()).toHaveTextContent('Blocked (Bearish)');
    expect(reason()).toHaveTextContent('Bearish cells are blocked (P0B)');
  });

  it('flags an overridden profile and that PASS is capped', () => {
    render(<CellVerdictPanel verdict={ADOPTED} profileOverridden />);
    expect(screen.getByText(/Profile overridden/)).toBeInTheDocument();
    expect(screen.getByText(/capped at CAUTION/)).toBeInTheDocument();
  });

  it('does not show the override note when the profile is untouched', () => {
    render(<CellVerdictPanel verdict={ADOPTED} profileOverridden={false} />);
    expect(screen.queryByText(/Profile overridden/)).toBeNull();
  });

  it('a result without a verdict (saved before T2) is shown as unavailable, never as Adopted', () => {
    render(<CellVerdictPanel verdict={undefined} />);
    expect(screen.getByText(/Cell verdict unavailable/)).toBeInTheDocument();
    expect(screen.queryByText('Adopted')).toBeNull();
  });

  it('an unknown reason code is shown verbatim rather than hidden', () => {
    render(<CellVerdictPanel verdict={{ ...NO_EVIDENCE, reason: 'something_new' }} />);
    expect(reason()).toHaveTextContent('something_new');
  });
});
