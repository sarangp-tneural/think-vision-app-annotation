/** Who was it? Pure helpers for the person boxes (the data comes from the server, see docs/PERSON_IDENTIFICATION.md).
 *  Boxes are [x1, y1, x2, y2] and tracks are rows of [t, x1, y1, x2, y2], all normalised 0..1 of the picture. */

export type Box = [number, number, number, number];
export type Track = number[][];

/** How far outside its recorded window (seconds) a person's box is still shown, so it does not blink out at the edge. */
export const TRACK_MARGIN_S = 0.25;

/** The person's box at time t: interpolated between the two nearest recorded boxes, or null when t is outside the track. */
export function boxAt(track: Track, t: number, margin = TRACK_MARGIN_S): Box | null {
  if (track.length === 0) return null;
  const first = track[0], last = track[track.length - 1];
  if (t < first[0] - margin || t > last[0] + margin) return null;
  if (t <= first[0]) return [first[1], first[2], first[3], first[4]];
  if (t >= last[0]) return [last[1], last[2], last[3], last[4]];
  let hi = 1;
  while (track[hi][0] < t) hi++;
  const a = track[hi - 1], b = track[hi];
  const f = b[0] === a[0] ? 0 : (t - a[0]) / (b[0] - a[0]);
  return [a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f, a[3] + (b[3] - a[3]) * f, a[4] + (b[4] - a[4]) * f];
}

const area = (b: Box) => Math.max(0, b[2] - b[0]) * Math.max(0, b[3] - b[1]);

/** Which candidate was clicked? The click is inside their box; with overlapping boxes the smaller one (the person in front) wins. */
export function hitCandidate(cands: { rank: number; box: number[] }[], nx: number, ny: number): number | null {
  const hits = cands.filter((c) => nx >= c.box[0] && nx <= c.box[2] && ny >= c.box[1] && ny <= c.box[3]);
  if (hits.length === 0) return null;
  return hits.reduce((best, c) => (area(c.box as Box) < area(best.box as Box) ? c : best)).rank;
}

const COLORS = ["#00ff6a", "#ffe600", "#00d9ff", "#ff3df0"]; // vivid so they stand out on the picture: neon green, yellow, cyan, magenta (1 = the computer's first pick)
export const candidateColor = (rank: number) => COLORS[(Math.max(1, rank) - 1) % COLORS.length];

/** The marks to review, in the order they appear in the video. */
export function reviewList(marks: { id: number; time_s: number }[], needsChoice: number[]): number[] {
  const need = new Set(needsChoice);
  return marks.filter((m) => need.has(m.id)).sort((a, b) => a.time_s - b.time_s).map((m) => m.id);
}

export type CamRole = "in" | "out" | "both";
const roleAllows = (role: CamRole, direction: string | null) => role === "both" || direction === role;

/** Which mark carries the person behind a row of the marks list? In a counting session each camera only finds the people of its own door,
 *  so an IN row on the OUT camera is really about the IN mark the other camera made at that moment (mirrored marks sit at the same moment).
 *  `cams` has the main camera too; `offsets` are the cameras' alignment (lib/compare). Null when no camera can have it. */
export function ownerOf(row: { id: number; time_s: number; direction: string | null }, mainId: number, cams: { videoId: number; role: CamRole; marks: { id: number; time_s: number; direction: string | null }[] }[],
  offsets: Record<number, number>, window = 1.5): number | null {
  const main = cams.find((c) => c.videoId === mainId);
  if (!main || roleAllows(main.role, row.direction)) return row.id;
  let best: { id: number; d: number } | null = null;
  for (const c of cams) {
    if (c.videoId === mainId || !roleAllows(c.role, row.direction)) continue;
    for (const m of c.marks) {
      if (m.direction !== row.direction) continue;
      const d = Math.abs(m.time_s - (offsets[c.videoId] ?? 0) + (offsets[mainId] ?? 0) - row.time_s);
      if (d <= window && (!best || d < best.d)) best = { id: m.id, d };
    }
  }
  return best ? best.id : null;
}

/** The mark after `current` in the review list, wrapping round; the first one when `current` is not in it; null for an empty list. */
export function nextToReview(list: number[], current: number | null): number | null {
  if (list.length === 0) return null;
  const i = current === null ? -1 : list.indexOf(current);
  return list[(i + 1) % list.length];
}

