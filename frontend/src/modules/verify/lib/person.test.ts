import { batchProgress, boxAt, candidateColor, detailsOf, groupPeople, hitCandidate, nextInSession, nextToReview, ownerOf, personNote, pollNeeded, reviewKeyAction, reviewList, sessionProgress, statsLine } from "./person";

const track = [[1.0, 0.1, 0.1, 0.2, 0.3], [2.0, 0.3, 0.1, 0.4, 0.3], [3.0, 0.3, 0.5, 0.4, 0.7]];

describe("boxAt", () => {
  it("interpolates between the two nearest boxes", () => {
    const b = boxAt(track, 1.5)!;
    expect(b[0]).toBeCloseTo(0.2); expect(b[1]).toBeCloseTo(0.1); expect(b[2]).toBeCloseTo(0.3); expect(b[3]).toBeCloseTo(0.3);
    expect(boxAt(track, 2.5)![1]).toBeCloseTo(0.3);
  });
  it("is exact on a recorded time and holds the edge box for a moment beyond it", () => {
    expect(boxAt(track, 2.0)).toEqual([0.3, 0.1, 0.4, 0.3]);
    expect(boxAt(track, 0.9)).toEqual([0.1, 0.1, 0.2, 0.3]);
    expect(boxAt(track, 3.2)).toEqual([0.3, 0.5, 0.4, 0.7]);
  });
  it("is null well outside the track or for an empty one", () => {
    expect(boxAt(track, 0.5)).toBeNull();
    expect(boxAt(track, 3.5)).toBeNull();
    expect(boxAt([], 1)).toBeNull();
    expect(boxAt([[1, 0, 0, 1, 1]], 1)).toEqual([0, 0, 1, 1]);
  });
});

describe("hitCandidate", () => {
  const c = [{ rank: 1, box: [0.1, 0.1, 0.5, 0.9] }, { rank: 2, box: [0.3, 0.3, 0.4, 0.5] }, { rank: 3, box: [0.7, 0.1, 0.9, 0.9] }];
  it("finds the box under the click", () => {
    expect(hitCandidate(c, 0.15, 0.2)).toBe(1);
    expect(hitCandidate(c, 0.8, 0.5)).toBe(3);
  });
  it("prefers the smaller box when they overlap (the person in front)", () => {
    expect(hitCandidate(c, 0.35, 0.4)).toBe(2);
  });
  it("is null when the click is on nobody", () => {
    expect(hitCandidate(c, 0.6, 0.5)).toBeNull();
    expect(hitCandidate([], 0.5, 0.5)).toBeNull();
  });
});

describe("review and polling", () => {
  const marks = [{ id: 5, time_s: 30 }, { id: 2, time_s: 10 }, { id: 9, time_s: 20 }];
  it("lists marks needing a choice in video order", () => {
    expect(reviewList(marks, [5, 2])).toEqual([2, 5]);
    expect(reviewList(marks, [])).toEqual([]);
    expect(reviewList(marks, [77])).toEqual([]);
  });
  it("steps to the next one and wraps", () => {
    expect(nextToReview([2, 5], null)).toBe(2);
    expect(nextToReview([2, 5], 2)).toBe(5);
    expect(nextToReview([2, 5], 5)).toBe(2);
    expect(nextToReview([2, 5], 99)).toBe(2);
    expect(nextToReview([], 1)).toBeNull();
  });
  it("polls while something runs or a mark was just made, not otherwise", () => {
    expect(pollNeeded([3], null, 1000)).toBe(true);
    expect(pollNeeded([], 1000, 20_000)).toBe(true);
    expect(pollNeeded([], 1000, 40_000)).toBe(false);
    expect(pollNeeded([], null, 40_000)).toBe(false);
  });
  it("colours by rank and says what is going on", () => {
    expect(candidateColor(1)).not.toBe(candidateColor(2));
    expect(candidateColor(5)).toBe(candidateColor(1));
    expect(personNote("none", true, 0)).toMatch(/nobody/i);
    expect(personNote("none", null, 0)).toMatch(/not looked/i);
    expect(personNote("needs_choice", false, 2)).toMatch(/click/i);
    expect(personNote("chosen", true, 2)).toBe("");
  });
});

