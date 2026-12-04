import { useEffect } from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import { ApiBaseInit } from '../ApiBaseInit';
import { getApiBase, getWsBase, setApiBase } from '@/lib/apiBase';

const DEFAULT_BASE = getApiBase();
let original: jest.Mock;
let duringRender: string[] = [];
let childRendered = 0;

function Child() {
  childRendered += 1;
  duringRender.push(getWsBase());
  useEffect(() => { void window.fetch(`${getApiBase()}/health`); }, []);
  return <p>child</p>;
}

beforeEach(() => {
  original = jest.fn(() => Promise.resolve());
  window.fetch = original as unknown as typeof fetch;
  duringRender = [];
  childRendered = 0;
});

afterEach(() => {
  cleanup();
  setApiBase(null);
});

it('sets the address and installs mobileFetch before any child renders or runs an effect', () => {
  render(<ApiBaseInit apiBase=" https://api.example/ "><Child /></ApiBaseInit>);
  expect(screen.getByText('child')).toBeInTheDocument();
  expect(duringRender[0]).toBe('wss://api.example');
  expect(original).toHaveBeenCalledWith('https://api.example/health', { credentials: 'include' });
});

it.each([
  ['missing', null],
  ['empty', ''],
  ['blank', '   '],
  ['only slashes', '/'],
  ['without a scheme', 'api.example'],
])('shows "not configured" and loads nothing when the address is %s', (_name, value) => {
  render(<ApiBaseInit apiBase={value}><Child /></ApiBaseInit>);
  expect(screen.getByText('Phone API address not configured')).toBeInTheDocument();
  expect(childRendered).toBe(0);
  expect(getApiBase()).toBe(DEFAULT_BASE);
  expect(window.fetch).toBe(original);
  expect(original).not.toHaveBeenCalled();
});
