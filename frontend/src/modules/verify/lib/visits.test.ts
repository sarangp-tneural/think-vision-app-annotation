import { bounceError, fmtRate, fmtStay, joinBounce, sortVisits, splitBounce } from "./visits";

describe("fmtStay", () => {
  it("reads naturally at every size", () => {
    expect(fmtStay(0)).toBe("0 s");
    expect(fmtStay(45)).toBe("45 s");
    expect(fmtStay(245)).toBe("4 min 05 s");
    expect(fmtStay(3720)).toBe("1 h 02 min");
    expect(fmtStay(null)).toBe("–");
  });
});

describe("fmtRate", () => {
  it("is a percentage, or a dash when there are no visits", () => {
    expect(fmtRate(0.375)).toBe("37.5%");
    expect(fmtRate(0.5)).toBe("50%");
    expect(fmtRate(0)).toBe("0%");
    expect(fmtRate(null)).toBe("–");
  });
});

describe("bounce time fields", () => {
  it("splits and joins minutes and seconds", () => {
    expect(splitBounce(125)).toEqual({ min: 2, sec: 5 });
    expect(joinBounce(2, 5)).toBe(125);
  });
  it("accepts 5 s to 24 h", () => {
    expect(bounceError(4)).not.toBeNull();
    expect(bounceError(5)).toBeNull();
    expect(bounceError(86400)).toBeNull();
    expect(bounceError(86401)).not.toBeNull();
    expect(bounceError(NaN)).not.toBeNull();
  });
});

describe("sortVisits", () => {
  const v = [{ in_at: "2026-12-01T08:00:00Z", stay_s: 60 }, { in_at: "2026-12-01T07:00:00Z", stay_s: 600 }, { in_at: "2026-12-01T09:00:00Z", stay_s: 300 }];
  it("by time or by stay, without touching the input", () => {
    expect(sortVisits(v, "in").map((x) => x.stay_s)).toEqual([600, 60, 300]);
    expect(sortVisits(v, "stay").map((x) => x.stay_s)).toEqual([600, 300, 60]);
    expect(v[0].stay_s).toBe(60);
  });
});
