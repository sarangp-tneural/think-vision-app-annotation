/** Lining up videos that were recorded at the same time, for the side-by-side player. Pure, so it can be tested. */

export interface CmpVideo { id: number; started_at: string | null; duration_s: number | null }
export type Nudges = Record<number, number>; // seconds added to a video's guessed offset (by hand, with the ◀ ▶ buttons of a tile)

export interface Alignment {
  /** Video time of each video at shared time 0: video.currentTime = shared + offsets[id]. */
  offsets: Record<number, number>;
  /** How long the overlap lasts (shared time runs 0..length). 0 when they do not overlap. */
  length: number;
  /** Where the overlap starts on the raw axis; needed to keep the picture still when the alignment changes. */
  start: number;
  warnings: string[];
}

export const MAX_TILES = 6;
export const MIN_OVERLAP_S = 5;
const ms = (s: string) => new Date(s).getTime();

/** First guess of each video's offset on one raw axis (0 = the moment the last camera started), from the recorded start times. */
export function baseOffsets(videos: CmpVideo[]): { base: Record<number, number>; unknown: number[] } {
  const stamped = videos.filter((v) => v.started_at);
  const t0 = stamped.length ? Math.max(...stamped.map((v) => ms(v.started_at as string))) : 0;
  const base: Record<number, number> = {};
  const unknown: number[] = [];
  for (const v of videos) {
    if (v.started_at) base[v.id] = (t0 - ms(v.started_at)) / 1000;
    else { base[v.id] = 0; if (videos.length > 1) unknown.push(v.id); }
  }
  return { base, unknown };
}

/** Where every video should be at shared time 0, and how long they overlap. Only the overlap plays, so every tile always has a picture. */
export function alignVideos(videos: CmpVideo[], nudges: Nudges = {}): Alignment {
  const { base, unknown } = baseOffsets(videos);
  const o: Record<number, number> = {};
  for (const v of videos) o[v.id] = base[v.id] + (nudges[v.id] ?? 0);
  const starts = videos.map((v) => -o[v.id]);
  const ends = videos.map((v) => (v.duration_s ?? Infinity) - o[v.id]);
  const start = Math.max(0, ...starts);
  const rawEnd = Math.min(...ends);
  const end = Number.isFinite(rawEnd) ? rawEnd : start;
  const length = Math.max(0, end - start);
  const offsets: Record<number, number> = {};
  for (const v of videos) offsets[v.id] = start + o[v.id];
  const warnings: string[] = [];
  if (unknown.length) warnings.push("Some videos have no recorded start time, so they cannot be lined up automatically. Nudge a tile with its ◀ ▶ buttons until the same moment shows in all of them.");
  if (videos.length > 1 && length < MIN_OVERLAP_S) warnings.push(length <= 0 ? "These videos were not recorded at the same time: there is nothing that overlaps." : `These videos overlap for only ${length.toFixed(1)} s.`);
  return { offsets, length, start, warnings };
}

export const MIN_COUNT_OVERLAP_S = 10;

/** Can these be counted together? Every video needs a recorded start time and a length, and they must overlap for long enough. */
export function canCountTogether(videos: CmpVideo[], nudges: Nudges = {}): { ok: boolean; why: string } {
  if (videos.length < 2) return { ok: false, why: "Pick at least two videos." };
  if (videos.some((v) => !v.started_at || !v.duration_s)) return { ok: false, why: "Some videos have no recorded start time, so their timelines cannot be trusted." };
  const a = alignVideos(videos, nudges);
  if (a.length < MIN_COUNT_OVERLAP_S) return { ok: false, why: "They were not recorded at the same time for long enough." };
  return { ok: true, why: "" };
}

/** The time in video `to` of the instant that is `t` in video `from`. */
export const mapTime = (t: number, offsets: Record<number, number>, from: number, to: number) => t - (offsets[from] ?? 0) + (offsets[to] ?? 0);

/** Shared time that keeps the same instant on screen after the alignment changed from `before` to `after`. */
export const keepInstant = (before: Alignment, after: Alignment, shared: number) => before.start + shared - after.start;

/** Columns for n tiles. */
export function columnsFor(n: number): number {
  if (n <= 1) return 1;
  if (n === 2) return 2;
  if (n === 3) return 3;
  if (n === 4) return 2;
  return 3;
}

export const nudgeKey = (ids: number[]) => "sv_cmp:" + [...ids].sort((a, b) => a - b).join(",");

export const MAX_COUNT_TILES = 3;
/** The counting page with the other cameras following the first (up to 3 cameras). It checks the timelines itself and falls back to the viewer. */
export const countUrl = (ids: number[]) => `/videos/${ids[0]}?with=${ids.slice(1, MAX_COUNT_TILES).join(",")}`;
/** The viewer that only watches, up to 6 videos. */
export const watchUrl = (ids: number[]) => `/compare?ids=${ids.slice(0, MAX_TILES).join(",")}`;