describe("stats and batches", () => {
  it("says how often the first pick was right", () => {
    expect(statsLine({ total: 0, auto: 0, confirmed: 0, corrected: 0, first_pick_right: null })).toBeNull();
    const t = statsLine({ total: 10, auto: 5, confirmed: 3, corrected: 2, first_pick_right: 0.8 })!;
    expect(t).toContain("8 of 10"); expect(t).toContain("80%"); expect(t).toContain("5 saved by itself"); expect(t).toContain("2 corrected");
  });
  it("follows a batch from the marks still being looked at", () => {
    expect(batchProgress(40, 40)).toEqual({ done: 0, total: 40, finished: false });
    expect(batchProgress(40, 12)).toEqual({ done: 28, total: 40, finished: false });
    expect(batchProgress(40, 0)).toEqual({ done: 40, total: 40, finished: true });
    expect(batchProgress(5, 9).done).toBe(0); // marks made meanwhile never push it below zero
  });
});

describe("review session", () => {
  const todo = [{ id: 5, time_s: 30 }, { id: 2, time_s: 10 }, { id: 9, time_s: 20 }];
  it("goes to the next mark after the current time, then wraps round", () => {
    expect(nextInSession(todo, 10)).toBe(9);
    expect(nextInSession(todo, 20)).toBe(5);
    expect(nextInSession(todo, 30)).toBe(2); // the end: back to the first one left
    expect(nextInSession(todo, -1)).toBe(2);
    expect(nextInSession(todo, 25)).toBe(5);
  });
  it("is null when nothing is left, and copes with a single mark", () => {
    expect(nextInSession([], 5)).toBeNull();
    expect(nextInSession([{ id: 1, time_s: 4 }], 99)).toBe(1);
  });
  it("counts progress as done + still to do", () => {
    expect(sessionProgress(0, 5)).toEqual({ index: 1, total: 5 });
    expect(sessionProgress(2, 3)).toEqual({ index: 3, total: 5 });
    expect(sessionProgress(4, 1)).toEqual({ index: 5, total: 5 });
  });
  it("picks a numbered person only if there is one", () => {
    expect(reviewKeyAction({ key: "1" }, [1, 2, 3], true)).toEqual({ type: "pick", rank: 1 });
    expect(reviewKeyAction({ key: "3" }, [1, 2, 3], false)).toEqual({ type: "pick", rank: 3 });
    expect(reviewKeyAction({ key: "3" }, [1, 2], true)).toBeNull(); // no third person: the key is left alone
    expect(reviewKeyAction({ key: "4" }, [1, 2, 3], true)).toBeNull();
  });
  it("0 and N mean none of these; S skips only inside a session", () => {
    expect(reviewKeyAction({ key: "0" }, [1], true)).toEqual({ type: "none" });
    expect(reviewKeyAction({ key: "n" }, [], false)).toEqual({ type: "none" });
    expect(reviewKeyAction({ key: "N" }, [], false)).toEqual({ type: "none" });
    expect(reviewKeyAction({ key: "s" }, [1], true)).toEqual({ type: "skip" });
    expect(reviewKeyAction({ key: "S" }, [1], true)).toEqual({ type: "skip" });
    expect(reviewKeyAction({ key: "s" }, [1], false)).toBeNull();
  });
  it("C means click the person yourself", () => {
    expect(reviewKeyAction({ key: "c" }, [], false)).toEqual({ type: "click" });
    expect(reviewKeyAction({ key: "C" }, [1, 2], true)).toEqual({ type: "click" });
    expect(reviewKeyAction({ key: "c", ctrlKey: true }, [], false)).toBeNull(); // copy stays copy
  });
  it("leaves other keys and keys with a modifier to the page", () => {
    for (const key of ["f", " ", "ArrowRight", "Escape", "x"]) expect(reviewKeyAction({ key }, [1, 2, 3], true)).toBeNull();
    expect(reviewKeyAction({ key: "1", ctrlKey: true }, [1], true)).toBeNull();
    expect(reviewKeyAction({ key: "s", metaKey: true }, [1], true)).toBeNull();
    expect(reviewKeyAction({ key: "0", altKey: true }, [1], true)).toBeNull();
  });
});

