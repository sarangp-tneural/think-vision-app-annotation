/** Matching an OUT person with the earlier IN person (the confirm card). Pure helpers; the page and the card use them. */

export interface MatchCrop { id: number; direction: "in" | "out" | null; time_s: number; matched_crop_id?: number | null; match_source?: string | null }

/** OUT pictures still to check, in time order. Checked = matched with an IN picture (that still exists) or marked "nobody". */
export function unmatchedOuts<T extends MatchCrop>(crops: T[]): T[] {
  const ids = new Set(crops.map((c) => c.id));
  return crops
    .filter((c) => c.direction === "out" && !(c.match_source === "none" || (c.match_source === "reviewer" && c.matched_crop_id != null && ids.has(c.matched_crop_id))))
    .sort((a, b) => a.time_s - b.time_s || a.id - b.id);
}

export type MatchKey = { type: "pick"; rank: number } | { type: "none" } | { type: "skip" } | { type: "back" } | { type: "close" } | { type: "video" } | null;

/** What a key does while the confirm card is open: 1-3 confirm that IN person (only if shown), 0/N nobody, S/Space skip, Backspace undo the last answer,
 *  V show the video at this moment, Esc close. A key with Ctrl/Alt/Meta is left to the page. */
export function matchKeyAction(e: { key: string; ctrlKey?: boolean; altKey?: boolean; metaKey?: boolean }, ranks: number[]): MatchKey {
  if (e.ctrlKey || e.altKey || e.metaKey) return null;
  if (e.key === "Escape") return { type: "close" };
  if (/^[1-9]$/.test(e.key)) { const rank = Number(e.key); return ranks.includes(rank) ? { type: "pick", rank } : null; }
  if (e.key === "0" || e.key === "n" || e.key === "N") return { type: "none" };
  if (e.key === "s" || e.key === "S" || e.key === " ") return { type: "skip" };
  if (e.key === "Backspace") return { type: "back" };
  if (e.key === "v" || e.key === "V") return { type: "video" };
  return null;
}

/** For each picture: the picture it is paired with (an OUT with its IN, an IN with the OUT that claimed it). */
export function pairsOf<T extends MatchCrop>(crops: T[]): Map<number, T> {
  const byId = new Map(crops.map((c) => [c.id, c]));
  const out = new Map<number, T>();
  for (const c of crops) {
    if (c.direction !== "out" || c.match_source !== "reviewer" || c.matched_crop_id == null) continue;
    const i = byId.get(c.matched_crop_id);
    if (!i) continue;
    out.set(c.id, i);
    out.set(i.id, c); // an IN claimed twice shows the later OUT; the pairing is still right for the OUT side
  }
  return out;
}

/** "Match 3 of 12". */
export function matchProgress(done: number, left: number): string { return `${Math.min(done + 1, done + left)} of ${done + left}`; }

/** Similarity as a whole percent for people to read ("82%"), clamped to 0..99 (the computer only suggests). */
export function percent(score: number): number { return Math.max(0, Math.min(99, Math.round(score * 100))); }
