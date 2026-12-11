import { renderHook, act } from '@testing-library/react';
import { useConfidenceThresholds } from '@/lib/useConfidenceThresholds';
import { useSettingsStore, DEFAULT_CONFIDENCE_GATE } from '@/lib/settingsStore';
import { useScanStore } from '@/lib/scanStore';

beforeEach(() => {
  act(() => {
    useSettingsStore.setState({ confidenceGate: { ...DEFAULT_CONFIDENCE_GATE } });
    useScanStore.setState({ scanOverrides: {} });
  });
});

test('defaults to the Settings gate', () => {
  const { result } = renderHook(() => useConfidenceThresholds());
  expect(result.current).toEqual({ cautionBelow: 50, rejectBelow: 35 });
});

test('Settings changes are followed live', () => {
  const { result } = renderHook(() => useConfidenceThresholds());
  act(() => {
    useSettingsStore.setState({ confidenceGate: { ...DEFAULT_CONFIDENCE_GATE, cautionBelow: 70, rejectBelow: 55 } });
  });
  expect(result.current).toEqual({ cautionBelow: 70, rejectBelow: 55 });
});

test('Step 3 override (finite number) wins over Settings, per key', () => {
  act(() => {
    useScanStore.setState({ scanOverrides: { confidence_caution_below: 65 } });
  });
  const { result } = renderHook(() => useConfidenceThresholds());
  expect(result.current).toEqual({ cautionBelow: 65, rejectBelow: 35 });
});

test('a non-finite override is ignored', () => {
  act(() => {
    useScanStore.setState({ scanOverrides: { confidence_caution_below: NaN, confidence_reject_below: 'x' } });
  });
  const { result } = renderHook(() => useConfidenceThresholds());
  expect(result.current).toEqual({ cautionBelow: 50, rejectBelow: 35 });
});
