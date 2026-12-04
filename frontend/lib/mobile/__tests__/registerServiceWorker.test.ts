import { registerMobileServiceWorker } from '../registerServiceWorker';

const env = process.env as Record<string, string | undefined>;
const saved = env.NODE_ENV;
let register: jest.Mock;

beforeEach(() => {
  register = jest.fn(() => Promise.resolve());
  Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: { register } });
});
afterEach(() => {
  env.NODE_ENV = saved;
  delete (navigator as unknown as { serviceWorker?: unknown }).serviceWorker;
});

it('registers /m-sw.js with scope /m in a production build', () => {
  env.NODE_ENV = 'production';
  registerMobileServiceWorker();
  expect(register).toHaveBeenCalledWith('/m-sw.js', { scope: '/m' });
});

it('does not register in development, where chunk names are not content-hashed', () => {
  env.NODE_ENV = 'development';
  registerMobileServiceWorker();
  expect(register).not.toHaveBeenCalled();
});

it('does nothing where service workers are unavailable, and survives a rejected registration', async () => {
  env.NODE_ENV = 'production';
  register.mockImplementation(() => Promise.reject(new Error('insecure origin')));
  expect(() => registerMobileServiceWorker()).not.toThrow();
  await Promise.resolve();
  delete (navigator as unknown as { serviceWorker?: unknown }).serviceWorker;
  expect(() => registerMobileServiceWorker()).not.toThrow();
});
