/** Its own module so that tests can replace it (MOBILE-P1b B3, #761). */
export function reloadPage(): void {
  window.location.reload();
}
