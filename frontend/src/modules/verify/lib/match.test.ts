import { matchKeyAction, matchProgress, pairsOf, percent, unmatchedOuts } from "./match";

const c = (id: number, direction: "in" | "out" | null, time_s: number, extra: object = {}) => ({ id, direction, time_s, ...extra });

describe("unmatchedOuts", () => {
  it("lists only OUT pictures not yet checked, in time order", () => {
    const crops = [c(1, "in", 1), c(2, "out", 9), c(3, "out", 4), c(4, "out", 6, { match_source: "none" }),
      c(5, "out", 7, { match_source: "reviewer", matched_crop_id: 1 }), c(6, null, 2)];
    expect(unmatchedOuts(crops).map((x) => x.id)).toEqual([3, 2]);
  });
  it("brings back an OUT whose IN picture was deleted", () => {
    expect(unmatchedOuts([c(2, "out", 9, { match_source: "reviewer", matched_crop_id: 77 })]).map((x) => x.id)).toEqual([2]);
  });
});

describe("matchKeyAction", () => {
  it("picks a shown number, none, skip, back, video and close", () => {
    expect(matchKeyAction({ key: "2" }, [1, 2, 3])).toEqual({ type: "pick", rank: 2 });
    expect(matchKeyAction({ key: "3" }, [1, 2])).toBeNull();
    for (const k of ["0", "n", "N"]) expect(matchKeyAction({ key: k }, [])).toEqual({ type: "none" });
    for (const k of ["s", "S", " "]) expect(matchKeyAction({ key: k }, [])).toEqual({ type: "skip" });
    expect(matchKeyAction({ key: "Backspace" }, [])).toEqual({ type: "back" });
    expect(matchKeyAction({ key: "v" }, [])).toEqual({ type: "video" });
    expect(matchKeyAction({ key: "Escape" }, [])).toEqual({ type: "close" });
  });
  it("leaves modified and unknown keys to the page", () => {
    expect(matchKeyAction({ key: "1", ctrlKey: true }, [1])).toBeNull();
    expect(matchKeyAction({ key: "x" }, [1])).toBeNull();
  });
});

describe("pairsOf", () => {
  it("pairs a matched OUT with its IN both ways", () => {
    const crops = [c(1, "in", 1), c(2, "out", 9, { match_source: "reviewer", matched_crop_id: 1 }), c(3, "out", 11, { match_source: "none" })];
    const p = pairsOf(crops);
    expect(p.get(2)!.id).toBe(1); expect(p.get(1)!.id).toBe(2); expect(p.has(3)).toBe(false);
  });
});

describe("progress and percent", () => {
  it("counts the one on screen", () => { expect(matchProgress(0, 5)).toBe("1 of 5"); expect(matchProgress(4, 1)).toBe("5 of 5"); });
  it("clamps", () => { expect(percent(0.824)).toBe(82); expect(percent(-0.2)).toBe(0); expect(percent(1.2)).toBe(99); });
});
