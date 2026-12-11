import '@testing-library/jest-dom';
import { render, screen, act } from '@testing-library/react';
import { ConfidenceBadge } from '../index';
import { useSettingsStore, DEFAULT_CONFIDENCE_GATE } from '@/lib/settingsStore';
import { useScanStore } from '@/lib/scanStore';

// CSS modules map to an empty object under Jest, so give Data's tone classes
// readable names here to assert which tone the badge renders.
jest.mock('@/components/primitives/Data.module.css', () => ({
  toneDim: 'toneDim',
  toneCaution: 'toneCaution',
  tonePass: 'tonePass',
  toneReject: 'toneReject',
}));

const NO_VALUE_TOOLTIP =
  'Not enough past setups (fewer than 20). The card is still capped at CAUTION.';

beforeEach(() => {
  act(() => {
    useSettingsStore.setState({ confidenceGate: { ...DEFAULT_CONFIDENCE_GATE } });
    useScanStore.setState({ scanOverrides: {} });
  });
});

test('renders a measured confidence as a percent', () => {
  render(<ConfidenceBadge confidence={62} />);
  expect(screen.getByText('62%')).toBeInTheDocument();
});

test.each([null, undefined])('missing confidence (%p) shows a dim dash with the fewer-than-20 tooltip', (value) => {
  render(<ConfidenceBadge confidence={value} />);
  expect(screen.getByText('–')).toHaveClass('toneDim');
  expect(screen.queryByText('Unvalidated')).not.toBeInTheDocument();
  expect(screen.getByRole('tooltip')).toHaveTextContent(NO_VALUE_TOOLTIP);
});

test('with no value the fixed tooltip replaces a passed title', () => {
  render(<ConfidenceBadge confidence={null} title="custom tip" />);
  expect(screen.getByRole('tooltip')).toHaveTextContent(NO_VALUE_TOOLTIP);
});

test('a caller title still overrides the tier tooltip when there is a value', () => {
  render(<ConfidenceBadge confidence={62} title="custom tip" />);
  expect(screen.getByRole('tooltip')).toHaveTextContent('custom tip');
});

test.each([
  [50, 'tonePass'], [49, 'toneCaution'], [35, 'toneCaution'], [34, 'toneReject'],
])('default thresholds: %p reads %s', (value, cls) => {
  render(<ConfidenceBadge confidence={value} />);
  expect(screen.getByText(`${value}%`)).toHaveClass(cls);
});

test('a changed Settings threshold re-colours the badge live', () => {
  render(<ConfidenceBadge confidence={55} />);
  expect(screen.getByText('55%')).toHaveClass('tonePass');
  act(() => {
    useSettingsStore.setState({ confidenceGate: { ...DEFAULT_CONFIDENCE_GATE, cautionBelow: 70, rejectBelow: 56 } });
  });
  expect(screen.getByText('55%')).toHaveClass('toneReject');
});

test('Step 3 override wins over Settings', () => {
  act(() => { useScanStore.setState({ scanOverrides: { confidence_caution_below: 40, confidence_reject_below: 20 } }); });
  render(<ConfidenceBadge confidence={45} />);
  expect(screen.getByText('45%')).toHaveClass('tonePass');
});

test('tier tooltips do not quote the old fixed 70/50 or 50/35 numbers', () => {
  act(() => {
    useSettingsStore.setState({ confidenceGate: { ...DEFAULT_CONFIDENCE_GATE, cautionBelow: 61, rejectBelow: 44 } });
  });
  render(<ConfidenceBadge confidence={80} />);
  const text = screen.getByRole('tooltip').textContent ?? '';
  expect(text).not.toMatch(/\b(70|50|35)\b/);
});

test('applies tier data attribute', () => {
  const { container } = render(<ConfidenceBadge confidence={80} />);
  expect(container.querySelector('[data-tier="high"]')).toBeInTheDocument();
});
