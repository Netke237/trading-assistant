import { act, cleanup, render, screen } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { installAuthServer } from '../../../__mocks__/mobileAuthFakes';
import { resetLockState } from '@/lib/mobile/lockState';
import { MobileApp } from '../MobileApp';
import { RUN_ID } from '../../../__mocks__/mobileScanFakes';

let server: ReturnType<typeof installAuthServer>;

beforeEach(() => {
  localStorage.clear();
  window.location.hash = '';
  setApiBase('https://api.example');
  resetLockState();
  server = installAuthServer();
});
afterEach(() => {
  cleanup();
  setApiBase(null);
});

/** Renders and lets the session check finish. */
async function open() {
  const view = render(<MobileApp />);
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
  return view;
}

function go(hash: string) {
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  });
}

const heading = () => screen.getByRole('heading', { level: 1 }).textContent;
const CONTROLS = 'button, input, select, textarea, form';
const DATA_SCREENS = ['#/home', '#/portfolio', '#/watch', '#/more', '#/chart/AAPL'];

it('starts on the screen named by the hash', async () => {
  window.location.hash = '#/watch';
  await open();
  expect(heading()).toBe('Watch');
});

it('follows the hash through every screen', async () => {
  await open();
  expect(heading()).toBe('Home');
  for (const [hash, title] of [
    ['#/portfolio', 'Portfolio'], ['#/watch', 'Watch'], ['#/scan', 'Scan'],
    [`#/scan/${'a'.repeat(32)}`, 'Scan results'], [`#/scan/scheduled/${RUN_ID}`, 'Scheduled scan results'], ['#/more', 'More'],
    ['#/chart/AAPL', 'AAPL'], ['#/home', 'Home'],
  ]) {
    go(hash);
    expect(heading()).toBe(title);
  }
});

it('marks the current tab and hides the tab bar on enrol', async () => {
  await open();
  go('#/portfolio');
  expect(screen.getByRole('link', { name: 'Portfolio' })).toHaveAttribute('aria-current', 'page');
  expect(screen.getByRole('link', { name: 'Home' })).not.toHaveAttribute('aria-current');
  expect(screen.getByRole('link', { name: 'Home' })).toHaveAttribute('href', '#/home');
  cleanup();
  server.answers.session = 401;
  resetLockState();
  window.location.hash = '#/enrol';
  await open();
  expect(heading()).toBe('Register passkey');
  expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
});

it('has no control that writes on any data screen, and makes only GET requests', async () => {
  const view = await open();
  for (const hash of DATA_SCREENS) {
    go(hash);
    // "Lock now" on More ends the session and 1D/1H on the chart pick what is
    // shown; neither changes data.
    const controls = [...view.container.querySelectorAll(CONTROLS)].map((el) => el.textContent);
    const allowed: Record<string, string[]> = { '#/more': ['Lock now'], '#/chart/AAPL': ['1D', '1H'] };
    expect(controls).toEqual(allowed[hash] ?? []);
  }
  expect(server.calls()[0]).toBe('GET session');
  expect(server.calls().filter((call) => !call.startsWith('GET '))).toEqual([]);
});

it('has only the Unlock button on the lock screen and only the form on enrol', async () => {
  server.answers.session = 401;
  const view = await open();
  const controls = () => [...view.container.querySelectorAll(CONTROLS)]
    .map((el) => `${el.tagName.toLowerCase()}:${el.textContent || el.getAttribute('name') || ''}`);
  expect(controls()).toEqual(['button:Unlock']);
  go('#/enrol');
  expect(controls().map((c) => c.split(':')[0])).toEqual(['form', 'input', 'input', 'button']);
});

it('keeps the Scan tab marked on a job screen', async () => {
  await open();
  go(`#/scan/${'a'.repeat(32)}`);
  expect(screen.getByRole('link', { name: 'Scan' })).toHaveAttribute('aria-current', 'page');
});

it('opens a scheduled run on its own screen and keeps the Scan tab marked', async () => {
  await open();
  go(`#/scan/scheduled/${RUN_ID}`);
  expect(heading()).toBe('Scheduled scan results');
  expect(screen.getByRole('link', { name: 'Saved scans' })).toHaveAttribute('href', '#/scan');
  expect(screen.getByRole('link', { name: 'Scan' })).toHaveAttribute('aria-current', 'page');
});
