import type { StorageVideo } from "../api";
import { ageText, freesLine, pctOf, riskSummary, selectionBytes, validateDays } from "./storage";

const v = (id: number, bytes: number, marks = 0, result = false): StorageVideo => ({ id, name: `v${id}`, project_id: 1, project_name: "p", source: "upload", status: "ready", recorded_at: "2026-12-01T00:00:00Z",
  disk_bytes: bytes, mark_total: marks, sakshi_entered: result, has_people: false, tags: [] });
const list = [v(1, 1000, 5, true), v(2, 2000), v(3, 4000, 2)];

describe("storage helpers", () => {
  it("adds up what the chosen videos free", () => {
    expect(selectionBytes(list, new Set([1, 3]))).toBe(5000);
    expect(selectionBytes(list, new Set())).toBe(0);
  });
  it("counts the risky ones among the chosen", () => {
    expect(riskSummary(list, new Set([1, 2, 3]))).toEqual({ count: 3, noMarks: 1, noResult: 2 });
    expect(riskSummary(list, new Set([1]))).toEqual({ count: 1, noMarks: 0, noResult: 0 });
  });
  it("words the space preview", () => {
    expect(freesLine(1, 1536)).toBe("1 video, frees about 1.5 KB");
    expect(freesLine(2, 5 * 1024 ** 3)).toBe("2 videos, frees about 5.0 GB");
  });
  it("validates the rule days", () => {
    expect(validateDays("")).toBeNull();
    expect(validateDays(" 30 ")).toBeNull();
    expect(validateDays("0")).toBe("1 to 3650 days");
    expect(validateDays("4000")).toBe("1 to 3650 days");
    expect(validateDays("2.5")).toBe("Whole days only");
    expect(validateDays("abc")).toBe("Whole days only");
  });
  it("keeps bar percentages in range", () => {
    expect(pctOf(50, 200)).toBe(25);
    expect(pctOf(5, 0)).toBe(0);
    expect(pctOf(500, 200)).toBe(100);
  });
  it("tells the age in days", () => {
    const now = new Date("2026-12-10T12:00:00Z").getTime();
    expect(ageText("2026-12-10T01:00:00Z", now)).toBe("today");
    expect(ageText("2026-12-09T01:00:00Z", now)).toBe("1 day ago");
    expect(ageText("2026-10-31T00:00:00Z", now)).toBe("40 days ago");
  });
});
