// Kept free of react-router so it can be unit tested on its own.
export const VERIFY_BASE = "/verify";

/** "/videos/3?t=1" -> "/verify/videos/3?t=1"; "/" -> "/verify"; relative paths and already-prefixed ones are unchanged. */
export function verifyPath(p: string): string {
  if (!p.startsWith("/") || p === VERIFY_BASE || p.startsWith(VERIFY_BASE + "/") || p.startsWith(VERIFY_BASE + "?")) return p;
  return p === "/" ? VERIFY_BASE : VERIFY_BASE + p;
}
