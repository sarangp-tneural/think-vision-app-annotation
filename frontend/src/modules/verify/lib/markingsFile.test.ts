import { parseMarkingsFile } from "./markingsFile";

describe("parseMarkingsFile", () => {
  it("accepts an export and lists the distinct markings", () => {
    const r = parseMarkingsFile(JSON.stringify({ version: 1, marks: [{ time_s: 1, label: "A" }, { time_s: 2, label: "A " }, { time_s: 3, label: "B" }] }));
    expect(r).toMatchObject({ ok: true, marks: 3, labels: ["A", "B"] });
  });
  it("counts the marks that come with a picture of the person", () => {
    const r = parseMarkingsFile(JSON.stringify({ version: 1, marks: [{ time_s: 1, label: "A", person: { image: "x" } }, { time_s: 2, label: "A" }] }));
    expect(r).toMatchObject({ ok: true, people: 1 });
    expect(parseMarkingsFile(JSON.stringify({ version: 1, marks: [{ time_s: 1, label: "A" }] }))).toMatchObject({ people: 0 });
  });
  it("rejects bad input with a message", () => {
    for (const t of ["nope", "null", "{}", JSON.stringify({ version: 2, marks: [] }), JSON.stringify({ version: 1 }),
      JSON.stringify({ version: 1, marks: [{ time_s: -1, label: "A" }] }), JSON.stringify({ version: 1, marks: [{ time_s: 1, label: " " }] })]) {
      const r = parseMarkingsFile(t);
      expect(r.ok).toBe(false);
    }
  });
});