describe("people timeline", () => {
  const c = (id: number, time_s: number, direction: "in" | "out" | null, source: "auto" | "reviewer" = "auto", overridden = false) => ({ id, time_s, direction, source, overridden });
  it("splits the pictures into IN, OUT and other, each in time order", () => {
    const g = groupPeople([c(1, 30, "in"), c(2, 10, "out"), c(3, 5, "in"), c(4, 20, null), c(5, 10, "out"), c(6, 1, "out")]);
    expect(g.in.map((x) => x.id)).toEqual([3, 1]);
    expect(g.out.map((x) => x.id)).toEqual([6, 2, 5]); // equal times keep id order
    expect(g.other.map((x) => x.id)).toEqual([4]);
  });
  it("copes with nothing, and does not change the list it was given", () => {
    expect(groupPeople([])).toEqual({ in: [], out: [], other: [] });
    const list = [c(2, 9, "in"), c(1, 3, "in")];
    groupPeople(list);
    expect(list.map((x) => x.id)).toEqual([2, 1]);
  });
  it("describes where a picture came from", () => {
    expect(detailsOf(c(1, 1, "in", "auto"))).toBe("found by the computer");
    expect(detailsOf(c(1, 1, "in", "reviewer", false))).toBe("confirmed by you");
    expect(detailsOf(c(1, 1, "in", "reviewer", true))).toBe("chosen by you");
  });
});


describe("ownerOf", () => {
  const cams = [
    { videoId: 1, role: "out" as const, marks: [{ id: 10, time_s: 5, direction: "out" }, { id: 11, time_s: 9, direction: "in" }] },
    { videoId: 2, role: "in" as const, marks: [{ id: 20, time_s: 9.3, direction: "in" }, { id: 21, time_s: 5, direction: "out" }] },
  ];
  const off = { 1: 0, 2: 0 };
  it("is the row itself when its camera watches that door", () => expect(ownerOf({ id: 10, time_s: 5, direction: "out" }, 1, cams, off)).toBe(10));
  it("is the other camera's mark at that moment when it does not", () => expect(ownerOf({ id: 11, time_s: 9, direction: "in" }, 1, cams, off)).toBe(20));
  it("works the same from the other camera", () => expect(ownerOf({ id: 21, time_s: 5, direction: "out" }, 2, cams, off)).toBe(10));
  it("uses the cameras' alignment", () => expect(ownerOf({ id: 11, time_s: 9, direction: "in" }, 1, cams, { 1: 0, 2: -10 })).toBeNull()); // that mark would be 19.3 s on camera 1
  it("is null when nothing is near, or the mark has no direction", () => {
    expect(ownerOf({ id: 11, time_s: 50, direction: "in" }, 1, cams, off)).toBeNull();
    expect(ownerOf({ id: 12, time_s: 9, direction: null }, 1, cams, off)).toBeNull();
  });
  it("is the row itself for a camera that watches both doors, or a single camera", () => {
    expect(ownerOf({ id: 11, time_s: 9, direction: "in" }, 1, [{ ...cams[0], role: "both" }, cams[1]], off)).toBe(11);
    expect(ownerOf({ id: 5, time_s: 1, direction: "in" }, 7, [], {})).toBe(5);
  });
});
