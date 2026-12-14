/** Showing visits: how long people stayed, in real time. Pure helpers (the page and the panel use them). */

/** "45 s", "4 min 05 s", "1 h 02 min": a stay for people to read. */
export function fmtStay(sec: number | null | undefined): string {
  if (sec === null || sec === undefined || !Number.isFinite(sec)) return "–";
  const s = Math.round(sec);
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min ${String(s % 60).padStart(2, "0")} s`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

/** The clock time of day, in the viewer's local time: "14:32:05". */
export function fmtClock(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "–";
  return d.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

/** Date and time: "1 Dec 2026, 07:55:10". */
export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "–";
  return d.toLocaleString([], { day: "numeric", month: "short", year: "numeric", hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

/** 0..1 -> "37.5%" (one decimal, none when whole); "–" for no rate. */
export function fmtRate(r: number | null | undefined): string {
  if (r === null || r === undefined) return "–";
  const p = Math.round(r * 1000) / 10;
  return `${Number.isInteger(p) ? p.toFixed(0) : p.toFixed(1)}%`;
}

/** The bounce time as minutes and seconds for the settings fields. */
export const splitBounce = (sec: number) => ({ min: Math.floor(sec / 60), sec: sec % 60 });
export const joinBounce = (min: number, sec: number) => Math.round(min) * 60 + Math.round(sec);
export const BOUNCE_MIN_S = 5;
export const BOUNCE_MAX_S = 86400;
/** null when the bounce time is acceptable, else the message. */
export function bounceError(total: number): string | null {
  if (!Number.isFinite(total)) return "Enter the time as numbers.";
  if (total < BOUNCE_MIN_S) return `At least ${BOUNCE_MIN_S} seconds.`;
  if (total > BOUNCE_MAX_S) return "At most 24 hours.";
  return null;
}

export type VisitSort = "in" | "stay";
/** The visits in the order asked for: by IN time (earliest first) or by stay (longest first). A copy, the list is not changed. */
export function sortVisits<T extends { in_at: string; stay_s: number }>(v: T[], by: VisitSort): T[] {
  return [...v].sort(by === "stay" ? (a, b) => b.stay_s - a.stay_s : (a, b) => a.in_at.localeCompare(b.in_at));
}
