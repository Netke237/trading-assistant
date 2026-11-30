import '@testing-library/jest-dom';
import { render, screen, fireEvent, waitFor, within, act } from '@testing-library/react';
import { HorizonCellAdopt } from '../index';
import { api } from '@/lib/api';
import {
  ADOPTED, PASSES_NOT_ADOPTED, FAILS_BAR, STALE, NO_EVIDENCE, RESEARCH_ONLY, PARAMS_MISMATCH, BLOCKED_BEARISH,
  EVIDENCE_REF, verdict,
} from '../../../../test-utils/cellVerdictFixtures';
import type { CellVerdict } from '@/types/stockDomain';

jest.mock('@/lib/api', () => ({
  api: { getHorizonCell: jest.fn(), adoptHorizonCell: jest.fn() },
}));

const getCell = api.getHorizonCell as jest.Mock;
const adopt = api.adoptHorizonCell as jest.Mock;

const view = (cell_verdict: CellVerdict, state_version = 'sv-1') => ({ cell_verdict, state_version });
const adoptBtn = () => screen.getByRole('button', { name: /^Adopt/ });
async function load(cell: CellVerdict, sv = 'sv-1') {
  getCell.mockResolvedValue(view(cell, sv));
  render(<HorizonCellAdopt />);
  await screen.findByTestId('cell-verdict-state');
}

beforeEach(() => { jest.clearAllMocks(); });

describe('HorizonCellAdopt: reads the cell verdict from the backend', () => {
  it('loads the default cell and shows the read-only verdict panel', async () => {
    await load(PASSES_NOT_ADOPTED);
    expect(getCell).toHaveBeenCalledWith('pullback_ema', 'Bullish', 'Swing');
    expect(screen.getByTestId('cell-verdict-reason')).toHaveTextContent('Passed the bar; not Adopted yet');
  });

  it('reloads when strategy, direction or horizon changes', async () => {
    await load(PASSES_NOT_ADOPTED);
    fireEvent.change(screen.getByLabelText('Strategy'), { target: { value: 'breakout_base' } });
    await waitFor(() => expect(getCell).toHaveBeenLastCalledWith('breakout_base', 'Bullish', 'Swing'));
    fireEvent.change(screen.getByLabelText('Horizon'), { target: { value: 'Annual' } });
    await waitFor(() => expect(getCell).toHaveBeenLastCalledWith('breakout_base', 'Bullish', 'Annual'));
    fireEvent.change(screen.getByLabelText('Direction'), { target: { value: 'Bearish' } });
    await waitFor(() => expect(getCell).toHaveBeenLastCalledWith('breakout_base', 'Bearish', 'Annual'));
  });

  it('shows a load failure and does not offer Adopt', async () => {
    getCell.mockRejectedValue(new Error('API down'));
    render(<HorizonCellAdopt />);
    expect(await screen.findByText(/Could not load the cell verdict/)).toBeInTheDocument();
    expect(adoptBtn()).toBeDisabled();
  });
});

describe('HorizonCellAdopt: Adopt is disabled with the reason for every non-adoptable state', () => {
  const cases: Array<[string, CellVerdict, RegExp]> = [
    ['no evidence', NO_EVIDENCE, /No published tuning evidence/],
    ['stale evidence', STALE, /Evidence is stale/],
    ['fails the bar', FAILS_BAR, /Failed the validation bar/],
    ['research only', RESEARCH_ONLY, /Research only/],
    ['params mismatch', PARAMS_MISMATCH, /differ from the validated parameters/],
    ['bearish blocked', BLOCKED_BEARISH, /Bearish cells are never adoptable/],
    ['already adopted', ADOPTED, /Already Adopted/],
  ];
  it.each(cases)('%s', async (_name, cell, text) => {
    await load(cell);
    expect(adoptBtn()).toBeDisabled();
    expect(screen.getByTestId('adopt-disabled-reason')).toHaveTextContent(text);
    fireEvent.click(adoptBtn());
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(adopt).not.toHaveBeenCalled();
  });

  it('an unrecognised unvalidated reason is not adoptable (fail closed)', async () => {
    await load(verdict({ reason: 'something_new', evidence_ref: EVIDENCE_REF }));
    expect(adoptBtn()).toBeDisabled();
  });

  it('a passing cell without a recorded evidence hash is not adoptable', async () => {
    await load(verdict({ reason: 'passes_bar_not_adopted', evidence_ref: null }));
    expect(adoptBtn()).toBeDisabled();
    expect(screen.getByTestId('adopt-disabled-reason')).toHaveTextContent(/evidence/i);
  });
});

