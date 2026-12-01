/**
 * MOBILE-P0 T7b (#745): the Alerts page no longer fetches or POSTs delivery
 * config itself. It reads the store; the 8 server-owned controls are disabled
 * unless the store is `ready`, and number inputs commit on blur / Enter.
 */
import '@testing-library/jest-dom';
import { fireEvent, render, screen } from '@testing-library/react';
import AlertsPage from '../page';
import { useAlertStore, DEFAULT_CONFIG } from '@/lib/alertStore';
import { useChartAlertStore } from '@/lib/chartAlertStore';

jest.mock('@/lib/api', () => ({
  api: {
    listCompositeWatches: jest.fn().mockResolvedValue([]),
    setCompositeWatchEnabled: jest.fn(),
    removeCompositeWatch: jest.fn(),
  },
}));
jest.mock('next/navigation', () => ({ useRouter: () => ({ push: jest.fn() }) }));

const SUPPORTED = ['TP_HIT', 'STOP_REACHED', 'STRUCTURAL_STOP_BREACHED', 'PREMIUM_STOP', 'TIME_STOP', 'EVENT_RISK', 'REGIME_CHANGE'];
const SERVER = {
  masterEnabled: true, enabledTypes: [...SUPPORTED], supportedTypes: SUPPORTED, configured: true,
  dedupWindowMinutes: 15, reminderIntervalHours: 4, retentionDays: 30,
  positionAlertRetentionDays: 30, checkIntervalSeconds: 60, positionSustainMinutes: 0,
};

let fetchMock: jest.Mock;
beforeEach(() => {
  fetchMock = jest.fn().mockResolvedValue({ ok: false });
  global.fetch = fetchMock as unknown as typeof fetch;
  useChartAlertStore.setState({ rules: [], syncRules: async () => {} } as never);
});

function setStore(over: Record<string, unknown>) {
  useAlertStore.setState({ toasts: [], config: DEFAULT_CONFIG, ...over } as never);
}

const numberInputs = () => screen.getAllByRole('spinbutton') as HTMLInputElement[];
const inputByValue = (v: string) => numberInputs().find((i) => i.value === v) as HTMLInputElement;

