import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { fixture, installAuthenticator, installAuthServer } from '../../../__mocks__/mobileAuthFakes';
import { reloadPage } from '@/lib/mobile/reloadPage';
import { reportUnauthorized, resetLockState } from '@/lib/mobile/lockState';
import { CREDENTIAL_ID_KEY, RP_ID_KEY } from '@/lib/mobile/passkey';
import { MobileApp } from '../MobileApp';

jest.mock('@/lib/mobile/reloadPage', () => ({ reloadPage: jest.fn() }));

const BANNER = 'Offline — unlocked on this phone only';

beforeEach(() => {
  localStorage.clear();
  window.location.hash = '';
  setApiBase('https://api.example');
  resetLockState();
  jest.mocked(reloadPage).mockClear();
  installAuthenticator();
});
afterEach(() => {
  cleanup();
  setApiBase(null);
  jest.useRealTimers();
});

function remember() {
  localStorage.setItem(CREDENTIAL_ID_KEY, fixture.login.credential.id);
  localStorage.setItem(RP_ID_KEY, 'example.test');
}

const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
const click = async (name: string) => {
  fireEvent.click(screen.getByRole('button', { name }));
  await settle();
};
const heading = () => screen.getByRole('heading', { level: 1 }).textContent;
const button = (name: string) => screen.queryByRole('button', { name });

async function open(hash = '') {
  window.location.hash = hash;
  const view = render(<MobileApp />);
  await settle();
  return view;
}

it('shows no screen while checking', async () => {
  installAuthServer({ session: 'hang' });
  await open('#/portfolio');
  expect(screen.getByText('Checking access…')).toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: 'Portfolio' })).not.toBeInTheDocument();
  expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
});

it('locks on 401, with Unlock and the way to register, and never the offline view', async () => {
  remember();
  installAuthServer({ session: 401 });
  await open('#/portfolio');
  expect(heading()).toBe('Locked');
  expect(button('Unlock')).toBeInTheDocument();
  expect(button('Unlock offline')).not.toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Register this phone' })).toHaveAttribute('href', '#/enrol');
  expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
});

it('reloads once after a successful unlock and does not loop', async () => {
  const server = installAuthServer({ session: 401 });
  await open();
  await click('Unlock');
  expect(reloadPage).toHaveBeenCalledTimes(1);
  expect(server.calls()).toEqual(['GET session', 'POST login/begin', 'POST login/finish']);
  cleanup();
  resetLockState();
  await open();
  expect(reloadPage).toHaveBeenCalledTimes(1);
  expect(button('Unlock')).toBeInTheDocument();
});

it('says why an unlock failed', async () => {
  installAuthServer({ session: 401, 'login/finish': 400 });
  await open();
  await click('Unlock');
  expect(screen.getByRole('alert')).toHaveTextContent('not accepted');
});

it('opens offline on the phone prompt and says so', async () => {
  remember();
  installAuthServer({ session: 'down' });
  await open('#/portfolio');
  expect(button('Unlock')).not.toBeInTheDocument();
  await click('Unlock offline');
  expect(heading()).toBe('Portfolio');
  expect(screen.getByRole('status')).toHaveTextContent(BANNER);
});

it('stays locked offline without a remembered passkey and says why', async () => {
  installAuthServer({ session: 'down' });
  await open();
  expect(button('Unlock offline')).not.toBeInTheDocument();
  expect(screen.getByText(/passkey that has already been used on this phone/)).toBeInTheDocument();
});

it('tries the server again', async () => {
  const server = installAuthServer({ session: 'down' });
  await open();
  server.answers.session = 200;
  await click('Try again');
  expect(heading()).toBe('Home');
  expect(screen.queryByText(BANNER)).not.toBeInTheDocument();
});

describe('the offline view on the next contact', () => {
  async function openOffline() {
    jest.useFakeTimers();
    remember();
    const server = installAuthServer({ session: 'down' });
    render(<MobileApp />);
    await act(async () => { await jest.advanceTimersByTimeAsync(0); });
    fireEvent.click(screen.getByRole('button', { name: 'Unlock offline' }));
    await act(async () => { await jest.advanceTimersByTimeAsync(0); });
    expect(screen.getByRole('status')).toHaveTextContent(BANNER);
    return server;
  }

  it.each([
    ['the online event', () => window.dispatchEvent(new Event('online'))],
    ['returning to the app', () => document.dispatchEvent(new Event('visibilitychange'))],
  ])('locks on a 401 found at %s', async (_name, fire) => {
    const server = await openOffline();
    server.answers.session = 401;
    await act(async () => { fire(); await jest.advanceTimersByTimeAsync(0); });
    expect(button('Unlock')).toBeInTheDocument();
  });

  it('goes online by itself when the session is still valid', async () => {
    const server = await openOffline();
    server.answers.session = 200;
    await act(async () => { await jest.advanceTimersByTimeAsync(30_000); });
    expect(screen.queryByText(BANNER)).not.toBeInTheDocument();
    expect(heading()).toBe('Home');
    server.fetch.mockClear();
    await act(async () => { await jest.advanceTimersByTimeAsync(60_000); });
    // The data polls go on; the session is not asked again.
    expect(server.calls()).not.toContain('GET session');
  });
});

it('returns to the lock screen when a data fetch reports a 401', async () => {
  installAuthServer();
  await open('#/watch');
  expect(heading()).toBe('Watch');
  act(() => reportUnauthorized());
  expect(button('Unlock')).toBeInTheDocument();
  expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
});

it('offers #/enrol only while locked', async () => {
  const server = installAuthServer({ session: 401 });
  await open('#/enrol');
  expect(heading()).toBe('Register passkey');
  cleanup();

  server.answers.session = 200;
  resetLockState();
  await open('#/enrol');
  expect(heading()).toBe('Home');
  expect(screen.getByRole('link', { name: 'Home' })).toHaveAttribute('aria-current', 'page');
});
