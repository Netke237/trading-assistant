import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { fixture, installAuthenticator, installAuthServer, type Answer } from '../../../__mocks__/mobileAuthFakes';
import { CREDENTIAL_ID_KEY } from '@/lib/mobile/passkey';
import { EnrolScreen } from '../EnrolScreen';

beforeEach(() => {
  localStorage.clear();
  setApiBase('https://api.example');
});
afterEach(() => {
  cleanup();
  setApiBase(null);
});

async function submit(code = '123456', label = 'Xiaomi 13T Pro') {
  render(<EnrolScreen />);
  fireEvent.change(screen.getByLabelText('6-digit code'), { target: { value: code } });
  fireEvent.change(screen.getByLabelText('Name for this passkey'), { target: { value: label } });
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name: 'Register' }));
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

it('registers the passkey and explains how to add the spare', async () => {
  const server = installAuthServer();
  installAuthenticator();
  await submit(' 123456 ', '  Xiaomi 13T Pro ');
  expect(server.sentBody('register/finish')).toStrictEqual({
    code: '123456', label: 'Xiaomi 13T Pro', credential: fixture.registration.credential,
  });
  expect(localStorage.getItem(CREDENTIAL_ID_KEY)).toBe(fixture.registration.credential.id);
  expect(screen.getByText('Passkey registered.')).toBeInTheDocument();
  expect(screen.getByText(/python -m app\.cli\.mobile_auth enrol/)).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Back to unlock' })).toHaveAttribute('href', '#/home');
});

it.each([
  ['12345', 'phone'],
  ['abcdef', 'phone'],
  ['123456', '   '],
])('sends nothing for code "%s" and name "%s"', async (code, label) => {
  const server = installAuthServer();
  installAuthenticator();
  await submit(code, label);
  expect(server.fetch).not.toHaveBeenCalled();
  expect(screen.getByRole('alert')).toBeInTheDocument();
});

it.each([
  ['register/begin', 400, 'That code did not work'],
  ['register/finish', 400, 'That code did not work'],
  ['register/begin', 429, 'Too many tries, wait a minute'],
  ['register/begin', 403, 'Origin or access refused - check the setup guide'],
  ['register/finish', 500, 'The server answered with an error (500)'],
  ['register/begin', 'down', 'Cannot reach the server - check the VPN'],
])('explains %s answering %s', async (path, answer, text) => {
  installAuthServer({ [path]: answer as Answer });
  installAuthenticator();
  await submit();
  expect(screen.getByRole('alert')).toHaveTextContent(text);
  expect(screen.queryByText('Passkey registered.')).not.toBeInTheDocument();
  expect(localStorage.length).toBe(0);
});

it.each([
  ['InvalidStateError', 'already has a passkey'],
  ['NotAllowedError', 'cancelled or timed out'],
])('explains the %s from the phone prompt', async (name, text) => {
  const server = installAuthServer();
  installAuthenticator().create.mockRejectedValue(new DOMException('no', name));
  await submit();
  expect(screen.getByRole('alert')).toHaveTextContent(text);
  expect(server.calls()).toEqual(['POST register/begin']);
});

it('says so when the browser has no passkeys', async () => {
  const server = installAuthServer();
  Object.defineProperty(window, 'PublicKeyCredential', { configurable: true, value: undefined });
  await submit();
  expect(screen.getByRole('alert')).toHaveTextContent('does not support passkeys');
  expect(server.fetch).not.toHaveBeenCalled();
});