describe('Alerts page delivery settings', () => {
  it('controls are disabled with a notice when the store is not ready', () => {
    setStore({ deliveryStatus: 'unavailable', serverDelivery: null, deliveryLegacyBlocked: false });
    render(<AlertsPage />);
    expect(screen.getByText('Delivery settings unavailable')).toBeInTheDocument();
    const inputs = numberInputs();
    // keep-alerts-days stays editable; the four server-owned numbers are disabled
    expect(inputs.filter((i) => i.disabled)).toHaveLength(4);
    expect(inputs.filter((i) => !i.disabled)).toHaveLength(1);
    const switches = screen.getAllByRole('switch') as HTMLButtonElement[];
    // sound toggle stays editable; no type is editable while supportedTypes is unknown
    expect(switches.filter((s) => !s.disabled)).toHaveLength(1);
  });

  it('shows no unconfirmed cache value while not ready', () => {
    setStore({ deliveryStatus: 'unavailable', serverDelivery: null, config: { ...DEFAULT_CONFIG, dedupWindowMinutes: 5, retentionDays: 90 } });
    render(<AlertsPage />);
    expect(numberInputs().some((i) => i.value === '5')).toBe(false);
    expect(numberInputs().some((i) => i.value === '90')).toBe(false);
  });

  it('device-local types stay editable once the supported list is known', () => {
    setStore({ deliveryStatus: 'unavailable', serverDelivery: SERVER });
    render(<AlertsPage />);
    const switches = screen.getAllByRole('switch') as HTMLButtonElement[];
    // sound + 5 device-local types
    expect(switches.filter((s) => !s.disabled)).toHaveLength(6);
  });

  it('the page itself never fetches or POSTs alert-delivery', () => {
    setStore({ deliveryStatus: 'ready', serverDelivery: SERVER, config: { ...DEFAULT_CONFIG } });
    render(<AlertsPage />);
    const urls = fetchMock.mock.calls.map(([u]) => String(u));
    expect(urls.some((u) => u.includes('alert-delivery'))).toBe(false);
  });

  it('ready: a number commits on blur through setDeliveryConfig, not per keystroke', () => {
    const setDeliveryConfig = jest.fn().mockResolvedValue(true);
    setStore({ deliveryStatus: 'ready', serverDelivery: SERVER, setDeliveryConfig });
    render(<AlertsPage />);
    const dedup = inputByValue('15');
    expect(dedup).not.toBeDisabled();
    fireEvent.change(dedup, { target: { value: '2' } });
    fireEvent.change(inputByValue('2'), { target: { value: '25' } });
    expect(setDeliveryConfig).not.toHaveBeenCalled();
    fireEvent.blur(inputByValue('25'));
    expect(setDeliveryConfig).toHaveBeenCalledTimes(1);
    expect(setDeliveryConfig).toHaveBeenCalledWith({ dedupWindowMinutes: 25 });
  });

  it('ready: Enter commits and an out-of-range value is not sent', () => {
    const setDeliveryConfig = jest.fn().mockResolvedValue(true);
    setStore({ deliveryStatus: 'ready', serverDelivery: SERVER, setDeliveryConfig });
    render(<AlertsPage />);
    fireEvent.change(inputByValue('15'), { target: { value: '500' } }); // max 120
    fireEvent.keyDown(inputByValue('500'), { key: 'Enter' });
    expect(setDeliveryConfig).not.toHaveBeenCalled();
    fireEvent.change(inputByValue('500'), { target: { value: '45' } });
    fireEvent.keyDown(inputByValue('45'), { key: 'Enter' });
    expect(setDeliveryConfig).toHaveBeenCalledWith({ dedupWindowMinutes: 45 });
  });

  it('ready: a supported type toggle queues a function patch; a device-local one stays local', async () => {
    const setDeliveryConfig = jest.fn().mockResolvedValue(true);
    setStore({ deliveryStatus: 'ready', serverDelivery: SERVER, setDeliveryConfig });
    render(<AlertsPage />);
    const switches = screen.getAllByRole('switch') as HTMLButtonElement[];
    // order: sound, then ALERT_TYPE_LABELS order; the first type is TP_HIT (supported)
    fireEvent.click(switches[1]!);
    expect(setDeliveryConfig).toHaveBeenCalledTimes(1);
    const patch = setDeliveryConfig.mock.calls[0]![0] as (c: { enabledTypes: string[] }) => { enabledTypes: string[] };
    expect(patch({ enabledTypes: ['TP_HIT', 'REGIME_CHANGE'] }).enabledTypes).toEqual(['REGIME_CHANGE']);
    expect(patch({ enabledTypes: ['REGIME_CHANGE'] }).enabledTypes).toEqual(['REGIME_CHANGE']); // idempotent: "set off"
  });

  it('legacy upload blocked: shows Retry upload and Use server values, wired to the store', () => {
    const retryLegacyUpload = jest.fn().mockResolvedValue(undefined);
    const adoptServerDelivery = jest.fn().mockResolvedValue(undefined);
    setStore({ deliveryStatus: 'unavailable', serverDelivery: SERVER, deliveryLegacyBlocked: true, retryLegacyUpload, adoptServerDelivery });
    render(<AlertsPage />);
    fireEvent.click(screen.getByRole('button', { name: 'Retry upload' }));
    expect(retryLegacyUpload).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'Use server values' }));
    expect(adoptServerDelivery).toHaveBeenCalledTimes(1);
  });

  it('no legacy actions when the backend could not be read at all', () => {
    setStore({ deliveryStatus: 'unavailable', serverDelivery: null, deliveryLegacyBlocked: false });
    render(<AlertsPage />);
    expect(screen.queryByRole('button', { name: 'Retry upload' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Use server values' })).not.toBeInTheDocument();
  });

  it('shows the save error from the store', () => {
    setStore({ deliveryStatus: 'ready', serverDelivery: SERVER, deliveryError: 'API 500' });
    render(<AlertsPage />);
    expect(screen.getByText(/could not save delivery settings/i)).toBeInTheDocument();
  });

  it('keep-alerts-days and sound stay local and editable while unavailable', () => {
    setStore({ deliveryStatus: 'unavailable', serverDelivery: null, config: { ...DEFAULT_CONFIG, keepAlertsDays: 30 } });
    render(<AlertsPage />);
    fireEvent.change(inputByValue('30'), { target: { value: '14' } });
    expect(useAlertStore.getState().config.keepAlertsDays).toBe(14);
  });
});
