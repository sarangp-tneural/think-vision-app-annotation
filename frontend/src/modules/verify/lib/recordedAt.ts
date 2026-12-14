/** "Recorded at": when a video REALLY started, so the time people spent in the shop can be shown in real time. Pure helpers. */

const pad = (n: number) => String(n).padStart(2, "0");

/** A plausible local time from the pieces, or null (month 13, 31 February... are rejected, not rolled over). */
function make(y: number, mo: number, d: number, h: number, mi: number, s = 0): Date | null {
  if (y < 2000 || y > 2100) return null;
  const t = new Date(y, mo - 1, d, h, mi, s);
  return t.getFullYear() === y && t.getMonth() === mo - 1 && t.getDate() === d && t.getHours() === h && t.getMinutes() === mi ? t : null;
}

/** Guess the start time from a file name such as "mira road - entrance 2026-12-01 07_55.mp4", "cam1 2026-11-19 09:23:10.mp4" or
 *  "20261201_075500.mp4". The time is read as the viewer's local time. null when nothing in the name looks like a date and time. */
export function guessRecordedAt(name: string): Date | null {
  const base = name.replace(/\.[^./\\]+$/, "");
  const a = /(\d{4})[-_.](\d{2})[-_.](\d{2})[ T_-]+(\d{2})[:_.h-](\d{2})(?:[:_.-](\d{2}))?(?!\d)/.exec(base);
  if (a) return make(+a[1], +a[2], +a[3], +a[4], +a[5], a[6] ? +a[6] : 0);
  const b = /(?<!\d)(\d{4})(\d{2})(\d{2})[_ T-](\d{2})(\d{2})(\d{2})?(?!\d)/.exec(base);
  return b ? make(+b[1], +b[2], +b[3], +b[4], +b[5], b[6] ? +b[6] : 0) : null;
}

/** The value of a <input type="datetime-local" step="1"> for this time, in the viewer's local time ("" for none). */
export function toInputValue(d: Date | string | null | undefined): string {
  if (!d) return "";
  const t = typeof d === "string" ? new Date(d) : d;
  if (Number.isNaN(t.getTime())) return "";
  return `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}T${pad(t.getHours())}:${pad(t.getMinutes())}:${pad(t.getSeconds())}`;
}

/** The ISO time (UTC, with a zone) the server wants, from an input's value; null for an empty or invalid one. */
export function fromInputValue(v: string): string | null {
  if (!v) return null;
  const t = new Date(v);
  return Number.isNaN(t.getTime()) ? null : t.toISOString();
}
