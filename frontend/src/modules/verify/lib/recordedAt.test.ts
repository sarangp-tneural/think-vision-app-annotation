import { fromInputValue, guessRecordedAt, toInputValue } from "./recordedAt";

const parts = (d: Date | null) => d && [d.getFullYear(), d.getMonth() + 1, d.getDate(), d.getHours(), d.getMinutes(), d.getSeconds()];

describe("guessRecordedAt", () => {
  it("reads the date and time out of typical file names", () => {
    expect(parts(guessRecordedAt("mira road - entrance 2026-12-01 07_55.mp4"))).toEqual([2026, 12, 1, 7, 55, 0]);
    expect(parts(guessRecordedAt("entance3 2026-11-19 09:23.mp4"))).toEqual([2026, 11, 19, 9, 23, 0]);
    expect(parts(guessRecordedAt("cam1_2026-11-19_09-23-10.avi"))).toEqual([2026, 11, 19, 9, 23, 10]);
    expect(parts(guessRecordedAt("20261201_075530.mov"))).toEqual([2026, 12, 1, 7, 55, 30]);
  });
  it("gives up rather than guess wrong", () => {
    expect(guessRecordedAt("door.mp4")).toBeNull();
    expect(guessRecordedAt("clip 2026-13-01 07_55.mp4")).toBeNull(); // month 13
    expect(guessRecordedAt("clip 2026-02-31 07_55.mp4")).toBeNull(); // 31 February
    expect(guessRecordedAt("clip 2026-12-01 25_00.mp4")).toBeNull(); // hour 25
    expect(guessRecordedAt("clip 1999-12-01 07_55.mp4")).toBeNull(); // not plausible
    expect(guessRecordedAt("order 12345678901234.mp4")).toBeNull(); // just digits
  });
});

describe("input values", () => {
  it("round-trips through the local time", () => {
    const iso = fromInputValue("2026-12-01T07:55:10");
    expect(iso).toMatch(/Z$/);
    expect(toInputValue(iso)).toBe("2026-12-01T07:55:10");
  });
  it("empty or invalid is nothing", () => {
    expect(fromInputValue("")).toBeNull();
    expect(fromInputValue("nope")).toBeNull();
    expect(toInputValue(null)).toBe("");
    expect(toInputValue("nope")).toBe("");
  });
});
