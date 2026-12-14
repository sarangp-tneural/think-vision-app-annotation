import type { StorageTag, StorageVideo } from "../api";
import { fmtBytes } from "./format";

export const TAG_LABEL: Record<StorageTag, string> = { no_marks: "No marks yet", no_result: "No Sakshi result", has_people: "Has people pictures" };
export const TAG_HINT: Record<StorageTag, string> = {
  no_marks: "Nothing was counted on this video yet: deleting the file means it can never be counted",
  no_result: "No Sakshi result entered yet",
  has_people: "People pictures were saved from this video (they stay)",
};

/** Bytes that deleting these files would free. */
export function selectionBytes(items: StorageVideo[], selected: Set<number>): number {
  return items.reduce((n, v) => (selected.has(v.id) ? n + v.disk_bytes : n), 0);
}

/** What the reviewer should know before deleting: how many of the chosen videos are not counted yet / have no Sakshi result. */
export function riskSummary(items: StorageVideo[], selected: Set<number>): { count: number; noMarks: number; noResult: number } {
  const chosen = items.filter((v) => selected.has(v.id));
  return { count: chosen.length, noMarks: chosen.filter((v) => v.mark_total === 0).length, noResult: chosen.filter((v) => !v.sakshi_entered).length };
}

/** "3 videos, frees about 4.2 GB". */
export function freesLine(count: number, bytes: number): string {
  return `${count} video${count === 1 ? "" : "s"}, frees about ${fmtBytes(bytes)}`;
}

/** The rule field: empty = no rule, else whole days 1..3650. Returns an error text, or null when fine. */
export function validateDays(text: string): string | null {
  const t = text.trim();
  if (t === "") return null;
  if (!/^\d+$/.test(t)) return "Whole days only";
  const n = Number(t);
  return n < 1 || n > 3650 ? "1 to 3650 days" : null;
}

/** Percent of `part` in `total` for a bar (0..100). */
export function pctOf(part: number, total: number): number {
  return total > 0 ? Math.min(100, Math.max(0, (part / total) * 100)) : 0;
}

/** "42 days ago" / "today" for the age of a video. */
export function ageText(iso: string, now = Date.now()): string {
  const d = Math.floor((now - new Date(iso).getTime()) / 86_400_000);
  return d <= 0 ? "today" : d === 1 ? "1 day ago" : `${d} days ago`;
}