describe('HorizonCellAdopt: the confirm dialog and the click', () => {
  it('a passing cell enables Adopt; the click opens a confirm dialog, it does not adopt', async () => {
    await load(PASSES_NOT_ADOPTED);
    expect(adoptBtn()).toBeEnabled();
    fireEvent.click(adoptBtn());
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(adopt).not.toHaveBeenCalled();
  });

  it('the dialog lists the five criteria, the chance count and the survivorship label', async () => {
    const ev = {
      ...EVIDENCE_REF,
      chance_count: { bullish_cells_evaluated: 25, bullish_cells_passed: 3, expected_by_chance: 0.31,
        formula: 'expected by chance ~= n x 0.025 x 0.5' },
      survivorship_label: 'universe is today\'s constituents only; mostly a bull market',
    };
    await load(verdict({ reason: 'passes_bar_not_adopted', evidence_ref: ev }));
    fireEvent.click(adoptBtn());
    const dlg = within(screen.getByRole('dialog'));
    for (const c of ['OOS CI lower bound > 0', 'Held-out expectancy > 0', 'Minimum pooled OOS trades',
      'Minimum symbols with an OOS trade', 'Fire rate at or above the horizon floor']) {
      expect(dlg.getByText(c)).toBeInTheDocument();
    }
    expect(dlg.getByText(/3 of 25 bullish cells passed/)).toBeInTheDocument();
    expect(dlg.getByText(/0\.31 expected by chance/)).toBeInTheDocument();
    expect(dlg.getByText(/mostly a bull market/)).toBeInTheDocument();
    expect(dlg.getByText('universe frozen at d15620d8')).toBeInTheDocument();
  });

  it('when the evidence carries no chance count the dialog says so, and still shows a survivorship label', async () => {
    await load(PASSES_NOT_ADOPTED);
    fireEvent.click(adoptBtn());
    const dlg = within(screen.getByRole('dialog'));
    expect(dlg.getByText(/Chance count: not recorded in this evidence/)).toBeInTheDocument();
    expect(dlg.getByText(/Survivorship \/ bull-market label/)).toBeInTheDocument();
  });

  it('Cancel closes the dialog without adopting', async () => {
    await load(PASSES_NOT_ADOPTED);
    fireEvent.click(adoptBtn());
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(adopt).not.toHaveBeenCalled();
  });

  it('Confirm sends the evidence sha and the state_version the GET returned, then shows the Adopted state', async () => {
    await load(PASSES_NOT_ADOPTED, 'sv-1');
    adopt.mockResolvedValue({ ok: true, already_adopted: false, ...view(ADOPTED, 'sv-2') });
    fireEvent.click(adoptBtn());
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Adopt this cell' })); });
    expect(adopt).toHaveBeenCalledTimes(1);
    expect(adopt).toHaveBeenCalledWith('pullback_ema', 'Bullish', 'Swing', {
      evidence_sha256: EVIDENCE_REF.evidence_sha256, expected_state_version: 'sv-1',
    });
    await waitFor(() => expect(screen.getByTestId('cell-verdict-state')).toHaveTextContent('Adopted'));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(adoptBtn()).toBeDisabled();
  });

  it('a double click on Confirm sends one request', async () => {
    await load(PASSES_NOT_ADOPTED);
    let release!: (v: unknown) => void;
    adopt.mockImplementation(() => new Promise((r) => { release = r; }));
    fireEvent.click(adoptBtn());
    const confirm = screen.getByRole('button', { name: 'Adopt this cell' });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    expect(adopt).toHaveBeenCalledTimes(1);
    await act(async () => { release({ ok: true, already_adopted: false, ...view(ADOPTED, 'sv-2') }); });
  });

  it('a 409 state-version conflict is reported and the cell is reloaded, not retried', async () => {
    await load(PASSES_NOT_ADOPTED, 'sv-1');
    adopt.mockRejectedValue(new Error('API /api/stocks/horizon-cells/pullback_ema/Bullish/Swing/adopt → 409: {"detail":{"code":"state_version_mismatch","message":"the cell changed since it was read (repeated or concurrent click); reload"}}'));
    getCell.mockResolvedValue(view(ADOPTED, 'sv-9'));
    fireEvent.click(adoptBtn());
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Adopt this cell' })); });
    expect(await screen.findByRole('alert')).toHaveTextContent(/changed since it was read/);
    await waitFor(() => expect(screen.getByTestId('cell-verdict-state')).toHaveTextContent('Adopted'));
    expect(adopt).toHaveBeenCalledTimes(1);
  });

  it('any other failure is shown and the cell stays adoptable only after a fresh load', async () => {
    await load(PASSES_NOT_ADOPTED);
    adopt.mockRejectedValue(new Error('API /x → 500: boom'));
    fireEvent.click(adoptBtn());
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Adopt this cell' })); });
    expect(await screen.findByRole('alert')).toHaveTextContent(/boom/);
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('is never called without a click: loading alone does not adopt', async () => {
    await load(PASSES_NOT_ADOPTED);
    expect(adopt).not.toHaveBeenCalled();
  });
});