/** Keep asking the server while something is being looked at, or for a short while after a mark was made. */
export const POLL_AFTER_MARK_MS = 30_000;
export function pollNeeded(running: number[], lastMarkAt: number | null, now: number): boolean {
  return running.length > 0 || (lastMarkAt !== null && now - lastMarkAt < POLL_AFTER_MARK_MS);
}

export function personNote(state: string, confident: boolean | null, candidates: number): string {
  if (state === "running") return "Looking for the person…";
  if (state === "failed") return "Could not look for the person (is the vision worker running and the model installed?)";
  if (state === "none" && confident !== null && candidates === 0) return "Nobody was found around this mark. Click the person yourself (C), or choose None of these.";
  if (state === "none") return "Not looked at yet.";
  if (state === "needs_choice") return "Click the right person, or none of these.";
  return "";
}

/** One plain sentence about how often the computer's first pick was right (null while there is nothing to say yet). */
export function statsLine(s: { total: number; auto: number; confirmed: number; corrected: number; first_pick_right: number | null }): string | null {
  if (s.total === 0 || s.first_pick_right === null) return null;
  const right = s.auto + s.confirmed;
  return `The computer's first pick was right for ${right} of ${s.total} saved pictures (${Math.round(s.first_pick_right * 100)}%): ${s.auto} saved by itself, ${s.confirmed} confirmed by you, ${s.corrected} corrected. Marks where you chose "None of these" are not counted.`;
}

/** Where a batch of "Identify all" is: how many are done, out of how many (marks still being looked at = running). */
export function batchProgress(total: number, running: number): { done: number; total: number; finished: boolean } {
  const done = Math.max(0, Math.min(total, total - running));
  return { done, total, finished: running === 0 };
}

// ---- a review session: going through every unsure mark without reopening it each time ----

/** The mark to open after the one at `currentTime`: the first remaining one after it, else wrap round to the first; null when none are left.
 *  `remaining` is the marks still to do (needing a choice and not handled in this session), in any order. */
export function nextInSession(remaining: { id: number; time_s: number }[], currentTime: number): number | null {
  if (remaining.length === 0) return null;
  const sorted = [...remaining].sort((a, b) => a.time_s - b.time_s);
  return (sorted.find((m) => m.time_s > currentTime) ?? sorted[0]).id;
}

/** "Mark 2 of 5": how many are done (+1 for the one on screen) out of done + still to do. */
export function sessionProgress(handled: number, remaining: number): { index: number; total: number } {
  return { index: handled + 1, total: handled + remaining };
}

export type ReviewKey = { type: "pick"; rank: number } | { type: "none" } | { type: "click" } | { type: "skip" } | null;

/** What a key does while a review is open. Digits pick that numbered person (only if there is one); 0 or N = none of these;
 *  C = click the person yourself; S = skip to the next mark (only in a session). Anything else, or a key with a modifier, is left to the page. */
export function reviewKeyAction(e: { key: string; ctrlKey?: boolean; altKey?: boolean; metaKey?: boolean }, ranks: number[], inSession: boolean): ReviewKey {
  if (e.ctrlKey || e.altKey || e.metaKey) return null;
  if (/^[1-9]$/.test(e.key)) { const rank = Number(e.key); return ranks.includes(rank) ? { type: "pick", rank } : null; }
  if (e.key === "0" || e.key === "n" || e.key === "N") return { type: "none" };
  if (e.key === "c" || e.key === "C") return { type: "click" };
  if ((e.key === "s" || e.key === "S") && inSession) return { type: "skip" };
  return null;
}

// ---- the People timeline at the bottom of the page: IN on one row, OUT on the other ----

interface CropLike { id: number; time_s: number; direction: "in" | "out" | null; source: "auto" | "reviewer"; overridden: boolean }

/** The pictures split by direction, each lane in time order (ties by id). `other` holds marks that have no IN/OUT direction. */
export function groupPeople<T extends CropLike>(crops: T[]): { in: T[]; out: T[]; other: T[] } {
  const byTime = (a: T, b: T) => a.time_s - b.time_s || a.id - b.id;
  return {
    in: crops.filter((c) => c.direction === "in").sort(byTime),
    out: crops.filter((c) => c.direction === "out").sort(byTime),
    other: crops.filter((c) => c.direction === null).sort(byTime),
  };
}

/** How a picture came to be, in the same words as the People dialog. */
export function detailsOf(c: { source: "auto" | "reviewer"; overridden: boolean }): string {
  return c.source === "auto" ? "found by the computer" : c.overridden ? "chosen by you" : "confirmed by you";
}

