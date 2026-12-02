import { act, cleanup, render, screen } from '@testing-library/react';
import { MobileApp } from '../MobileApp';

let original: jest.Mock;

beforeEach(() => {
  window.location.hash = '';
  original = jest.fn(() => Promise.resolve());
  window.fetch = original as unknown as typeof fetch;
});
afterEach(cleanup);

function go(hash: string) {
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  });
}

const heading = () => screen.getByRole('heading', { level: 1 }).textContent;

it('starts on the screen named by the hash', () => {
  window.location.hash = '#/watch';
  render(<MobileApp />);
  expect(heading()).toBe('Watch');
});

it('follows the hash through every screen', () => {
  render(<MobileApp />);
  expect(heading()).toBe('Home');
  for (const [hash, title] of [
    ['#/portfolio', 'Portfolio'], ['#/watch', 'Watch'], ['#/more', 'More'],
    ['#/chart/AAPL', 'AAPL'], ['#/enrol', 'Register passkey'], ['#/home', 'Home'],
  ]) {
    go(hash);
    expect(heading()).toBe(title);
  }
});

it('marks the current tab and hides the tab bar on enrol', () => {
  render(<MobileApp />);
  go('#/portfolio');
  expect(screen.getByRole('link', { name: 'Portfolio' })).toHaveAttribute('aria-current', 'page');
  expect(screen.getByRole('link', { name: 'Home' })).not.toHaveAttribute('aria-current');
  expect(screen.getByRole('link', { name: 'Home' })).toHaveAttribute('href', '#/home');
  go('#/enrol');
  expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
});

it('has no control that writes and makes no request', () => {
  const view = render(<MobileApp />);
  for (const hash of ['#/home', '#/portfolio', '#/watch', '#/more', '#/chart/AAPL', '#/enrol']) {
    go(hash);
    expect(view.container.querySelectorAll('button, input, select, textarea, form')).toHaveLength(0);
  }
  expect(original).not.toHaveBeenCalled();
});
