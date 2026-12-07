/** A JSON object: not null, not an array. In its own module so that the phone
 *  app can use it (through lib/configHealth.ts) without loading a store. */
export function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}
