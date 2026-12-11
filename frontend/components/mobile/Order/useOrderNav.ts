/** Moves to another hash route. The phone app listens to `hashchange`. */
export function goTo(hash: string): void {
  window.location.hash = hash;
}
