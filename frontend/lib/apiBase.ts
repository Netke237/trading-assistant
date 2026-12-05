/**
 * The backend address, read at use time (MOBILE-P1b B1, #759).
 *
 * The desktop never sets an override, so it keeps the build-time address. The
 * phone route sets one at runtime, so callers must not store the result in a
 * module constant.
 */
let override: string | null = null;
const listeners: Array<() => void> = [];

export function getApiBase(): string {
  // NEXT_PUBLIC_* is only inlined by Next when written out literally.
  return override ?? process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000';
}

export function getWsBase(): string {
  return getApiBase().replace(/^http/, 'ws');
}

/** `null` removes the override. */
export function setApiBase(url: string | null): void {
  override = url;
  listeners.forEach((listener) => listener());
}

/** For a module that has to keep an exported value in step (`API_BASE_URL`). */
export function onApiBaseChange(listener: () => void): void {
  listeners.push(listener);
}
