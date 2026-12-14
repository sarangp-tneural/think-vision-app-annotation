import { alignVideos, canCountTogether, countUrl, mapTime, watchUrl, columnsFor, keepInstant, nudgeKey, type CmpVideo } from "./compare";

const v = (id: number, startSec: number | null, dur: number | null): CmpVideo => ({ id, started_at: startSec === null ? null : new Date(1_700_000_000_000 + startSec * 1000).toISOString(), duration_s: dur });

describe("alignVideos", () => {
  it("starts at the latest camera and skips the head of the earlier ones", () => {
    const a = alignVideos([v(1, 0, 600), v(2, 3, 600)]);
    expect(a.offsets[2]).toBeCloseTo(0);
    expect(a.offsets[1]).toBeCloseTo(3);
    expect(a.length).toBeCloseTo(597); // video 2 ends 3 s after video 1 would at the same instant, so the overlap is 597 s
  });
  it("plays only the overlap when the lengths differ", () => {
    const a = alignVideos([v(1, 0, 600), v(2, 0, 300), v(3, 1, 900)]);
    expect(a.length).toBeCloseTo(299);
  });
  it("works for three videos and keeps ids apart", () => {
    const a = alignVideos([v(1, 2, 100), v(2, 0, 100), v(3, 1, 100)]);
    expect(a.offsets[1]).toBeCloseTo(0);
    expect(a.offsets[2]).toBeCloseTo(2);
    expect(a.offsets[3]).toBeCloseTo(1);
  });
  it("warns when nothing overlaps", () => {
    const a = alignVideos([v(1, 0, 60), v(2, 500, 60)]);
    expect(a.length).toBe(0);
    expect(a.warnings.join(" ")).toMatch(/not recorded at the same time/);
  });
  it("warns about videos without a start time and still plays them", () => {
    const a = alignVideos([v(1, 0, 100), v(2, null, 100)]);
    expect(a.warnings.join(" ")).toMatch(/no recorded start time/);
    expect(a.length).toBeGreaterThan(0);
  });
  it("a single video has no warnings", () => expect(alignVideos([v(1, 0, 100)]).warnings).toEqual([]));
  it("a nudge moves one tile later in its own video", () => {
    const a = alignVideos([v(1, 0, 100), v(2, 0, 100)], { 2: 1.5 });
    expect(a.offsets[2] - a.offsets[1]).toBeCloseTo(1.5);
  });
});

describe("keepInstant", () => {
  it("keeps the same instant on screen when a nudge moves the start of the overlap", () => {
    const vids = [v(1, 0, 600), v(2, 0, 600)];
    const before = alignVideos(vids);
    const after = alignVideos(vids, { 2: -4 }); // tile 2 now shows earlier content, so the overlap starts later
    const shared = keepInstant(before, after, 10);
    expect(shared + after.offsets[1]).toBeCloseTo(10 + before.offsets[1]);
  });
});

describe("layout", () => {
  it.each([[1, 1], [2, 2], [3, 3], [4, 2], [5, 3], [6, 3]])("%i tiles use %i columns", (n, c) => expect(columnsFor(n)).toBe(c));
  it("the nudge key does not depend on the order", () => expect(nudgeKey([3, 1, 2])).toBe(nudgeKey([1, 2, 3])));
});

describe("counting together", () => {
  it("accepts videos recorded at the same time", () => expect(canCountTogether([v(1, 0, 600), v(2, 2, 600)]).ok).toBe(true));
  it("refuses a video without a start time", () => expect(canCountTogether([v(1, 0, 600), v(2, null, 600)]).ok).toBe(false));
  it("refuses videos that barely overlap", () => expect(canCountTogether([v(1, 0, 60), v(2, 55, 60)]).ok).toBe(false));
  it("refuses a single video", () => expect(canCountTogether([v(1, 0, 600)]).ok).toBe(false));
  it("maps a moment of one video to the matching moment of another", () => {
    const a = alignVideos([v(1, 0, 600), v(2, 3, 600)]); // video 1 started 3 s earlier
    expect(mapTime(13, a.offsets, 1, 2)).toBeCloseTo(10); // 13 s into video 1 is 10 s into video 2
    expect(mapTime(10, a.offsets, 2, 1)).toBeCloseTo(13);
  });
});

describe("where the buttons go", () => {
  it("counts with the first video as the main one", () => expect(countUrl([4, 5, 6])).toBe("/videos/4?with=5,6"));
  it("counts at most three cameras", () => expect(countUrl([1, 2, 3, 4])).toBe("/videos/1?with=2,3"));
  it("watches up to six", () => expect(watchUrl([1, 2, 3, 4, 5, 6, 7])).toBe("/compare?ids=1,2,3,4,5,6"));
});
