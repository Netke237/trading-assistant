import '@testing-library/jest-dom';
import React from 'react';
import { render, screen, act, fireEvent } from '@testing-library/react';
import { api } from '@/lib/api';
import { ConfigHealthBanner } from '../index';
import { ConfigHealthChip } from '@/components/molecules/ConfigHealthChip';
import { useConfigHealthStore } from '@/lib/configHealthStore';
import {
  CLEAN_REPORT, ERROR_REPORT, DELIVERY_FAILING_REPORT, DELIVERY_UNVERIFIED_REPORT,
} from '@/lib/testFixtures/configHealth';

jest.mock('@/lib/api', () => ({ api: { getConfigHealth: jest.fn() } }));
const getHealth = api.getConfigHealth as jest.Mock;
const INITIAL = useConfigHealthStore.getState();
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));
const flush = () => act(async () => { await Promise.resolve(); await Promise.resolve(); });

beforeEach(() => {
  jest.useFakeTimers({ now: 10_000_000 });
  useConfigHealthStore.setState({ ...INITIAL, now: Date.now() }, true);
  getHealth.mockReset();
});
afterEach(() => jest.useRealTimers());

describe('ConfigHealthBanner delivery', () => {
  it('N1: a failing Gmail shows the headline and the chip is not Config OK', async () => {
    getHealth.mockResolvedValue(clone(DELIVERY_FAILING_REPORT));
    const { container } = render(<><ConfigHealthChip /><ConfigHealthBanner /></>);
    await flush();
    const b = document.getElementById('config-health-banner')!;
    expect(b).toHaveAttribute('data-tier', 'delivery');
    expect(b).toHaveTextContent('Gmail alerts are failing: Gmail rejected the login. Open Settings > Notifications.');
    expect(container.querySelector('[data-tier]')).toHaveAttribute('data-tier', 'delivery');
    expect(screen.queryByText(/Config OK/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Alerts need attention' })).toBeInTheDocument();
  });

  it('N2: unverified is shown too', async () => {
    getHealth.mockResolvedValue(clone(DELIVERY_UNVERIFIED_REPORT));
    render(<ConfigHealthBanner />);
    await flush();
    expect(document.getElementById('config-health-banner'))
      .toHaveTextContent('Telegram alerts have not been verified since the backend restarted.');
  });

  it('N3: delivery lines stay visible in the details under a config error', async () => {
    getHealth.mockResolvedValue({ ...clone(ERROR_REPORT), delivery: clone(DELIVERY_FAILING_REPORT.delivery) });
    render(<ConfigHealthBanner />);
    await flush();
    expect(document.getElementById('config-health-banner')).toHaveAttribute('data-tier', 'error');
    expect(document.getElementById('config-health-banner')).toHaveTextContent('· also 1 alert channel');
    fireEvent.click(screen.getByRole('button', { name: 'Show details' }));
    expect(screen.getByLabelText('Alert delivery')).toHaveTextContent('Gmail rejected the login');
  });

  it('N4: the next poll with delivery cleared removes the banner', async () => {
    getHealth.mockResolvedValueOnce(clone(DELIVERY_FAILING_REPORT));
    render(<ConfigHealthBanner />);
    await flush();
    expect(document.getElementById('config-health-banner')).not.toBeNull();
    getHealth.mockResolvedValueOnce(clone(CLEAN_REPORT));
    await act(async () => { jest.advanceTimersByTime(30_000); });
    await flush();
    expect(document.getElementById('config-health-banner')).toBeNull();
  });
});
