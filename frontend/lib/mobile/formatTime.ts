/** Phone-local time (MOBILE-P1b B4, #762). */
const pad = (n: number) => String(n).padStart(2, '0');

/** "15:00" for today, "2026-12-01 15:00" for any other day. */
export function formatLocalTime(ms: number, now: number = Date.now()): string {
  const at = new Date(ms);
  const time = `${pad(at.getHours())}:${pad(at.getMinutes())}`;
  if (at.toDateString() === new Date(now).toDateString()) return time;
  return `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${time}`;
}
