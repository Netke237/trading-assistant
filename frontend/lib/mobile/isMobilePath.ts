/**
 * Is this a phone-app path (MOBILE-P1b B2, #760)? The desktop-only wrappers in
 * the root layout skip exactly these. Not a bare prefix: `/more` is not `/m`.
 */
export function isMobilePath(pathname: string | null): boolean {
  return pathname === '/m' || pathname?.startsWith('/m/') === true;
}
