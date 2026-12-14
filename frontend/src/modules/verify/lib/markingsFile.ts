/** The markings file written by "Export > Markings" (GET /videos/{id}/markings.json). Checked here before upload
 *  so a wrong file gives a clear message; the server validates it again. */
export interface MarkingsFile {
  version: 1;
  lines?: unknown[] | null;
  roi?: unknown;
  marking_types?: { label: string; direction?: "in" | "out" | null; key_code?: string | null; color?: string | null }[];
  marks: { time_s: number; label: string; x?: number | null; y?: number | null; created_at?: string | null; person?: unknown }[];
}

export type ParsedMarkings = { ok: true; data: MarkingsFile; marks: number; labels: string[]; people: number } | { ok: false; error: string };

export function parseMarkingsFile(text: string): ParsedMarkings {
  let j: unknown;
  try { j = JSON.parse(text); } catch { return { ok: false, error: "This is not a markings file (it is not valid JSON)." }; }
  const o = j as Partial<MarkingsFile> | null;
  if (!o || typeof o !== "object" || o.version !== 1) return { ok: false, error: "This is not a Sakshi markings file (unknown version)." };
  if (!Array.isArray(o.marks)) return { ok: false, error: "The file has no list of marks." };
  for (const m of o.marks) {
    if (!m || typeof m.time_s !== "number" || !(m.time_s >= 0) || typeof m.label !== "string" || !m.label.trim())
      return { ok: false, error: "A mark in the file is missing its time or marking." };
  }
  const labels = [...new Set(o.marks.map((m) => m.label.trim()))];
  const people = o.marks.filter((m) => m.person).length; // marks that come with a picture of who it was
  return { ok: true, data: o as MarkingsFile, marks: o.marks.length, labels, people };
}
